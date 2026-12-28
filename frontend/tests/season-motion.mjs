// Из корня проекта после сборки — node frontend/tests/season-motion.mjs
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {once} from "node:events";
import {createInterface} from "node:readline";
import {fileURLToPath} from "node:url";
import {chromium, errors as browserErrors} from "playwright";
import {holidays} from "../src/season.mjs";

const root = fileURLToPath(new URL("../../", import.meta.url));
const python = process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";
const env = {...process.env};
delete env.DISPUTA_API_KEY;
const service = spawn(python, ["-X", "utf8", "frontend/tests/serve.py"], {
  cwd:root, env, windowsHide:true, stdio:["pipe","pipe","inherit"]
});
const done = once(service,"exit");
let browser;
try {
  const [port] = await Promise.race([once(createInterface({input:service.stdout}), "line"), done]);
  assert.match(String(port), /^[1-9][0-9]+$/);
  const base = "http://127.0.0.1:" + port;
  browser = await chromium.launch({channel:process.env.BROWSER_CHANNEL || "msedge", headless:true});
  const context = await browser.newContext({
    viewport:{width:1440,height:940}, colorScheme:"light", reducedMotion:"no-preference",
    forcedColors:"none", timezoneId:"Europe/Moscow"
  });
  const errors = [];
  context.on("weberror", event => errors.push(event.error().message));
  await context.route("**/*",route => {
    const url = new URL(route.request().url());
    if (url.origin === base) return route.continue();
    if (url.hostname !== "me.kis.v2.scr.kaspersky-labs.com") errors.push("Внешний запрос к " + url.origin);
    return route.abort();
  });
  context.setDefaultTimeout(5000);
  const page = await context.newPage();
  page.on("console",msg=>{
    if (["warning","error"].includes(msg.type()) && msg.location().url.startsWith(base)) errors.push(msg.text());
  });
  page.on("response",response=>{
    if (response.url().startsWith(base+"/") && response.status() >= 400) errors.push(response.url());
  });

  // База пустая. Войти на экран авторизации можно без создания учётной записи.
  await page.goto(base);
  const art = page.locator(".auth-art");
  const landscape = art.locator(".season-landscape");
  const layers = page.locator(".holiday-live, .holiday-sky");
  const leave = () => page.locator(".auth-right").hover({position:{x:6,y:6}});
  const stop = async () => {
    await leave();
    await layers.first().waitFor({state:"detached"});
    assert.equal(await layers.count(),0);
  };
  const days = {off:"2027-01-15",winter:"2026-12-18",halloween:"2026-10-28",
  valentine:"2027-02-14", defender:"2027-02-23", march:"2027-03-08",
  maslenitsa:"2027-03-09", april:"2027-04-01", space:"2027-04-12",
  easter:"2027-05-02", victory:"2027-05-09", russia:"2027-06-12",
  knowledge:"2027-09-01", unity:"2027-11-04"
};
  const changeSeason = async id => {
    await context.clock.setFixedTime(new Date(days[id]+"T12:00:00+03:00"));
    await page.evaluate(()=>window.dispatchEvent(new Event("focus")));
    await page.locator(id==="off" ? "html:not([data-season])" : 'html[data-season="'+id+'"]').waitFor();
  };
  const select = async id => {
    await changeSeason(id);
    assert.equal(await layers.count(),0,"Оформление не должно двигаться до наведения");
  };

  const formState = () => page.locator(".auth-right").evaluate(panel => {
    const rects = [...panel.querySelectorAll("h1, form, input, button")].map(node=>{
      const {x,y,width,height} = node.getBoundingClientRect();
      return [x,y,width,height];
    });
    const running = panel.getAnimations({subtree:true}).filter(a=>a.playState==="running");
    return {rects, animations:running.length};
  });
  const enter = async id => {
    await art.hover();
    const scene = landscape.locator('.holiday-live[data-holiday="'+id+'"] > svg');
    await scene.waitFor();
    await page.waitForFunction(() => {
      const svg = document.querySelector(".holiday-live > svg");
      return svg?.getAnimations({subtree:true}).some(a=>
        a.playState==="running" && a.currentTime > 60 && a.effect.getTiming().iterations === Infinity);
    });
    if (id==="defender") {
      // Самолёты взлетают по очереди. Проверяем движение и во время стартовой задержки.
      const flights = await scene.locator(".flight-wing").evaluateAll(wings=>wings.map(wing=>
        wing.querySelector("use")?.getBoundingClientRect().width > 0 &&
        wing.getAnimations().some(a=>
          a.playState==="running" && a.currentTime > 0 && a.effect.getTiming().iterations === Infinity &&
          new Set(a.effect.getKeyframes().map(frame=>frame.transform).filter(Boolean)).size > 1)));
      assert.deepEqual(flights,[true,true,true],"В небе должны двигаться три бумажных самолёта");
    }
    const sky = art.locator(".holiday-sky > svg");
    if (id !== "victory") await sky.waitFor();
    assert.equal(await sky.count(),id==="victory" ? 0 : 1,id);
    assert.equal(await layers.count(),id==="victory" ? 1 : 2,"Слои не должны дублироваться");
  };

  async function checkSnow() {
    // Проверяем направление на экране. Отдельная частица может успеть начать следующий цикл.
    await page.waitForFunction(() => {
      const particles = [...document.querySelectorAll(".holiday-sky svg .winter-drift g.sky-particle")];
      return particles.some(p=>p.getAnimations().some(a=>a.playState==="running" && a.currentTime>0));
    });
    const falling = await page.locator(".holiday-sky svg .winter-drift g.sky-particle").evaluateAll(async flakes=>{
      const before = flakes.map(el=>el.getBoundingClientRect().top);
      await new Promise(resolve=>setTimeout(resolve,150));
      return flakes.filter((el,i)=>el.getBoundingClientRect().top > before[i]+.1).length > flakes.length/2;
    });
    assert.ok(falling,"Снежинки должны двигаться вниз");
  }

  await page.locator("#repeat").waitFor();
  await page.evaluate(()=>document.fonts.ready);
  await leave();
  const ids = Object.keys(holidays);
  assert.equal(ids.length,13);
  for (const screen of ["Регистрация","Вход"]) {
    if (screen==="Вход") {
      await page.locator(".auth-change button").click();
      await page.locator("#repeat").waitFor({state:"detached"});
    }
    await page.getByRole("heading",{level:1,name:screen,exact:true}).waitFor();
    assert.equal(await page.title(),screen+" · Сверка");
    for (const theme of ["light","dark"]) {
      if (theme==="dark") await page.getByRole("button",{name:"Включить тёмную тему"}).click();
      await page.locator('html[data-theme="'+theme+'"]').waitFor();
      await leave();
      // При смене светлой и тёмной тем у кнопок завершается переход цвета.
      await page.waitForFunction(() => !document.querySelector(".auth-right")
        .getAnimations({subtree:true}).some(a=>a.playState==="running"));
      const before = await formState();
      assert.equal(before.animations,0);
      assert.ok(before.rects.length > 4);
      for (const id of ids) {
        await select(id);
        await landscape.waitFor();
        await enter(id);
        if (id==="winter") await checkSnow();
        assert.deepEqual(await formState(),before,screen+" · "+id+" · форма при наведении");
        await stop();
        assert.deepEqual(await formState(),before,screen+" · "+id+" · форма после наведения");
      }
      console.log("Пройдено —",screen,theme==="light" ? "· светлая" : "· тёмная","· 13 праздников");
    }
    await page.getByRole("button",{name:"Включить светлую тему"}).click();
  }

  // Сравниваем узкую полосу выше SVG со светящейся звездой и без неё.
  // Геометрия круга остаётся прежней даже при обрезке, поэтому проверяем пиксели.
  await select("winter");
  for (const [width,height] of [[1907,1034],[1920,900],[1280,680]]) {
    await page.setViewportSize({width,height});
    await enter("winter");
    await art.evaluate(panel=>{
      for (const animation of panel.getAnimations({subtree:true})) {
        animation.pause();
        animation.currentTime = 1824; // Пик свечения на 48% цикла длительностью 3,8 с.
      }
    });
    const star = art.locator(".winter-star");
    const halo = await star.boundingBox();
    const box = await landscape.boundingBox();
    const clip = {x:Math.floor(halo.x+halo.width/2)-5,y:Math.floor(box.y)-4,width:10,height:3};
    const light = await page.screenshot({clip});
    await star.evaluate(el=>el.style.visibility="hidden");
    const sky = await page.screenshot({clip});
    assert.ok(!light.equals(sky),"Срезан ореол над верхним краем панорамы при ширине "+width);
    if (height<=700) assert.ok(box.width<=box.height*600/152+1,"Маска шире рисунка");
    await stop();
  }
  await page.setViewportSize({width:1440,height:940});

  // Быстрый повторный вход до завершения исчезновения не оставляет лишних слоёв.
  await enter("winter");
  await leave();
  await enter("winter");
  await checkSnow();
  await stop();
  await enter("winter");
  await stop();

  // Меняется календарная дата, пока мышь остаётся на рисунке.
  await enter("winter");
  await changeSeason("march");
  await art.locator('.holiday-live[data-holiday="march"] .march-tulip-right').waitFor();
  assert.equal(await art.locator(".winter-drift").count(),0);
  await changeSeason("off");
  await layers.first().waitFor({state:"detached"});
  await stop();

  async function blocked(reason) {
    await art.hover();
    await assert.rejects(layers.first().waitFor({state:"attached",timeout:700}), browserErrors.TimeoutError,reason);
    await leave();
    assert.equal(await layers.count(),0,reason);
  }
  await select("off");
  await blocked("Оформление отключено");
  await select("winter");
  await page.emulateMedia({reducedMotion:"reduce"});
  await blocked("Уменьшение движения");
  await page.emulateMedia({reducedMotion:"no-preference",forcedColors:"active"});
  await blocked("Принудительные системные цвета");
  await page.emulateMedia({forcedColors:"none"});
  await page.setViewportSize({width:760,height:844});
  await art.waitFor({state:"hidden"});
  await page.mouse.move(25,240);
  assert.equal(await layers.count(),0,"Узкий экран");
  await page.setViewportSize({width:1440,height:940});
  await stop();
  await enter("winter");
  await stop();
  assert.equal(await page.locator("vite-error-overlay").count(),0);
  assert.deepEqual(errors,[]);
  console.log("Пройдено — повторное наведение, отключение, уменьшение движения и системные цвета.");
} finally {
  if (browser) await browser.close();
  service.stdin.end();
  await done;
}
