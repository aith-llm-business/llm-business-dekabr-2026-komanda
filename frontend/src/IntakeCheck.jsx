import React, {useEffect, useState} from "react";
import {ListChecks, ArrowUpRight} from "lucide-react";
import {api, documentLimit, inputs, numbers} from "./common";
import {validTerm} from "./intake.mjs";
import "./intake-check.css";

export default function IntakeCheck({values, openField, mode, model}) {
  const {contract, template, policy, deal}=values;
  const [results,setResults]=useState(null);
  const [attempt,retry]=useState(0);
  const fields=["contract","template","policy"];
  const missing=contract.trim()?[]:["contract"];
  const oversized=fields.filter(key=>values[key].length>documentLimit);
  const ready=!missing.length && !oversized.length;
  useEffect(()=>{
    if(!ready) {setResults(null);return;}
    const controller=new AbortController();
    const update=result=>{
      if(!controller.signal.aborted) setResults({contract,template,policy,...result});
    };
    const timer=setTimeout(()=>api("intake-check","POST",{contract,template:template.trim(),policy:policy.trim()},controller.signal)
      .then(update).catch(error=>update({error:error.status===400 ? error.message : "Не удалось проверить комплект."})),320);
    return ()=>{clearTimeout(timer);controller.abort();};
  },[contract,template,policy,ready,attempt]);
  const result=ready && results?.contract===contract && results.template===template && results.policy===policy ? results : null;
  const items=result?.checks || [];
  const invalid=Object.keys(numbers).filter(k=>deal[k]!=="" && !validTerm(k,deal[k]));
  const count=items.length+invalid.length+missing.length+oversized.length;
  if (!count && !result?.error && mode!=="auto") return null;
  return <section className="intake-check" aria-label="Состав комплекта">
    <div className="intake-head"><ListChecks size={18}/><strong>Состав комплекта</strong>
      <span role="status">{ready && !result ? "Сверяем…" : result?.error ? "Нет результата" :
        count ? "Проверьте · "+count : "Можно начинать"}</span></div>
    {result?.error && <p>{result.error} <button className="text-button" type="button" onClick={()=>{setResults(null);retry(n=>n+1);}}>Повторить</button></p>}
    {missing.map(key=><button type="button" key={key} className="intake-tip" onClick={()=>openField(key)}>
      <span>{inputs[key]} · Загрузите файл или вставьте текст.</span><ArrowUpRight size={16}/></button>)}
    {oversized.map(key=><button type="button" key={key} className="intake-tip" onClick={()=>openField(key)}>
      <span>{inputs[key]} · Сократите текст до 500 000 символов.</span><ArrowUpRight size={16}/></button>)}
    {invalid.length>0 && <button className="intake-tip" type="button" onClick={()=>openField("deal",invalid[0])}>
      <span>Исправьте или очистите поля · {invalid.map(key=>numbers[key].split(",")[0].toLowerCase()).join(", ")}</span><ArrowUpRight size={16}/></button>}
    {items.map(item=><button type="button" key={item.field+item.code} className="intake-tip"
      onClick={()=>openField(item.field)}><span><b>{inputs[item.field]}</b> · {item.message}</span><ArrowUpRight size={16}/></button>)}
    {mode==="auto" && !items.some(item=>item.code==="directive") && <p>{model ? "Сначала проверим условия по правилам. При необходимости подключим локальную модель." :
      "Локальная модель не установлена. Доступна проверка по правилам."}</p>}
  </section>;
}
