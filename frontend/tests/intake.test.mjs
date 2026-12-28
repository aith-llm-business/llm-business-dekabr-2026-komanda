import test from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {allowedExample, validTerm} from "../src/intake.mjs";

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
