// Продолжение access.mjs. Только тестовые пользователи и временное хранилище.
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {join} from "node:path";

function appCode(root,python,key) {
  // Ключ не передаётся в аргументах процесса и не записывается на диск.
  const result=spawnSync(python,["-c","import pyotp, sys; print(pyotp.TOTP(sys.stdin.read().strip()).now())"],
    {cwd:root,input:key,encoding:"utf8",windowsHide:true});
  assert.equal(result.status,0);
  assert.ok(/^\d{6}$/.test(result.stdout.trim()));
  return result.stdout.trim();
}

export async function checkMfa({page,account,backup,colleague,post,session,root,python,button}) {
  const issues=[];
  page.on("pageerror",()=>issues.push("Исключение на странице"));
  page.on("console",message=>{if(message.type()==="error") issues.push("Ошибка консоли");});
  const credentials={email:account.email,password:account.password};
  const dialog=page.getByRole("dialog");
  const action=name=>dialog.getByRole("button",{name,exact:true});
  const password=()=>dialog.locator("input[name=current_password]").fill(account.password);
  async function fit(width) {
    await page.setViewportSize({width,height:width<500 ? 640 : 900});
    assert.ok(await page.evaluate(()=>[document.documentElement,...document.querySelectorAll("dialog[open]")]
      .every(el=>el.scrollWidth<=el.clientWidth+1)),"Переполнение при ширине "+width);
  }
  async function saveCodes() {
    const text=await dialog.locator(".mfa-codes").innerText();
    const codes=text.trim().split(/\r?\n/);
    assert.equal(new Set(codes).size,8);
    await fit(320);
    assert.ok(await action("Готово").isDisabled());
    await page.keyboard.press("Escape");
    await dialog.getByRole("alert").waitFor();
    await dialog.getByRole("checkbox").check();
    await action("Готово").click();
    await dialog.waitFor({state:"detached"});
    return codes;
  }

  await button("Профиль").click();
  await post(backup,"auth/login",credentials);
  await button("Все сеансы").click();
  await action("Завершить").waitFor();
  assert.equal(await dialog.locator(".mfa-device").count(),2);
  await dialog.getByText("Текущий",{exact:true}).waitFor();
  for (const width of [1440,320]) {
    await fit(width);
    if(process.env.SVERKA_TEST_SHOTS) {
      await dialog.screenshot({path:join(process.env.SVERKA_TEST_SHOTS,"sessions-"+width+".png")});
    }
  }
  await action("Завершить").click();
  await password();
  await action("Завершить сеанс").click();
  await dialog.getByText("Сеанс завершён").waitFor();
  await dialog.locator(".mfa-device").waitFor();
  assert.equal(await session(backup),null);
  assert.ok(await session(page.context()));
  assert.ok(await session(colleague));
  await action("Закрыть").click();
  await post(backup,"auth/login",credentials);

  await button("Настроить").click();
  await password();
  await action("Продолжить").click();
  await dialog.locator(".mfa-qr").waitFor();
  await dialog.locator(".mfa-qr").evaluate(img=>img.decode());
  await dialog.getByText("Ввести ключ вручную").click();
  await fit(320);
  const otp=appCode(root,python,await dialog.locator(".mfa-manual code").innerText());
  await dialog.locator("input[name=code]").fill(otp);
  await action("Включить").click();
  const codes=await saveCodes();
  assert.equal(await session(backup),null);
  await page.reload();
  await page.getByText(/8 из 8/).waitFor();
  await page.getByRole("button",{name:/Включить .* тему/}).click();
  await fit(1440);
  if(process.env.SVERKA_TEST_SHOTS) {
    await page.locator(".account-profile").screenshot({path:join(process.env.SVERKA_TEST_SHOTS,"profile.png")});
  }
  await button("Выйти").click();

  await page.locator("#email").fill(account.email);
  for (const goBack of [true,false]) {
    await page.locator("#password").fill(account.password);
    await button("Войти").click();
    await page.locator("#code").waitFor();
    assert.equal(await session(page.context()),null);
    assert.equal(await page.title(),"Подтвердите вход · Сверка");
    assert.ok(await page.locator("#password").isHidden());
    await fit(320);
    if(goBack) {
      await button("Назад ко входу").click();
      assert.ok(!(await page.locator("#password").inputValue()));
    }
  }
  await page.locator("#code").fill(codes[0]);
  await button("Войти").click();
  await page.getByRole("link",{name:"Личный кабинет"}).click();
  await page.getByText(/7 из 8/).waitFor();
  for(const code of codes.slice(1,6)) await post(backup,"auth/login",{...credentials,code});
  await page.reload();
  await page.getByText(/2 из 8/).waitFor();
  await page.getByText(/Замените коды, пока есть запас/).waitFor();
  await button("Заменить коды").click();
  await password();
  await dialog.locator("input[name=code]").fill(codes[6]);
  await action("Заменить коды").click();
  const fresh=await saveCodes();
  assert.equal(await session(backup),null);
  assert.ok(fresh.every(code=>!codes.includes(code)));
  await fit(1440);
  await button("Отключить").click();
  await password();
  await dialog.locator("input[name=code]").fill(fresh[0]);
  await action("Отключить").click();
  await button("Настроить").waitFor();
  await page.reload();
  await page.locator(".mfa-badge").filter({hasText:"Выключен"}).waitFor();
  await button("Выйти").click();
  await page.locator("#email").fill(account.email);
  await page.locator("#password").fill(account.password);
  await button("Войти").click();
  await page.getByRole("link",{name:"Личный кабинет"}).waitFor();
  assert.equal(await page.locator("#code").count(),0);
  assert.ok(await session(page.context()));
  assert.ok(await session(colleague));
  assert.equal(await page.locator("vite-error-overlay").count(),0);
  assert.deepEqual(issues,[]);
  console.log("Пройдено — выборочный выход, подключение, вход с резервным кодом, замена кодов и отключение. Ошибок консоли нет.");
}
