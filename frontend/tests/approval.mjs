// Согласование на временной базе: интерфейс владельца, двух согласующих и уведомления.
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {once} from "node:events";
import {readFile} from "node:fs/promises";
import {join} from "node:path";
import {createInterface} from "node:readline";
import {fileURLToPath} from "node:url";
import {chromium} from "playwright";

const root = fileURLToPath(new URL("../../",import.meta.url));
const python = process.platform==="win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";
const service = spawn(python,["-X","utf8","frontend/tests/serve.py"],{
  cwd:root,windowsHide:true,stdio:["pipe","pipe","inherit"],env:{...process.env,DISPUTA_API_KEY:""}
});
const done = once(service,"exit");
let browser;

const button = (where,name)=>where.getByRole("button",{name,exact:typeof name==="string"});
const dialog = (page,name)=>page.getByRole("dialog",{name,exact:true});
async function checkWidths(page,modal,shot) {
  for (const width of [1440,390,320]) {
    await page.setViewportSize({width,height:900});
    const excess = await page.evaluate(()=>{
      if (document.documentElement.scrollWidth <= innerWidth+1) return [];
      return [...document.querySelectorAll("body *")].filter(element=>element.getBoundingClientRect().right>innerWidth+1)
        .slice(0,12).map(element=>element.getAttribute("class") || element.tagName);
    });
    assert.deepEqual(excess,[], "Страница на "+width);
    if(modal) {
      assert.ok(await modal.evaluate(el=>el.scrollWidth <= el.clientWidth+1), "Диалог на "+width);
      if(shot && process.env.SVERKA_TEST_SHOTS && width!==390) {
        await modal.screenshot({path:join(process.env.SVERKA_TEST_SHOTS,shot+"-"+width+".png")});
      }
    }
  }
}

