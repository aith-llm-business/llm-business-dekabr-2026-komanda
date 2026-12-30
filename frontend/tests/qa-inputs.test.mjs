import test from "node:test";
import assert from "node:assert/strict";
import {currentDraftError, importedTitle, invalidDraftTerm, matchesDraft, waitForDraft} from "../src/intake.mjs";

const original = {
  title:"Услуги", contract:"Первый текст", template:"Форма", policy:"Регламент",
  deal:{amount:10,payment_days:30,acceptance_days:5},
};

test("Перед сохранением черновика проверяется формат заполненных полей сделки", () => {
  const raw={amount:"",payment_days:"005",acceptance_days:3};
  assert.equal(invalidDraftTerm(raw),undefined);
  for (const amount of ["-7","12.5","3e2","5".repeat(17)]) {
    assert.equal(invalidDraftTerm({...raw,amount}),"amount");
  }
  assert.equal(invalidDraftTerm({...raw,amount:"127750"}),undefined);
  assert.equal(invalidDraftTerm({...raw,payment_days:"-1"}),"payment_days");
});

test("Возврат к исходному тексту во время автосохранения требует ещё одной записи", async () => {
  const first = {inputs:original, parent_id:null, revision:1};
  const next = {...original, contract:"Промежуточный текст"};
  let saved = first;
  let finish;
  const promise = new Promise(resolve => {finish=resolve;}).then(row => {saved=row;});
  const waiting = waitForDraft({promise, values:next, related:null}, original, null);
  assert.equal(matchesDraft(saved, original), true);
  finish({...first, inputs:next, revision:2});
  await waiting;
  assert.equal(matchesDraft(saved, original), false);
  assert.equal(matchesDraft(saved, next), true);
});

test("Поздний отказ на неверную сумму пропускает исправленную запись, конфликт версий её останавливает", async () => {
  const invalid = {...original, deal:{...original.deal, amount:"10.1"}};
  for (const status of [400, 409]) {
    const error = Object.assign(new Error("Отказ"), {status});
    const pending = {promise:Promise.reject(error), values:invalid, related:null};
    await assert.rejects(waitForDraft(pending, invalid, null), error);
    if (status===400) await waitForDraft(pending, original, null);
    else await assert.rejects(waitForDraft(pending, original, null), error);
  }
});

test("Сравнение учитывает связь с договором, отступы и ведущие нули", () => {
  const row = {inputs:original, parent_id:"parent"};
  const amount = value => ({...original, deal:{...original.deal, amount:value}});
  assert.equal(matchesDraft(row, amount("10"), "parent"), true);
  assert.equal(matchesDraft(row, amount("010"), "parent"), false);
  assert.equal(matchesDraft(row, original, null), false);
  for (const key of ["title","contract","template","policy"]) {
    assert.equal(matchesDraft(row, {...original, [key]:original[key]+" "}, "parent"), false);
  }
});

test("Отказ для старого ввода не блокирует автосохранение исправленной суммы", () => {
  const invalid = {...original, deal:{...original.deal, amount:"10.1"}};
  const failed = {error:{status:400}, values:invalid, related:null};
  assert.equal(currentDraftError(failed, invalid, null), failed.error);
  assert.equal(currentDraftError(failed, original, null), null);
});

test("При конфликте или потере ответа новый текст не запускает повторную отправку", () => {
  const edited = {...original, title:"Новая проверка"};
  for (const status of [404, 409, 500, undefined]) {
    const failed = {error:{status}, values:original, related:"parent"};
    assert.equal(currentDraftError(failed, edited, "parent"), failed.error);
    if (status===409) assert.equal(currentDraftError(failed, edited, null), null);
  }
});

test("Заголовок из имени файла сохраняет точки и целые символы Unicode на границе", () => {
  assert.equal(importedTitle("Услуги от 10.01.2027.DOCX"), "Услуги от 10.01.2027");
  const title = "А".repeat(179)+"📄";
  assert.equal(importedTitle(title+" ещё.pdf"), title);
});
