// Сеансы и блокировка доступа на изолированной базе в браузере.
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {once} from "node:events";
import {createInterface} from "node:readline";
import {fileURLToPath} from "node:url";
import {chromium} from "playwright";
import {checkMfa} from "./mfa.mjs";

const root=fileURLToPath(new URL("../../",import.meta.url));
const python=process.platform==="win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";
const service=spawn(python,["-X","utf8","frontend/tests/serve.py"],{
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
  const backup=await browser.newContext();
  const colleague=await browser.newContext();
  const account={name:"Иван",email:"admin@example.test",password:"Synthetic-test-418"};
  async function post(context,path,data) {
    const response=await context.request.post(base+"/api/"+path,{data,failOnStatusCode:true});
    return response.json();
  }
  await page.goto(base);
  await page.locator("#name").fill(account.name);
  await page.locator("#email").fill(account.email);
  await page.locator("#password").fill(account.password);
  await page.locator("#repeat").fill(account.password);
  await page.getByRole("button",{name:"Создать аккаунт",exact:true}).click();
  await page.getByRole("link",{name:"Личный кабинет"}).waitFor();
  await post(backup,"auth/login",{email:account.email,password:account.password});
  const email="staff@example.test";
  await post(colleague,"auth/register",{...account,email,name:"Другой сотрудник"});
  const session=async context=>(await (await context.request.get(base+"/api/auth/session")).json()).user;
  await page.goto(base+"/#account");
  const button = name=>page.getByRole("button",{name,exact:true});
  async function confirm(action) {
    await page.locator("dialog input[type=password]").fill(account.password);
    await page.locator("dialog").getByRole("button",{name:action,exact:true}).click();
    await page.locator("dialog").waitFor({state:"detached"});
  }
  await button("Завершить другие сеансы").click();
  await confirm("Завершить сеансы");
  assert.equal(await session(backup),null);
  assert.ok(await session(page.context()));
  assert.ok(await session(colleague));
  await button("Пользователи").click();
  for (const action of ["Закрыть доступ","Восстановить доступ"]) {
    await button(action+" для "+email).waitFor();
    for (const width of [320,390,768,1024,1440]) {
      await page.setViewportSize({width,height:900});
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),action+" "+width);
    }
    await button(action+" для "+email).click();
    await confirm(action);
    assert.equal(await session(colleague),null);
  }
  await post(colleague,"auth/login",{email,password:account.password});
  assert.ok(await session(colleague));
  console.log("Пройдено — отзыв сеансов, блокировка и восстановление доступа, пять ширин экрана.");
  await checkMfa({page,account,backup,colleague,post,session,root,python,button});
} finally {
  if(browser) await browser.close();
  service.stdin.end();
  await done;
}
