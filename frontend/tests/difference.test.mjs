import test from "node:test";
import assert from "node:assert/strict";
import {changedBlocks,changedSpans} from "../src/difference.mjs";

test("Изменения сроков и добавленный пункт попадают в разные фрагменты",()=>{
  assert.deepEqual(changedBlocks("А\n10 дней\nБ\nВ","А\n20 дней\nБ\nГ\nВ"),[
    {old:"10 дней", next:"20 дней", from:2,to:2, deleted:1,inserted:1},
    {old:"", next:"Г",from:4,to:4,deleted:0,inserted:1},
  ]);
});

test("Прежние переносы строк из Word не влияют на сравнение",()=>{
  assert.deepEqual(changedBlocks("А\r\nБ","А\nБ"),[]);
  assert.deepEqual(changedBlocks("А\nБ\nВ","А\nВ"),[
    {old:"Б",next:"",from:2,to:2,deleted:1,inserted:0},
  ]);
});

test("Подсветка различий сохраняет текст и границы символов",()=>{
  const source="Цена 490 ₽ за приёмку результата.";
  const spans=changedSpans(source,"Цена 410 ₽ за подписание акта.");
  assert.equal(spans.map(item=>item.text).join(""),source);
  assert.deepEqual(spans.filter(item=>item.changed).map(item=>item.text),["490","приёмку","результата"]);
  assert.deepEqual(changedSpans("№ 𝟜","№ 𝟠"),[{text:"№ ",changed:false},{text:"𝟜",changed:true}]);
});

test("Сплошную замену большого документа выводим одним блоком",()=>{
  const text = "А\n".repeat(14000);
  const blocks = changedBlocks(text,text.replaceAll("А","Б"));
  assert.equal(blocks.length,1);
  assert.equal(blocks[0].deleted,14000);
});