try {
  const [port] = await Promise.race([once(createInterface({input:service.stdout}),"line"),done]);
  assert.match(String(port),/^[1-9]\d+$/);
  const base = "http://127.0.0.1:"+port;
  const endpoint = (path)=>base+"/api/"+path;
  const run = async(page,method,path,data)=>{
    const response = await page.request.fetch(endpoint(path),{method,data,failOnStatusCode:true});
    return response.json();
  };
  browser = await chromium.launch({channel:process.env.BROWSER_CHANNEL || "msedge",headless:true});
  const owner = await browser.newPage({colorScheme:"light"});
  const first = await browser.newPage({colorScheme:"dark"});
  const second = await browser.newPage({colorScheme:"light"});
  const errors = [];
  for (const page of [owner,first,second]) {
    page.setDefaultTimeout(7500);
    page.on("pageerror",error=>errors.push(error.message));
    page.on("console",message=>{if(message.type()==="error") errors.push(message.text());});
    await page.route("**/*",route=>new URL(route.request().url()).origin===base ? route.continue() : route.abort());
  }
  async function register(page,name,handle) {
    return (await run(page,"POST","auth/register",{name,email:handle+"@example.test",password:"Synthetic-test-418"})).user;
  }
  await register(owner,"Владелец","owner");
  const a = await register(first,"Первый согласующий","first");
  const b = await register(second,"Второй согласующий","second");
  for (const id of [a.id,b.id]) await run(owner,"PATCH","users/"+id,{role:"approver"});
  const inputs = JSON.parse(await readFile(join(root,"examples","02-clean.json"),"utf8"));
  const report = await run(owner,"POST","reports",{inputs,mode:"rules"});
  assert.equal(report.findings.length,0);
  const path = "reports/"+report.id;
  const url = base+"/#review/"+report.id;

  await owner.goto(url);
  await button(owner,"Настроить маршрут").click();
  const builder = dialog(owner,"Маршрут согласования");
  const titleField = builder.getByLabel("Название этапа",{exact:true});
  const assigneeField = builder.getByLabel("Согласующий",{exact:true});
  await titleField.fill("Условия оплаты");
  await assigneeField.selectOption(a.id);
  await button(builder,"Добавить этап").click();
  await titleField.nth(1).fill("Итоговая проверка");
  await assigneeField.nth(1).selectOption(b.id);
  const nextWeek = new Date(Date.now()+7*86400000).toISOString().slice(0,10);
  await builder.getByLabel("Срок, если нужен",{exact:true}).nth(0).fill(nextWeek);
  await builder.getByLabel("Срок, если нужен",{exact:true}).nth(1).fill(nextWeek);
  await button(builder,"Переместить этап 2 вверх").click();
  assert.equal(await titleField.nth(0).inputValue(),"Итоговая проверка");
  await button(builder,"Переместить этап 1 вниз").click();
  await checkWidths(owner,builder,"route-builder");
  await button(builder,"Запустить маршрут").click();
  await owner.getByRole("heading",{name:"На согласовании",exact:true}).waitFor();
  assert.equal((await second.request.get(endpoint(path))).status(),404);
  assert.match(await owner.locator(".approval-head p").innerText(),/Этап 1 из 2/);

  await first.goto(base);
  await button(first,"Уведомления").click();
  const inbox = dialog(first,"Уведомления");
  await button(inbox,/Вам назначен этап согласования/).click();
  await first.waitForURL(url);
  await first.getByRole("heading",{name:"На согласовании",exact:true}).waitFor();
  await checkWidths(first);
  await button(first,"Комментарии").click();
  await button(first,"Обсудить абзац 1").click();
  const paragraph = dialog(first,"Обсуждение абзаца");
  await paragraph.getByLabel("Комментарий",{exact:true}).fill("Подтверждаю, что название соответствует условиям.");
  await button(paragraph,"Отправить").click();
  await paragraph.getByText("Комментарий отправлен.",{exact:true}).waitFor();
  await button(paragraph,"Закрыть").click();

  await button(first,"Согласовать этап").click();
  const approve = dialog(first,"Согласовать этап?");
  await approve.getByLabel("Комментарий, если нужен",{exact:true}).fill("Условия оплаты проверены");
  await button(approve,"Согласовать этап").click();
  await first.waitForURL(base+"/#history");
  assert.equal((await first.request.get(endpoint(path))).status(),404);
  assert.equal((await first.request.get(endpoint(path+"/comments"))).status(),404);

  await second.goto(base);
  await button(second,"Уведомления").click();
  await button(dialog(second,"Уведомления"),/Вам назначен этап согласования/).click();
  await second.waitForURL(url);
  await second.getByText(/Этап 2 из 2/).waitFor();
  await button(second,"Показать этапы").click();
  await second.getByText("Условия оплаты проверены",{exact:true}).waitFor();
  await button(second,"Согласовать этап").click();
  await button(dialog(second,"Согласовать этап?"),"Согласовать этап").click();
  await second.waitForURL(base+"/#history");
  assert.equal((await second.request.get(endpoint(path))).status(),404);

  await owner.reload();
  await owner.getByRole("heading",{name:"Согласован",exact:true}).waitFor();
  await button(owner,"Уведомления").click();
  const ownerInbox = dialog(owner,"Уведомления");
  await button(ownerInbox,/Договор согласован/).waitFor();
  await button(ownerInbox,/Новый комментарий к договору/).waitFor();
  await checkWidths(owner,ownerInbox,"notifications");
  await button(ownerInbox,"Прочитать все").click();
  await ownerInbox.locator('[data-unread="true"]').first().waitFor({state:"detached"});
  await button(ownerInbox,"Закрыть").click();
  await button(owner,"Комментарии").click();
  await button(owner,"Открыть обсуждение абзаца 1").click();
  await dialog(owner,"Обсуждение абзаца").getByText("Подтверждаю, что название соответствует условиям.",{exact:true}).waitFor();
  assert.deepEqual(errors,[]);
  console.log("Пройдено в Edge — два этапа, сроки, передача прав, обсуждение абзаца и уведомления. Проверены три ширины экрана.");
} finally {
  if (browser) await browser.close();
  service.stdin.end();
  await done;
}
