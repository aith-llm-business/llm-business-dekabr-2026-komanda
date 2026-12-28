// Из корня проекта после сборки — node frontend/tests/interior.mjs [--screenshots]
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {once} from "node:events";
import {mkdtemp, readFile} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {createInterface} from "node:readline";
import {fileURLToPath} from "node:url";
import {chromium} from "playwright";

const root = fileURLToPath(new URL("../../",import.meta.url));
const python = process.platform==="win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";
const screens = process.argv.includes("--screenshots") ? await mkdtemp(join(tmpdir(),"sverka-interior-")) : null;
if (screens) console.log("Снимки",screens);
const env = {...process.env};
delete env.DISPUTA_API_KEY;
const service = spawn(python,["-X","utf8","frontend/tests/serve.py"],{
  cwd:root,env,windowsHide:true,stdio:["pipe","pipe","inherit"]
});
const done = once(service,"exit");
let browser;
try {
  const [port] = await Promise.race([once(createInterface({input:service.stdout}),"line"),done]);
  assert.match(String(port),/^[1-9][0-9]+$/);
  const base = "http://127.0.0.1:"+port;
  browser = await chromium.launch({channel:process.env.BROWSER_CHANNEL || "msedge",headless:true});
  const context = await browser.newContext({
    viewport:{width:1440,height:940},colorScheme:"light",timezoneId:"Europe/Moscow"
  });
  context.setDefaultTimeout(10000);
  const errors = [];
  context.on("weberror",event=>errors.push(event.error().message));
  await context.route("**/*",route=>{
    const url = new URL(route.request().url());
    if (url.origin===base) return route.continue();
    // В Edge защитный компонент Windows может добавлять свой скрипт.
    if (url.hostname!=="me.kis.v2.scr.kaspersky-labs.com") errors.push("Внешний запрос к "+url.origin);
    return route.abort();
  });
  const post = async (path,data)=>(await context.request.post(base+"/api/"+path,{
    data,failOnStatusCode:true
  })).json();
  await post("auth/register",{name:"Вера Соколова",email:"vera@example.com",password:"Synthetic!password"});
  const page = await context.newPage();
  page.on("console",message=>{
    if (["warning","error"].includes(message.type()) && message.location().url.startsWith(base)) errors.push(message.text());
  });
  page.on("response",response=>{
    const url = new URL(response.url());
    if (url.origin===base && response.status()>=400) errors.push(response.status()+" "+url.pathname);
  });
  // Фиксируем оформление только в одноразовом контексте Edge.
  await context.clock.setFixedTime(new Date("2026-12-19T12:00:00+03:00"));
  const open = async section=>{
    await page.goto(base+"/#"+section);
    await page.locator("main.page-"+section+" h1").waitFor();
    await page.locator('html[data-season="winter"]').waitFor();
  };
  let checks = 0;
  const layouts = async name=>{
    await page.evaluate(()=>document.fonts.ready);
    for (const theme of ["light","dark"]) {
      if (await page.locator("html").getAttribute("data-theme")!==theme) {
        await page.locator(".top .theme-button").click();
        await page.locator('html[data-theme="'+theme+'"]').waitFor();
      }
      for (const width of [320,390,768,1024,1440,1920]) {
        await page.setViewportSize({width,height:width<768 ? 844 : 940});
        const overflow = await page.evaluate(async ()=>{
          await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
          return document.documentElement.scrollWidth-innerWidth;
        });
        const label = [name,theme,width].join("-");
        assert.ok(overflow<=0,label+" — горизонтальная прокрутка на "+overflow+" пикс.");
        checks++;
        if (screens && (width===390 || width===1440)) {
          await page.screenshot({path:join(screens,label+".png"),fullPage:true,animations:"disabled"});
        }
      }
    }
  };

  await open("home");
  await page.locator(".onboarding").waitFor();
  await layouts("home-empty");
  await page.locator(".desk-art").hover();
  await page.locator(".desk-art .holiday-live svg").first().waitFor();
  await open("review");
  await page.locator(".intake-drop").waitFor();
  await layouts("intake");
  await page.locator(".intake input[type=file]").setInputFiles({
    name:"Договор № 7.txt",mimeType:"text/plain",buffer:Buffer.from("Договор оказания услуг № 7")
  });
  await page.waitForFunction(()=>document.querySelector(".editor-text")?.value==="Договор оказания услуг № 7");
  assert.equal(await page.getByLabel("Название проверки").inputValue(),"Договор № 7");
  await page.getByRole("button",{name:"Закрыть",exact:true}).click();
  await page.getByRole("button",{name:"Не сохранять",exact:true}).click();
  await open("history");
  await page.locator(".page-history .history").waitFor();
  assert.equal(await page.locator(".history-row").count(),0);
  await layouts("history-empty");
  await open("library");
  await page.getByText("Шаблонов пока нет",{exact:true}).waitFor();
  await layouts("library-empty");
  await open("account");
  await page.locator(".account-profile").waitFor();
  await layouts("account");

  const inputs = JSON.parse(await readFile(join(root,"examples/01-discrepancies.json"),"utf8"));
  const report = await post("reports",{inputs,mode:"rules"});
  assert.equal(report.mode,"rules");
  await post("library",{kind:"template",title:"Договор оказания услуг",text:inputs.template});
  await open("home");
  await page.locator(".totals").waitFor();
  const row = page.locator(".history-row");
  await row.waitFor();
  assert.equal(await row.getAttribute("href"),"#review/"+report.id);
  const next = page.getByRole("link",{name:"Продолжить проверку"});
  assert.equal(await next.getAttribute("href"),"#review/"+report.id);
  assert.equal(await row.locator(".progress-track i").evaluate(el=>el.style.width),"0%");
  await layouts("home");
  await next.click();
  await page.locator(".checks").waitFor();
  await open("library");
  await page.locator(".library-row").waitFor();
  assert.ok((await page.locator(".library-excerpt").textContent()).includes(inputs.template.slice(0,20)));
  await layouts("library");
  const search = page.getByRole("searchbox",{name:"Поиск по названию"});
  await search.fill("несуществующий шаблон");
  await page.getByRole("button",{name:"Сбросить поиск"}).click();
  await page.locator(".library-row").waitFor();
  assert.equal(await search.inputValue(),"");
  await open("history");
  await row.waitFor();
  await layouts("history");
  const scene = () => page.locator(".workspace-horizon").evaluate(el=>({
    visible:!!el.querySelector(".vignette")?.getBoundingClientRect().width,
    scroll:document.documentElement.scrollHeight>innerHeight
  }));
  assert.deepEqual(await scene(),{visible:true,scroll:false});
  const query = page.getByRole("searchbox",{name:"Поиск по названию"});
  await query.fill("несуществующий договор");
  await row.waitFor({state:"detached"});
  const reset = page.getByRole("button",{name:"Сбросить фильтры",exact:true});
  await reset.waitFor();
  await layouts("history-no-matches");
  await reset.click();
  await row.waitFor();
  assert.equal(await query.inputValue(),"");
  assert.equal(await row.getAttribute("href"),"#review/"+report.id);
  // Заполняем список, затем возвращаемся к единственному документу через поиск.
  for (let i=1;i<=9;i++) {
    await post("reports",{inputs:{...inputs,title:"Договор об оказании услуг "+i},mode:"rules"});
  }
  await page.reload();
  await row.nth(9).waitFor();
  assert.deepEqual(await scene(),{visible:false,scroll:true});
  await query.fill("24-У");
  await row.nth(1).waitFor({state:"detached"});
  assert.equal(await row.count(),1);
  assert.deepEqual(await scene(),{visible:true,scroll:false});
  assert.deepEqual(errors,[]);
  console.log("Пройдено —",checks,"вариантов внутренних экранов, поиск и сброс фильтров.");
} finally {
  if (browser) await browser.close();
  service.stdin.end();
  await done;
}
