// Проверка сводки текущей серии и связи замеров с расчётом экономики.
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {once} from "node:events";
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

async function responsive(page) {
  for (const width of [1440,768,390,320]) {
    await page.setViewportSize({width,height:900});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth+1), "Страница на "+width);
  }
}

try {
  const [port] = await Promise.race([once(createInterface({input:service.stdout}),"line"),done]);
  assert.match(String(port),/^[1-9]\d+$/);
  const base = "http://127.0.0.1:"+port;
  browser = await chromium.launch({channel:process.env.BROWSER_CHANNEL || "msedge",headless:true});
  const page = await browser.newPage({colorScheme:"dark"});
  page.setDefaultTimeout(7500);
  const errors = [];
  page.on("pageerror",error=>errors.push(error.message));
  page.on("console",message=>{if(message.type()==="error") errors.push(message.text());});
  await page.route("**/*",route=>new URL(route.request().url()).origin===base ? route.continue() : route.abort());
  await page.request.post(base+"/api/auth/register",{
    data:{name:"Сотрудник для проверки",email:"sample@example.test",password:"Synthetic-check-418"},
    failOnStatusCode:true
  });
  const result = await (await page.request.get(base+"/api/evaluation?set=current")).json();
  assert.ok(result.complete, "Тест требует завершённого прогона серии Z");
  assert.equal(result.total,10);
  await page.goto(base+"/#assessment");
  const live = page.locator(".as-current");
  await live.getByRole("heading",{name:"Контрольная проверка · серия Z",exact:true}).waitFor();
  const comparison = page.locator(".as-study");
  await comparison.getByRole("button",{name:"Поиск пунктов · Y"}).click();
  assert.match(await comparison.innerText(), /20 договоров/);
  assert.equal(await comparison.locator("tbody tr").count(),6);
  await comparison.getByRole("button",{name:"Четыре входа · Z"}).click();
  assert.match(await comparison.innerText(), /10 новых договоров/);
  await comparison.locator("summary").click();
  assert.ok((await comparison.locator("details ul li").count()) >= 3);
  assert.equal(await live.locator(":scope > .as-overflow tbody tr").count(),result.methods.length);
  assert.match(await live.innerText(),new RegExp(result.total+" вымышленных договоров"));
  await live.getByText("На каких договорах модель изменила результат",{exact:true}).click();
  assert.equal(await live.locator(".as-paired li").count(),result.paired.length);
  await live.getByText("Разбор по условиям и договорам",{exact:true}).click();
  const model = result.methods.find(row=>row.id==="qwen3.5-4b");
  assert.ok(model);
  await page.getByLabel("Метод контрольного замера",{exact:true}).selectOption(model.id);
  await live.getByRole("heading",{name:"Проверки по условиям",exact:true}).waitFor();
  assert.match(await live.locator(".as-grid").innerText(),/Qwen3.5-4B/);
  const archive = page.getByRole("combobox",{name:"Выборка",exact:true});
  await archive.selectOption("final-v22");
  assert.equal(await page.getByLabel("Пример из выборки").inputValue(),"Z01");
  await responsive(page);

  await page.getByRole("button",{name:"Экономика",exact:true}).click();
  const method = page.getByLabel("Метод для расчёта ожидания",{exact:true});
  const estimate = page.locator(".as-metrics strong").first();
  const baseEffect = await estimate.innerText();
  await method.selectOption(model.id);
  const expectedSeconds = (model.test.mean_ms/1000).toLocaleString("ru-RU",{maximumFractionDigits:3})+" с";
  const waiting = page.getByText(/Среднее ожидание при локальной проверке/);
  assert.ok((await waiting.innerText()).includes(expectedSeconds));
  assert.equal(await estimate.innerText(),baseEffect);
  const slider = page.getByRole("slider",{name:"Дополнительное ожидание на договор"});
  await slider.press("ArrowRight");
  assert.equal(await slider.inputValue(),"1");
  await method.selectOption("rules");
  assert.equal(await slider.inputValue(),"0");
  await responsive(page);
  assert.deepEqual(errors,[]);
  console.log("Пройдено в Edge — сводка прогона, архив, разбор ошибок, выбор замера в экономике и четыре ширины.");
} finally {
  if(browser) await browser.close();
  service.stdin.end();
  await done;
}
