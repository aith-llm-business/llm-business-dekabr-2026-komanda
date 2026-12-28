// Из корня проекта после сборки — node frontend/tests/horizon.mjs
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {once} from "node:events";
import {stat} from "node:fs/promises";
import {createInterface} from "node:readline";
import {fileURLToPath} from "node:url";
import {chromium} from "playwright";
import {holidays} from "../src/season.mjs";

const days = {
  winter:"2026-12-19", valentine:"2027-02-14", defender:"2027-02-23", march:"2027-03-08",
  maslenitsa:"2027-03-09", april:"2027-04-01", space:"2027-04-12", easter:"2027-05-02",
  victory:"2027-05-09", russia:"2027-06-12", knowledge:"2027-09-01", halloween:"2027-10-31",
  unity:"2027-11-04"
};
assert.deepEqual(Object.keys(days).sort(),Object.keys(holidays).sort());
const dist = new URL("../dist/index.html",import.meta.url);
const build = (await stat(dist)).mtimeMs;
const root = fileURLToPath(new URL("../../",import.meta.url));
const python = process.platform==="win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";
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
    viewport:{width:1440,height:940},colorScheme:"light",timezoneId:"Europe/Moscow",serviceWorkers:"block"
  });
  const errors = [];
  context.setDefaultTimeout(7500);
  context.on("weberror",error=>errors.push(error.error().message));
  await context.route("**/*",route=>{
    const url = new URL(route.request().url());
    if (url.origin===base) return route.continue();
    // Внешние запросы блокируем, в том числе внедрённый защитный скрипт Edge.
    if (url.hostname!=="me.kis.v2.scr.kaspersky-labs.com") errors.push("Внешний запрос к "+url.origin);
    return route.abort();
  });
  await context.request.post(base+"/api/auth/register",{
    data:{name:"Софья Лесная",email:"horizon@example.com",password:"Synthetic!password"},
    headers:{Origin:base},failOnStatusCode:true,maxRedirects:0
  });
  const page = await context.newPage();
  page.on("response",response=>{
    const url = new URL(response.url());
    if (url.origin===base && response.status()>=400) errors.push(response.status()+" "+url.pathname);
  });
  const noon = date=>new Date(date+"T12:00:00+03:00");
  await context.clock.setFixedTime(noon(days.winter));

  const footer = page.locator(".workspace-horizon .vignette");
  const desk = page.locator(".desk-art");
  const live = desk.locator(".holiday-live");
  const leave = ()=>page.mouse.move(2,2);
  const frames = ()=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  const count = locator=>locator.evaluate(el=>el.getAnimations({subtree:true}).length);
  const lightSelector = ".hz-unity g.unity-light";
  const lights = footer.locator(lightSelector);
  const waitForLights = value=>page.waitForFunction(({selector,value})=>{
    const groups = [...document.querySelectorAll(selector)];
    return groups.length===3 && groups.every(g=>Number(getComputedStyle(g).opacity)===value);
  },{selector:lightSelector,value});
  async function checkPanorama() {
    // Учитываем реальный порядок фасадов на экране и задержки браузера, без таймеров теста.
    const windows = await lights.evaluateAll(groups=>groups.map(g=>{
      const {x,width} = g.getBoundingClientRect();
      const fade = g.getAnimations().find(a=>a.transitionProperty==="opacity");
      return {x:x+width/2,width,delay:fade?.effect.getTiming().delay};
    }).sort((a,b)=>a.x-b.x));
    assert.equal(windows.length,3,"В панораме должны быть три группы окон");
    assert.ok(windows.every(({x,width,delay},i)=>width>0 && delay>=0 &&
      (!i || (windows[i-1].x<x && windows[i-1].delay<delay))),"Огни должны загораться слева направо");
    // У SVG <use> checkVisibility() в Edge возвращает true даже внутри скрытой группы.
    const decorations = await footer.locator(".thread, .horizon-spark").evaluateAll(items=>
      items.filter(el=>el.getBoundingClientRect().width>0).length);
    assert.equal(decorations,0,"Общие искры и пунктир не должны перекрывать панораму");
    await waitForLights(1);
    await leave();
    await waitForLights(0);
    await footer.hover();
    assert.ok(await count(lights.last())>0,"При повторном наведении огни загораются снова");
  }
  let checks = 0;
  for (const section of ["history","home"]) {
    await page.goto(base+"/#"+section);
    const art = section==="history" ? footer : desk;
    await art.waitFor();
    await page.evaluate(()=>document.fonts.ready);
    if (section==="home") {
      await page.locator(".top .theme-button").click();
      await page.locator('html[data-theme="dark"]').waitFor();
    }
    for (const [id,date] of Object.entries(days)) {
      // Меняется только дата в тестовом браузере. Страница применяет календарь сама.
      await page.emulateMedia({reducedMotion:"no-preference"});
      await context.clock.setFixedTime(noon(date));
      await page.evaluate(()=>document.dispatchEvent(new Event("visibilitychange")));
      await page.locator('html[data-season="'+id+'"]').waitFor();
      const label = section+" / "+id;
      const panorama = section==="history" && id==="unity";
      await frames();
      assert.equal(await count(art),0,label+" — движение до наведения");
      if (panorama) await waitForLights(0);
      await art.hover();
      if (section==="history") {
        const {visible,animated} = await footer.evaluate(svg=>({
          visible:[...svg.querySelectorAll('g[class^="hz-"]')].filter(g=>getComputedStyle(g).display!=="none")
            .map(g=>g.classList[0]),
          // Общая пунктирная линия и искры не считаются движением самой миниатюры.
          animated:[...new Set(svg.getAnimations({subtree:true}).map(a=>
            a.effect.target.closest('g[class^="hz-"]')?.classList[0]).filter(Boolean))]
        }));
        assert.deepEqual(visible,["hz-"+id],label+" — видимая миниатюра");
        assert.deepEqual(animated,visible,label+" — движение только в текущем сюжете");
        if (panorama) await checkPanorama();
      } else {
        await live.locator("svg").waitFor();
        assert.equal(await live.getAttribute("data-holiday"),id,label);
        assert.ok(await count(live)>0,label+" — детали панорамы должны двигаться");
      }
      checks++;
      // Смена системной настройки посреди анимации, затем повторное наведение.
      await page.emulateMedia({reducedMotion:"reduce"});
      if (section==="home") await live.waitFor({state:"detached"});
      await frames();
      assert.equal(await count(art),0,label+" — анимация не остановилась");
      await leave();
      await art.hover();
      await frames();
      assert.equal(await count(art),0,label+" — движение при отключённой анимации");
      if (section==="home") {
        assert.equal(await live.count(),0,label);
        assert.ok(await desk.locator(".season-scene").evaluate((el,key)=>
          getComputedStyle(el).backgroundImage.includes("/assets/"+key+".svg"),id),label+" — нет статичной версии");
      }
      checks++;
      await leave();
    }
    await context.clock.setFixedTime(noon("2027-11-05"));
    await page.evaluate(()=>document.dispatchEvent(new Event("visibilitychange")));
    await page.locator("html:not([data-season])").waitFor();
    if (section==="history") await footer.waitFor({state:"hidden"});
    else await desk.locator(".season-scene").waitFor({state:"hidden"});
  }
  assert.deepEqual(errors,[]);
  assert.equal((await stat(dist)).mtimeMs,build,"Сборка изменилась во время проверки, повторите запуск.");
  console.log("Пройдено",checks,"проверки. Главная и история, 13 праздников, обычный режим и уменьшение движения.");
} finally {
  if (browser) await browser.close();
  service.stdin.end();
  await done;
}
