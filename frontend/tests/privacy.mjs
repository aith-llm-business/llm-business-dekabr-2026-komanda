// Проверка настроек и редактора Edge на отдельной временной базе.
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {once} from "node:events";
import {createInterface} from "node:readline";
import {fileURLToPath} from "node:url";
import {chromium} from "playwright";

const root = fileURLToPath(new URL("../../", import.meta.url));
const python = process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";
const service = spawn(python, ["-X", "utf8", "frontend/tests/serve.py"], {
  cwd:root, windowsHide:true, stdio:["pipe","pipe","inherit"], env:{...process.env,DISPUTA_API_KEY:""}
});
const done = once(service, "exit");
const input = createInterface({input:service.stdout});
const password = "Synthetic-test-418";
const contract = "1. Исполнитель оказывает консультационные услуги. 2. Стоимость услуг 10 000 ₽.";
const sample = {
  title:"Тестовый договор", contract, template:"1. Услуги оказываются по заявке заказчика.",
  policy:"1. Оплата производится через 10 дней с даты подписания акта.",
  deal:{amount:10000,payment_days:10,acceptance_days:5},
};

const action = (area,name)=>area.getByRole("button",{name,exact:true});
const dialog = (page,name)=>page.getByRole("dialog",{name,exact:true});
async function openSettings(page,base) {
  await page.goto(base+"/#account");
  await action(page,"Хранение данных").click();
  await page.getByRole("heading",{name:"Сроки хранения",exact:true}).waitFor();
}

async function checkWidths(page,modal) {
  for (const width of [1440,390,320]) {
    await page.setViewportSize({width,height:800});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth+1),
      "Страница выходит за пределы окна шириной "+width);
    if(modal) assert.ok(await modal.evaluate(el=>el.scrollWidth <= el.clientWidth+1),
      "Диалог выходит за пределы окна шириной "+width);
  }
}

async function checkRetention(page,base,reportId,draftId) {
  const days = page.getByLabel("Завершённые договоры, дней", {exact:true});
  await days.fill("90");
  await page.getByLabel("Черновики, дней", {exact:true}).fill("45");
  await action(page,"Сохранить сроки").click();
  await page.getByText("Сроки хранения сохранены.",{exact:true}).waitFor();
  await openSettings(page,base);
  assert.equal(await days.inputValue(),"90");
  assert.equal(await page.getByLabel("Черновики, дней",{exact:true}).inputValue(),"45");
  await checkWidths(page);

  const reports = page.getByRole("region",{name:"Мои договоры",exact:true});
  const drafts = page.getByRole("region",{name:"Мои черновики",exact:true});
  const remove = action(page,"Удалить выбранное");
  await reports.getByRole("checkbox").check();
  assert.ok(await remove.isDisabled(),"Связанный черновик должен остаться защищён");
  await drafts.getByRole("checkbox").check();
  await remove.click();
  const confirmation = dialog(page,"Удалить выбранные записи?");
  await confirmation.waitFor();
  assert.deepEqual(await confirmation.locator("dd").allTextContents(), ["1","2","1","2"]);
  await checkWidths(page,confirmation);
  await action(confirmation,"Отмена").click();
  await confirmation.waitFor({state:"detached"});
  assert.equal((await page.request.get(base+"/api/reports/"+reportId)).status(),200);
  assert.equal((await page.request.get(base+"/api/drafts/"+draftId)).status(),200);

  await remove.click();
  await action(confirmation,"Удалить записи").click();
  await page.getByText("Удалено договоров — 1, черновиков — 1.",{exact:true}).waitFor();
  const loaded = await page.request.get(base+"/api/retention");
  assert.ok(loaded.ok());
  const state = await loaded.json();
  assert.ok(!state.reports.length && !state.drafts.length);
}

async function checkBackups(page,employee,base) {
  const title = "Автоматические резервные копии";
  await page.getByRole("heading",{name:title,exact:true}).waitFor();
  await action(page,"Включить копирование").click();
  const enable = dialog(page,"Включить копирование?");
  await enable.waitFor();
  await checkWidths(page,enable);
  await enable.getByLabel("Подтвердите пароль",{exact:true}).fill(password);
  await action(enable,"Включить").click();
  await action(page,"Отключить копирование").waitFor();
  const endpoint = base+"/api/admin/automatic-backups";
  const enabled = await page.request.get(endpoint);
  assert.ok(enabled.ok() && (await enabled.json()).enabled);
  await page.reload();
  await action(page,"Хранение данных").click();
  await action(page,"Отключить копирование").click();
  const disable = dialog(page,"Отключить копирование?");
  await disable.getByLabel("Подтвердите пароль",{exact:true}).fill(password);
  await action(disable,"Отключить").click();
  await action(page,"Включить копирование").waitFor();
  const disabled = await page.request.get(endpoint);
  assert.ok(disabled.ok() && !(await disabled.json()).enabled);

  await openSettings(employee,base);
  assert.equal(await employee.getByRole("heading",{name:title,exact:true}).count(),0);
  assert.equal((await employee.request.get(endpoint)).status(),403);
  const denied = await employee.request.post(endpoint,{data:{enabled:true,current_password:password}});
  assert.equal(denied.status(),403);
}

