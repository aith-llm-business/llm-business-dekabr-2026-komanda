import test from "node:test";
import assert from "node:assert/strict";
import {allFindings, filterOptions, findingKind, findingRisk, legacyRequest, matchesFinding, proposalLabel} from "../src/findings.mjs";

test("Тип, риск и запрос сотруднику не подменяют друг друга",()=>{
  for (const kind of ["deviation","missing","conflict","clarify"]) {
    for (const risk of ["high","medium","low"]) {
      const item = {kind,risk,severity:"clarify"};
      assert.equal(findingKind(item),kind);
      assert.equal(findingRisk(item),risk);
      assert.equal(legacyRequest(item),"");
      assert.equal(proposalLabel(item),"Что уточнить");
    }
  }
  assert.equal(proposalLabel({kind:"missing",risk:"medium",severity:"medium"}),"Предлагаемая правка");
});

test("У прежних замечаний сохраняются только известные сведения",()=>{
  for (const severity of ["high","medium","clarify"]) {
    const item = Object.freeze({severity,title:"Противоречие",code:"amount"});
    assert.equal(findingKind(item),"unknown");
    assert.equal(findingRisk(item),severity==="clarify" ? "unknown" : severity);
    assert.equal(legacyRequest(item),severity==="clarify" ? "Нужно уточнить" : "");
    assert.equal(matchesFinding(item,{...allFindings,risk:"low"}),false);
  }
  assert.equal(findingKind({kind:"toString"}),"unknown");
  assert.equal(findingRisk({risk:"toString"}),"unknown");
});

const findings = [
  {kind:"conflict",risk:"high",status:"accepted"},
  {kind:"clarify",risk:"high",status:"pending"},
  {kind:"clarify",risk:"low",status:"dismissed"},
  {kind:"missing",risk:"low",status:"pending"},
  {severity:"clarify",status:"pending"},
];

test("Фильтры замечаний учитывают одновременно тип, риск и решение",()=>{
  const select = filters=>findings.filter(item=>matchesFinding(item,{...allFindings,...filters}));
  assert.deepEqual(select({}),findings);
  assert.deepEqual(select({kind:"clarify"}),findings.slice(1,3));
  assert.deepEqual(select({risk:"high"}),findings.slice(0,2));
  assert.deepEqual(select({kind:"clarify",risk:"low"}),[findings[2]]);
  assert.deepEqual(select({kind:"clarify",risk:"low",pendingOnly:true}),[]);
  assert.deepEqual(select({kind:"unknown",risk:"unknown"}),[findings[4]]);
});

test("Счётчики учитывают остальные фильтры и сохраняют пустые варианты",()=>{
  const filters = {kind:"clarify",risk:"low",pendingOnly:true};
  const counts = field=>filterOptions(findings,filters,field).map(({key,count})=>[key,count]);
  assert.deepEqual(counts("kind"),[["missing",1],["conflict",0],["clarify",0],["unknown",0]]);
  assert.deepEqual(counts("risk"),[["high",1],["low",0],["unknown",0]]);
});
