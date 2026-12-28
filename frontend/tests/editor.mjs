import assert from "node:assert/strict";

const button = (page,name) => page.getByRole("button",{name,exact:true});
const confirmation = page => page.getByRole("dialog",{name:"Сохранить изменения?"});

async function checkLongText(page, field, action) {
  const allowed = "Услуга. ".repeat(3750);
  const tail = "Цена не может быть изменена в одностороннем порядке.";
  await field.focus();
  // Вставка одним действием учитывает нативный maxlength и не меняет системный буфер обмена.
  await page.keyboard.insertText(allowed+tail);
  const text = await field.inputValue();
  assert.equal(text.length,30000+tail.length);
  assert.ok(text.endsWith(tail));
  await page.getByRole("alert").filter({hasText:"больше 30 000 символов"}).waitFor();
  assert.ok(await button(page,action).isDisabled());
  await field.fill(allowed);
  assert.equal(await field.getAttribute("aria-invalid"),"false");
  assert.ok(await button(page,action).isEnabled());
}

export async function exerciseEditor({base,page,click,link,wait,capture,checkWidth,originalInputs:sample}) {
  await link("Библиотека");
  await click("Добавить документ");
  await page.getByLabel("Название документа").fill("Проверка длины");
  const field = page.locator(".editor-text");
  await checkLongText(page,field,"Сохранить документ");
  await click("Отмена");
  await confirmation(page).waitFor();
  await page.keyboard.press("Escape");
  await confirmation(page).waitFor({state:"detached"});
  assert.equal((await field.inputValue()).length,30000);
  await click("Закрыть");
  await click("Не сохранять");
  await link("Главная");
  await click("Включить тёмную тему");
  await page.setViewportSize({width:320,height:780});
  await click("Новая проверка");
  await page.getByLabel("Ввод без автосохранения").check();
  await checkLongText(page,field,"Далее");
  await field.fill(sample.contract);
  await page.keyboard.press("Escape");
  await confirmation(page).waitFor();
  assert.ok(await confirmation(page).evaluate(node=>node.scrollWidth<=node.clientWidth));
  await checkWidth();
  await capture("editor-confirm-dark-mobile");
  await click("Продолжить редактирование");
  assert.equal(await field.inputValue(),sample.contract);
  await page.getByLabel("Название проверки").fill("Первая редакция");
  await click("Далее");
  await field.fill(sample.template);
  await click("Далее");
  await field.fill(sample.policy);
  await click("Далее");
  for (const [index,key] of ["amount","payment_days","acceptance_days"].entries()) {
    await page.locator(".deal-fields input").nth(index).fill(String(sample.deal[key]));
  }
  await click("Закрыть");
  await button(confirmation(page),"Сохранить черновик").click();
  await wait("Первая редакция");
  await page.setViewportSize({width:1440,height:940});
  await click("Включить светлую тему");

  await click("Новая проверка");
  await page.getByLabel("Ввод без автосохранения").check();
  await field.fill("Другие условия.");
  await click("Сохранить черновик");
  await wait("Заменить сохранённый черновик?");
  await page.keyboard.press("Escape");
  await button(page,"Заменить").waitFor({state:"detached"});
  assert.equal(await field.inputValue(),"Другие условия.");
  await click("Закрыть");
  await click("Не сохранять");
  await wait("Первая редакция");

  // При занятом основном месте автосохранение создаёт отдельную запись.
  await click("Новая проверка");
  assert.equal(await page.getByLabel("Ввод без автосохранения").isChecked(),false);
  const second = "Дополнительная редакция";
  await page.getByLabel("Название проверки").fill(second);
  await field.fill("Независимые условия сделки.");
  await page.locator(".draft-notice").filter({hasText:"Сохранено ·"}).waitFor();
  await page.reload();
  const extra = page.locator(".draft-summary").filter({hasText:second});
  await button(extra,"Продолжить").click();
  assert.equal(await field.inputValue(),"Независимые условия сделки.");
  await click("Удалить черновик");
  await click("Удалить");
  await extra.waitFor({state:"detached"});
  await wait("Первая редакция");

  // Вторая вкладка держит старую форму, в основной сохраняем более свежие данные.
  const stale = await page.context().newPage();
  const latest = "Редакция из другой вкладки";
  try {
    await stale.goto(base+"/#history");
    await button(stale,"Продолжить").click();
    // Устаревший вариант должен остаться несохранённым вплоть до ручной отправки.
    await stale.getByLabel("Ввод без автосохранения").check();
    await stale.getByLabel("Название проверки").fill("Устаревший текст");
    const mode = stale.getByLabel("Способ проверки");
    if (await mode.count()) await mode.selectOption("rules");
    await click("Продолжить");
    await page.getByLabel("Название проверки").fill(latest);
    await click("Сохранить черновик");
    await wait(latest);

    // Переход по истории обновляет сводку под открытой формой.
    await stale.evaluate(()=>{location.hash="home";});
    await stale.locator(".draft-summary strong").filter({hasText:latest}).waitFor({state:"attached"});
    assert.equal(await stale.getByLabel("Название проверки").inputValue(),"Устаревший текст");
    async function conflict(method,path,action) {
      const request = stale.waitForResponse(r=>r.request().method()===method && r.url()===base+"/api/"+path);
      await button(stale,action).click();
      const response = await request;
      assert.equal(response.status(),409,method+" должен сохранить более новую редакцию");
      await stale.getByRole("alert").filter({hasText:"Черновик изменился"}).waitFor();
    }
    await conflict("PUT","draft","Сохранить черновик");
    await button(stale,"Удалить черновик").click();
    await conflict("DELETE","draft","Удалить");
    await conflict("POST","reports","Проверить договор");
  } finally {await stale.close();}
  await page.reload();
  await wait(latest);
  await click("Продолжить");
  assert.equal(await page.getByLabel("Название проверки").inputValue(),latest);
  await click("Удалить черновик");
  await click("Удалить");
  await page.locator("dialog").waitFor({state:"detached"});
  await page.locator(".draft-summary").waitFor({state:"detached"});
  console.log("Пройдено — длинные вставки без обрезания, защита от потери изменений и конфликты черновика в двух вкладках.");
}
