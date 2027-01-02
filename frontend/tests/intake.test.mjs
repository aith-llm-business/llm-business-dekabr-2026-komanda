import test from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {allowedExample, validTerm, attachmentText, contractParts, defaultOptions, editorInputs, matchesDraft} from "../src/intake.mjs";

const data = JSON.parse(await readFile(new URL("../../examples/03-ambiguous.json",import.meta.url),"utf8"));

test("Сделка принимает только целые значения в допустимом диапазоне",()=>{
  for (const raw of ["", null, -1, 0, true, "7.4", "1e2", "+2", "7 ", Infinity, "3651"]) {
    assert.equal(validTerm("payment_days", raw),false);
  }
  assert.equal(validTerm("acceptance_days","3650"),true);
  assert.equal(validTerm("amount",9_999_999_999_999),true);
  assert.equal(validTerm("amount","10000000000000"),false);
});

test("Внешняя отправка доступна только для выданных сервером неизменённых примеров",()=>{
  assert.equal(allowedExample(data),false);
  assert.equal(allowedExample(data,[]),false);
  assert.equal(allowedExample(data,[null,{}]),false);
  assert.equal(allowedExample(data,[data]),true);
  for (const key of ["title","contract","template","policy"]) {
    assert.equal(allowedExample({...data,[key]:data[key]+" "},[data]),false);
  }
  for (const key of Object.keys(data.deal)) {
    const changed = {...data.deal,[key]:data.deal[key]+1};
    assert.equal(allowedExample({...data,deal:changed},[data]),false);
    assert.equal(allowedExample({...data,deal:{...data.deal,[key]:String(data.deal[key])}},[data]),true);
  }
});

test("Частичные условия, старые версии, выбор стороны и черновики",()=>{
  const report={title:"NDA", contract:"1. Условия",template:"",policy:"",
    deal:{amount:null,payment_days:null,acceptance_days:4}};
  const editor=editorInputs(report);
  assert.deepEqual(editor.deal,{amount:"",payment_days:"",acceptance_days:"4"});
  assert.deepEqual(editor.options,defaultOptions);
  assert.ok(matchesDraft({inputs:report,parent_id:null},editor,null));
  const options={...defaultOptions,side:"provider",kind:"other",legal:false};
  assert.ok(!matchesDraft({inputs:report,parent_id:null},{...editor,options},null));
  assert.ok(matchesDraft({inputs:{...report,options},parent_id:null},{...editor,options},null));
});

test("Приложения читаются после открытия черновика и удаляются по отдельности",()=>{
  const main="Договор\n5. Состав комплекта по приложению 1.";
  const appendix=attachmentText(1,"Приложение 1\nТекст приложения",true);
  const next=attachmentText(2,"Приложение 2",false);
  const text=main+appendix+next;
  const parsed=contractParts(text);
  assert.equal(parsed.main,main);
  assert.equal(parsed.attachments.length,2);
  assert.ok(parsed.attachments[0].scanned);
  assert.ok(!parsed.attachments[1].scanned);
  const first=parsed.attachments[0];
  const after=text.slice(0,first.start)+text.slice(first.end);
  assert.equal(after,main+next);
  assert.equal(contractParts(after).attachments[0].index,2);
});