async function checkRedaction(page,base) {
  await page.getByRole("link",{name:"Главная",exact:true}).click();
  await action(page,"Новая проверка").click();
  const editor = dialog(page,"Новая проверка");
  await editor.getByRole("checkbox",{name:"Ввод без автосохранения"}).check();
  const field = editor.getByRole("textbox",{name:"Договор",exact:true});
  const original = contract + " Контакты: test@example.test. Ответственный: Фёдор Вымышленный.";
  await field.fill(original);
  await editor.getByLabel("Название проверки",{exact:true}).fill("Проверка для теста");

  const title = "Скрыть данные в тексте";
  const redaction = dialog(page,title);
  async function preview() {
    await action(editor,title).click();
    await redaction.getByLabel("Фразы для замены, каждая с новой строки",{exact:true})
      .fill("Фёдор Вымышленный");
    await action(redaction,"Предпросмотр").click();
    await redaction.getByText(/Выполнено замен — 2\./).waitFor();
    await checkWidths(page,redaction);
    const value = await redaction.getByRole("textbox",{name:"Договор",exact:true}).inputValue();
    assert.ok(value.includes(contract));
    assert.ok(!value.includes("test@example.test") && !value.includes("Фёдор Вымышленный"));
    return value;
  }
  await preview();
  await action(redaction,"Отмена").click();
  await redaction.waitFor({state:"detached"});
  assert.equal(await field.inputValue(),original);
  const sanitized = await preview();
  const updated = sanitized + "\nДополнительное условие согласовано.";
  await redaction.getByRole("textbox",{name:"Договор",exact:true}).fill(updated);
  await action(redaction,"Применить к проверке").click();
  await redaction.waitFor({state:"detached"});
  assert.equal(await field.inputValue(),updated);
  // Даём пройти интервалу обычного автосохранения, затем сохраняем явно.
  await new Promise(resolve=>setTimeout(resolve,2400));
  const storedDrafts = async ()=>{
    const [named,legacy] = await Promise.all(["drafts","draft"].map(async route=>{
      const response = await page.request.get(base+"/api/"+route);
      assert.ok(response.ok());
      return response.json();
    }));
    return legacy.inputs ? [{id:null},...named] : named;
  };
  assert.equal((await storedDrafts()).length,0);
  await action(editor,"Сохранить черновик").click();
  await editor.waitFor({state:"detached"});
  const stored = await storedDrafts();
  assert.equal(stored.length,1);
  const saved = await page.request.get(base+"/api/"+(stored[0].id ? "drafts/"+stored[0].id : "draft"));
  assert.equal((await saved.json()).inputs.contract,updated);
}

let browser;
try {
  const [port] = await Promise.race([once(input,"line"),done]);
  assert.match(String(port),/^[1-9][0-9]+$/);
  const base = "http://127.0.0.1:"+port;
  browser = await chromium.launch({channel:process.env.BROWSER_CHANNEL ?? "msedge",headless:true});
  const page = await browser.newPage({colorScheme:"light"});
  const employee = await browser.newPage({colorScheme:"dark"});
  const errors = [];
  for (const actor of [page,employee]) {
    actor.setDefaultTimeout(7500);
    await actor.route("**/*",route=>new URL(route.request().url()).origin===base ? route.continue() : route.abort());
    actor.on("pageerror",error=>errors.push(error.message));
    actor.on("console",message=>{if(message.type()==="error") errors.push(message.text());});
  }
  const post = async (actor,path,data)=>{
    const response = await actor.request.post(base+"/api/"+path,{data,failOnStatusCode:true});
    return response.json();
  };
  await post(page,"auth/register",{name:"Иван",email:"admin@example.test",password});
  await post(employee,"auth/register",{name:"Мария",email:"employee@example.test",password});
  const first = await post(page,"reports",{inputs:sample,mode:"rules"});
  const latest = await post(page,"reports",{inputs:sample,mode:"rules",parent_id:first.id});
  const draft = await post(page,"drafts",{inputs:sample,parent_id:latest.id});
  await openSettings(page,base);
  await checkBackups(page,employee,base);
  await checkRetention(page,base,latest.id,draft.id);
  await checkRedaction(page,base);
  assert.deepEqual(errors,[]);
  console.log("Пройдено в Edge — управление копиями, права сотрудника, сроки хранения, связанное удаление и обезличивание в редакторе. Ошибок консоли нет.");
} finally {
  if(browser) await browser.close();
  service.stdin.end();
  await done;
}
