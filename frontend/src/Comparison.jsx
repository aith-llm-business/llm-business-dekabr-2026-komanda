import React, {useEffect, useState} from "react";
import {ArrowLeft, MinusCircle, PlusCircle, RotateCw, ChevronDown, CheckCircle2, CircleHelp, CircleDashed, CircleMinus} from "lucide-react";
import {api, Busy, Dialog, inputs, numbers} from "./common";
import {changedBlocks, changedSpans} from "./difference.mjs";
import FindingLabels from "./FindingLabels";
import "./amendments.css";

const states = {
  applied:["Исправлено",CheckCircle2],
  partial:["Частично",CircleDashed],
  unchanged:["Без изменений",CircleMinus],
  check:["Сверить",CircleHelp],
};

function FollowUp({rows}) {
  if (!rows?.length) return null;
  return <section className="amendments" aria-label="Контроль принятых замечаний">
    <h3>Принятые замечания · {rows.length}</h3>
    <p className="subtle">Сверьте предложения из прошлой версии с новым текстом. Решение остаётся за вами.</p>
    {rows.map(row=>{
      const [label,Icon]=states[row.status] || states.check;
      return <details key={row.code}>
        <summary>
          <strong>{row.title}</strong>
          <span className={"amendment-status "+row.status}><Icon size={16}/>{label}</span>
          <ChevronDown size={16} aria-hidden="true"/>
        </summary>
        <div className="amendment-body">
          <p>{row.reason}</p>
          <dl>
            <dt>В прошлой версии</dt><dd>{row.before||"Пункт не найден"}</dd>
            <dt>Просили</dt><dd>{row.requested}</dd>
            <dt>В новой версии{row.location && " · "+row.location}</dt>
            <dd>{row.after ? <Fragment text={row.after} other={row.before}/> : "Однозначного совпадения нет"}</dd>
          </dl>
        </div>
      </details>;
    })}
  </section>;
}

function Fragment({text, other}) {
  if (!text.trim()) return <em>Пустая строка</em>;
  return changedSpans(text,other).map((part,i)=>part.changed ? <mark key={i}>{part.text}</mark> : part.text);
}

function Result({data,name,label,icon:Icon}) {
  return <div className={"delta-group "+name}>
    <h3><Icon size={17}/>{label} · {data[name].length}</h3>
    {data[name].map(item=><p key={item.code}>{item.title}<FindingLabels item={item}/></p>)}
  </div>;
}

function textOf(values,key) {
  if (key!=="deal") return values[key];
  return Object.entries(numbers).filter(([key])=>values.deal[key]!=null && values.deal[key]!=="").map(([field,label])=>label + " — " + values.deal[field].toLocaleString("ru-RU")).join("\n");
}

function Diff({data,report,close}) {
  const [section,setSection] = useState("contract");
  const blocks = changedBlocks(textOf(data.previous_inputs,section),textOf(report.inputs,section));
  return <>
    <div className="flex between wrap">
      <a href={"#review/" + data.parent_id} onClick={close} className="text-button"><ArrowLeft size={16}/>К предыдущей версии</a>
      <span className="subtle">Версия {data.version-1} → Версия {data.version}</span>
    </div>
    <div className="delta-totals">
      <Result data={data} name="resolved" label="Больше не выявлены" icon={MinusCircle}/>
      <Result data={data} name="remaining" label="Остались" icon={RotateCw}/>
      <Result data={data} name="added" label="Новые" icon={PlusCircle}/>
    </div>
    {!!data.resolved.length && !data.amendments?.length && <p className="subtle">Сверьте исправления с текстом договора. Если замечание исчезло, это ещё не подтверждает, что условие исправлено.</p>}
    <FollowUp rows={data.amendments}/>
    <div className="tabs editor-tabs">
      {Object.entries(inputs).map(([key,title])=><button key={key} aria-pressed={section===key} onClick={()=>setSection(key)}>{title}</button>)}
    </div>
    {!blocks.length && <p className="subtle">Текст не изменился.</p>}
    {blocks.map((item,index)=><div className="diff-row" key={index}>
      {!!item.deleted && <div className="before"><strong>Было · строка {item.from}</strong>
        <p><Fragment text={item.old} other={item.next}/></p></div>}
      {!!item.inserted && <div className="after"><strong>Стало · строка {item.to}</strong>
        <p><Fragment text={item.next} other={item.old}/></p></div>}
    </div>)}
  </>;
}

export default function Comparison({report,close}) {
  const [data,setData] = useState(null);
  const [error,setError] = useState("");
  useEffect(()=>{
    const controller = new AbortController();
    api("reports/"+report.id+"/comparison","GET",undefined,controller.signal)
      .then(setData).catch(e=>{if (!controller.signal.aborted) setError(e.message);});
    return ()=>controller.abort();
  },[report.id]);
  return <Dialog wide title="Сравнение версий" onClose={close}>
    <div className="modal-body">
      {error ? <p className="message error">{error}</p> : data ? <Diff report={report} data={data} close={close}/> : <Busy>Сравниваем версии…</Busy>}
    </div>
  </Dialog>;
}
