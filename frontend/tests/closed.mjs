// Проверка закрытого режима в одноразовой базе, включая быстрый выход.
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {once} from "node:events";
import {createInterface} from "node:readline";
import {fileURLToPath} from "node:url";
import {chromium} from "playwright";

const root=fileURLToPath(new URL("../../",import.meta.url));
const python=process.platform==="win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";
const service=spawn(python,["-X","utf8","frontend/tests/serve.py","--closed"],{
  cwd:root,windowsHide:true,stdio:["pipe","pipe","inherit"],env:{...process.env,DISPUTA_API_KEY:""}
});
const done=once(service,"exit");
let browser;
try {
  const [port]=await Promise.race([once(createInterface({input:service.stdout}),"line"), done]);
  assert.match(String(port),/^[1-9][0-9]+$/);
  const base="http://127.0.0.1:"+port;
  browser=await chromium.launch({channel:process.env.BROWSER_CHANNEL || "msedge",headless:true});
  const page=await browser.newPage();
  page.setDefaultTimeout(7500);
  await page.route("**/*",route=>new URL(route.request().url()).origin===base ? route.continue() : route.abort());
  await page.goto(base);
  for (let i=0;i<2;i++) {
    await page.locator("#email").waitFor();
    assert.equal(await page.locator(".auth-change").count(),0);
    await page.locator(".privacy-link").click();
    await page.locator(".privacy-info").waitFor();
    await page.keyboard.press("Escape");
    await page.locator("#email").fill("demo@example.test");
    await page.locator("#password").fill("Synthetic-test-418");
    await page.locator(".auth-submit").click();
    await page.locator(".onboarding").waitFor();
    await page.locator(".user-tools button").click();
    await page.locator("#email").waitFor();
    assert.equal(await page.locator(".auth-change").count(),0);
  }
  console.log("Пройдено — закрытая регистрация, информация о данных, два входа и выхода.");
} finally {
  if(browser) await browser.close();
  service.stdin.end();
  await done;
}