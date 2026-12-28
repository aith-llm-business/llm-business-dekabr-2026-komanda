// Из корня проекта после сборки — node frontend/tests/season-browser.mjs
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {once} from "node:events";
import {mkdtemp, readFile, writeFile} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {createInterface} from "node:readline";
import {fileURLToPath} from "node:url";
import {chromium} from "playwright";
import {transformWithEsbuild} from "vite";
import {holidays} from "../src/season.mjs";

const days = {
  valentine:"2027-02-14", defender:"2027-02-23", march:"2027-03-08",
  maslenitsa:"2027-03-09", april:"2027-04-01", space:"2027-04-12",
  easter:"2027-05-02", victory:"2027-05-09", russia:"2027-06-12",
  knowledge:"2027-09-01", unity:"2027-11-04"
};
assert.deepEqual([...Object.keys(days),"halloween","winter"].sort(),Object.keys(holidays).sort());

const templates = {};
const root = fileURLToPath(new URL("../../", import.meta.url));
const python = process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";
const screens = await mkdtemp(join(tmpdir(), "sverka-season-"));
console.log("Снимки", screens);
const env = {...process.env};
delete env.DISPUTA_API_KEY;
const service = spawn(python, ["-X", "utf8", "frontend/tests/serve.py"], {
  cwd:root, env, windowsHide:true, stdio:["pipe","pipe","inherit"]
});
const done = once(service, "exit");
let browser;
try {
  const [port] = await Promise.race([once(createInterface({input:service.stdout}), "line"), done]);
  assert.match(String(port), /^[1-9]\d+$/);
  const base = "http://127.0.0.1:" + port;
  browser = await chromium.launch({channel:process.env.BROWSER_CHANNEL || "msedge", headless:true});
  const context = await browser.newContext({
    viewport:{width:1440,height:940}, colorScheme:"light", timezoneId:"Europe/Moscow"
  });
  const errors = [];
  context.on("weberror", event => errors.push(event.error().message));
  await context.route("**/*", route => {
    const url = new URL(route.request().url());
    if (url.origin === base) return route.continue();
    if (url.hostname !== "me.kis.v2.scr.kaspersky-labs.com") errors.push("Внешний запрос к " + url.origin);
    return route.abort();
  });
  context.setDefaultTimeout(10000);

  // Тестовая учётная запись и одна проверка в изолированной базе serve.py.
  const user = {name:"Вера Соколова", email:"vera@example.com", password:"Synthetic!password"};
  const post = async (path, data) => (await context.request.post(base+"/api/"+path, {data, failOnStatusCode:true})).json();
  await post("auth/register", user);
  const inputs = JSON.parse(await readFile(join(root,"examples/01-discrepancies.json"),"utf8"));
  assert.equal((await post("reports", {inputs, mode:"rules"})).mode, "rules");
  await post("auth/logout", {});

  // Виртуальные часы меняются лишь в этом контексте Edge.
  const evening = date => new Date(date+"T23:59:00+03:00");
  await context.clock.install({time:evening("2026-10-24")});
  const page = await context.newPage();
  page.on("console",message=>{
    if (["error","warning"].includes(message.type()) && message.location().url.startsWith(base)) errors.push(message.text());
  });
  const click = name => page.getByRole("button", {name,exact:true}).click();
  const season = async (name, tab=page) => {
    await tab.locator(name ? 'html[data-season="'+name+'"]' : "html:not([data-season])").waitFor();
    assert.equal(await tab.locator(".season-cap:visible").count() > 0, Boolean(name));
  };
  const returnOn = async (date, expected) => {
    await context.clock.setSystemTime(evening(date));
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await season(expected);
  };
  const midnight = async expected => {
    await context.clock.fastForward(65000);
    await season(expected);
  };
  const capture = async name => {
    await page.evaluate(() => document.fonts.ready);
    if (["plain-login","plain-login-dark","plain-dashboard","plain-dark","plain-history","plain-history-dark"].includes(name)) {
      // Для автономной галереи сохраняем только разметку экранов с вымышленными данными.
      templates[name] = await page.locator("#root").evaluate(el => {
        const copy = el.cloneNode(true);
        copy.querySelectorAll("input").forEach(input=>{input.removeAttribute("value"); input.disabled=true;});
        // Ссылки интерфейса отключаем. Для <use> допустим только фрагмент того же SVG.
        copy.querySelectorAll("[href]").forEach(link=>{
          const href=link.getAttribute("href");
          if (link instanceof SVGUseElement && /^#[\w-]+$/.test(href) &&
              link.ownerSVGElement?.getElementById(href.slice(1))) return;
          link.removeAttribute("href");
        });
        if (copy.querySelector(".vignette use:not([href])")) throw Error("Потерян фрагмент миниатюры");
        return copy.innerHTML.replaceAll('src="/assets/', 'src="../frontend/public/assets/');
      });
    }
    await page.screenshot({path:join(screens,name+".png"), animations:"disabled",fullPage:name==="profile-mobile"});
  };
  // Сравниваем координаты с тем же экраном без оформления.
  const checkControls = async screen => {
    const selector = screen === "login" ? ".auth-submit" : ".page-title button";
    const stable = await page.evaluate(sel => {
      const root = document.documentElement;
      const button = document.querySelector(sel);
      const position = () => JSON.stringify(button.getBoundingClientRect());
      const shown = position();
      const saved = root.dataset.season;
      delete root.dataset.season;
      const plain = position();
      if (saved !== undefined) root.dataset.season = saved;
      return plain === shown;
    },selector);
    assert.ok(stable, "Оформление сдвинуло основную кнопку на экране " + screen);
  };
  const layouts = async (name, screen) => {
    assert.equal(await page.locator("vite-error-overlay").count(),0);
    assert.ok((await page.title()).includes("Сверка"));
    assert.ok((await page.locator("h1").innerText()).trim());
    if (name!=="plain") {
      const loaded = await page.evaluate(async () => {
        const urls = [];
        for (const selector of [".season-cap",".season-landscape, .overview .season-scene"]) {
          const image = new Image();
          const style = getComputedStyle(document.querySelector(selector)).backgroundImage;
          image.src = style.slice(5,-2);
          await image.decode();
          urls.push(new URL(image.src).pathname);
        }
        return urls;
      });
      assert.deepEqual(loaded,["/assets/"+name+"-cap.svg","/assets/"+name+".svg"]);
    }
    for (const dark of [false,true]) {
      if (dark) await click("Включить тёмную тему");
      await page.locator(dark ? 'html[data-theme="dark"]' : 'html[data-theme="light"]').waitFor();
      for (const width of [320,390,768,1024,1440]) {
        await page.setViewportSize({width,height:width < 768 ? 844 : 940});
        await page.evaluate(() => document.fonts.ready);
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
          [name,screen,width,dark ? "тёмная" : "светлая"].join(" · "));
        await checkControls(screen);
        if (width === 390 && !dark && screen === "login") await capture(name+"-login-mobile");
        if (width === 390 && screen === "dashboard") await capture(name+(dark ? "-mobile-dark" : "-mobile"));
        if (width === 1440) {
          const art = screen === "login" ? ".season-landscape" : ".season-scene";
          assert.equal(await page.locator(art+":visible").count(),name==="plain" ? 0 : 1,art);
          await capture(name+"-"+(dark ? (screen==="login" ? "login-dark" : "dark") : screen));
        }
      }
    }
    await click("Включить светлую тему");
    for (const media of [{media:"print"},{media:"screen",forcedColors:"active"}]) {
      await page.emulateMedia(media);
      assert.equal(await page.locator(".season-cap:visible, .season-landscape:visible, .season-scene:visible").count(),0);
    }
    await page.emulateMedia({media:"screen",forcedColors:"none"});
  };

  await page.goto(base);
  await page.locator("#email").waitFor();
  await season(null);
  await layouts("plain","login");
  for (const [name,date] of Object.entries(days)) {
    await returnOn(date,name);
    await layouts(name,"login");
  }
  await returnOn("2026-10-24",null);
  for (const name of ["halloween","winter"]) {
    await midnight(name);
    await layouts(name,"login");
    if (name === "winter") {
      await page.setViewportSize({width:1920,height:760});
      await capture("wide");
      await page.setViewportSize({width:320,height:740});
      await click("Зарегистрироваться");
      await page.locator("#repeat").waitFor();
      await capture("register-small");
      await click("Войти");
      await page.locator("#repeat").waitFor({state:"detached"});
      await page.setViewportSize({width:1440,height:940});
    }
    await page.locator("#email").fill(user.email);
    await page.locator("#password").fill(user.password);
    await click("Войти");
    await page.locator(".history-row").waitFor();
    await season(name);
    await layouts(name,"dashboard");
    if (name === "halloween") {
      await returnOn("2026-10-31",name);
      await midnight(null);
      await layouts("plain","dashboard");
      await click("Выйти");
      await page.locator("#email").waitFor();
      await returnOn("2026-12-14",null);
    }
    console.log("Пройдено —",name,"· обе темы и пять размеров экрана");
  }
  for (const [name,date] of Object.entries(days)) {
    await returnOn(date,name);
    await layouts(name,"dashboard");
    console.log("Пройдено —",name,"· обе темы и пять размеров экрана");
  }
  await returnOn("2026-04-10",null);
  await midnight("space");
  await returnOn("2026-04-11","space");
  await midnight("easter");
  await returnOn("2027-03-08","march");
  await midnight("maslenitsa");
  await returnOn("2026-12-31","winter");
  await midnight("winter");
  await returnOn("2027-01-09",null);
  await returnOn("2027-01-08","winter");

  await page.getByRole("link",{name:"Личный кабинет"}).click();
  const toggle = page.getByLabel("Праздничное оформление",{exact:true});
  await toggle.waitFor({state:"attached"});
  assert.ok(await toggle.isChecked());
  await capture("profile");
  const other = await context.newPage();
  await other.goto(base);
  await other.locator(".history-row").waitFor();
  await season("winter",other);
  await page.bringToFront();
  assert.equal(await page.locator(".account-season select").count(),0);
  await returnOn(days.defender,"defender");
  const sample = page.locator(".season-sample");
  await sample.waitFor();
  await sample.hover();
  await sample.locator(".holiday-live > svg").waitFor();
  await page.mouse.move(1,1);
  await sample.locator(".holiday-live").waitFor({state:"detached"});
  await capture("defender-profile");
  for (const width of [320,390,768,1024,1440]) {
    await page.setViewportSize({width,height:900});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),"Профиль "+width);
    if (width===390) await capture("profile-mobile");
  }
  await returnOn("2027-01-08","winter");
  await other.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await season("winter",other);
  await toggle.focus();
  await page.keyboard.press("Space");
  await season(null);
  await season(null,other);
  await page.reload();
  await toggle.waitFor({state:"attached"});
  assert.ok(!await toggle.isChecked());
  await season(null);
  await click("Выйти");
  await page.locator("#email").fill(user.email);
  await page.locator("#password").fill(user.password);
  await click("Войти");
  await page.locator(".history-row").waitFor();
  await season(null);
  await page.getByRole("link",{name:"Личный кабинет"}).click();
  await toggle.waitFor();
  assert.ok(!await toggle.isChecked());
  await toggle.focus();
  await page.keyboard.press("Space");
  await season("winter");
  await season("winter",other);
  await returnOn("2027-01-08","winter");
  await other.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await midnight(null);
  await season(null,other);
  assert.deepEqual(errors,[]);
  if (process.argv.includes("--gallery")) {
    await page.setViewportSize({width:1440,height:940});
    await page.getByRole("link",{name:"История",exact:true}).click();
    await page.locator(".page-history .history-row").waitFor();
    await capture("plain-history");
    await click("Включить тёмную тему");
    await capture("plain-history-dark");
    assert.equal(Object.keys(templates).length,6);
    assert.deepEqual(errors,[]);
    // В браузере у CSS-маски нет доступа к SVG через file://.
    const patterns = {};
    for (const id of ["stars","leaves","petals"]) {
      patterns[id] = await readFile(join(root,"frontend/public/assets",id+".svg"),"base64");
    }
    // Предпросмотр из file:// не может запрашивать SVG и ES-модули по сети.
    const scenes = {};
    for (const id of Object.keys(holidays)) {
      scenes[id] = await readFile(join(root,"frontend/public/assets",id+".svg"),"utf8");
    }
    const source = await readFile(join(root,"frontend/src/holidayMotion.mjs"),"utf8");
    const {code} = await transformWithEsbuild(source, "holidayMotion.js", {
      format:"iife", globalName:"seasonMotion", target:"es2022", sourcemap:false
    });
    const markup = JSON.stringify({holidays,templates,patterns,scenes},null,2);
    assert.ok(!markup.includes(user.password) && !markup.includes(user.email));
    await writeFile(join(root,"docs/preview/season-pages.js"),
      "// Разметка галереи. Обновить командой node frontend/tests/season-browser.mjs --gallery\nconst gallery = "+markup+";\n"+code);
  }
  console.log("Пройдено — смена года, возврат на страницу, настройка с клавиатуры, обновление и вторая вкладка.");
} finally {
  if (browser) await browser.close();
  service.stdin.end();
  await done;
}
