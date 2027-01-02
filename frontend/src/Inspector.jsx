import React, {useEffect, useRef, useState} from "react";
import {ChartNoAxesColumn, Columns2, FileSearch, ArrowRight, ChevronLeft, ChevronRight, Link2, Link2Off} from "lucide-react";
import {Dialog, conditions, inputs, requestApi, Busy} from "./common";
import {DealData, hasSource} from "./Document";
import FindingLabels from "./FindingLabels";
import {findingRisk} from "./findings.mjs";
import "./inspector.css";

function Coverage({report, visit}) {
  const rows = report.coverage || Object.entries(conditions).map(([code,title])=>({code,title}));
  return <div className="modal-body">
    {!rows.length && <p>Нет отмеченных условий. Раскройте состав проверки в отчёте.</p>}
    <p>Тип замечания описывает проблему. Уровень риска зависит от темы договора и показывает, что проверить в первую очередь.</p>
    <p className="subtle">Отсутствие замечания не гарантирует соответствие. Упоминания дополнительных тем требуют ручной проверки.</p>
    <div className="risk-list">{rows.map(row=>{
      const issue = report.findings.find(f=>f.code===(row.related||row.code));
      const ref = issue || row;
      return <button key={row.code} disabled={!issue&&!row.quote} className="risk-row" onClick={()=>visit(ref)}>
        <span aria-hidden="true" className={issue ? "signal risk-"+findingRisk(issue) : "signal"}/>
        <span>
          <strong>{row.title}</strong>
          <small>{row.requirement ? row.requirement+" · ред. "+report.policy_version?.revision : issue ? issue.location : row.location}</small>
          {issue && <FindingLabels item={issue} showStatus/>}
        </span>
        {!issue && <span className="coverage-result">{row.scope==="topic" ? row.quote ? "Упоминание" : "Требуется сверка" : "Без замечаний"}</span>}
        {(issue||row.quote)&&<ArrowRight aria-hidden="true" size={16}/>}
      </button>;
    })}</div>
  </div>;
}

function comparisonSource(issue,report) {
  if (issue?.law_url) return "law";
  if (issue?.source?.startsWith("Договор")) return "basis";
  if (issue?.source.startsWith("Регламент")) return "policy";
  if (issue?.source.startsWith("Шаблон")) return "template";
  if (issue?.source.startsWith("Параметры сделки")) return "deal";
  if (issue?.source.startsWith("Правила компании")) return "company";
  return ["policy","template","deal"].find(key=>hasSource(report.inputs,key)) || "basis";
}

function Parallel({report, selected}) {
  const current=report.findings.find(f=>f.code===selected) || report.findings[0];
  const [source,setSource]=useState(comparisonSource(current,report));
  const [sync,setSync]=useState(true);
  const left=useRef(null), right=useRef(null), driven=useRef(null);
  const [focus,setFocus]=useState(current?.code);
  const item=report.findings.find(f=>f.code===focus);
  const canSync=source==="policy" || source==="template";
  useEffect(()=>{
    // В момент первого эффекта диалог ещё закрыт и размеры обеих колонок нулевые.
    // Первую прокрутку выполняем после открытия, повторяем при смене ширины.
    const panes=[left.current,right.current];
    const align=new ResizeObserver(()=>{
      driven.current=null;
      for (const pane of panes) {
        const mark=pane.querySelector("mark,.cited");
        pane.scrollTop=mark ? mark.getBoundingClientRect().top-pane.getBoundingClientRect().top+pane.scrollTop-48 : 0;
      }
    });
    panes.forEach(pane=>align.observe(pane));
    return ()=>align.disconnect();
  },[focus,source]);
  function column(key,ref,other){
    if (key==="deal") return <section><strong>Параметры сделки</strong>
      <div className="parallel-text" tabIndex={0} ref={ref} aria-label="Сделка">
        <DealData data={report.inputs.deal} current={item} withHeading={false}/>
      </div>
    </section>;
    if (key==="company" || key==="law") return <section><strong>{item.source}</strong>
      <div className="parallel-text" tabIndex={0} ref={ref} aria-label={key==="law"?"Правовое основание":"Правила компании"}>
        <mark>{item.source_quote}</mark>
      </div>
    </section>;
    const quote=key==="basis"?item?.source_quote:key==="contract"?item?.quote:item?.source.startsWith(inputs[key])?item.source_quote:"";
    const text=report.inputs[key==="basis"?"contract":key];
    const start=quote ? text.indexOf(quote) : -1;
    return <section><strong>{key==="basis"?"Сопоставляемый пункт":inputs[key]}</strong>
      <div className="parallel-text" tabIndex={0} ref={ref} aria-label={key==="basis"?"Сопоставляемый пункт":inputs[key]}
        onPointerEnter={()=>driven.current=key} onFocus={()=>driven.current=key} onTouchStart={()=>driven.current=key}
        onScroll={e=>{
          if (!canSync || !sync || driven.current!==key) return;
          const el=e.currentTarget, dest=other.current;
          dest.scrollTop=el.scrollTop/Math.max(1,el.scrollHeight-el.clientHeight)*(dest.scrollHeight-dest.clientHeight);
        }}>
        {start<0 ? text : <>{text.slice(0,start)}<mark>{quote}</mark>{text.slice(start+quote.length)}</>}
      </div>
    </section>;
  }
  return <div className="modal-body">
    <div className="flex wrap parallel-options">
      <select aria-label="С чем сравнить" value={source} onChange={e=>setSource(e.target.value)}>
        {["policy","template","deal"].filter(key=>hasSource(report.inputs,key)).map(k=><option key={k} value={k}>{inputs[k]}</option>)}
        {comparisonSource(item,report)==="basis" && <option value="basis">Пункт договора</option>}
        {comparisonSource(item,report)==="law" && <option value="law">Правовое основание</option>}
        {comparisonSource(item,report)==="company" && <option value="company">Правила компании</option>}
      </select>
      {!!report.findings.length && <select aria-label="Перейти к замечанию" value={focus||""} onChange={e=>{
        const f=report.findings.find(x=>x.code===e.target.value);
        setFocus(f?.code);
        setSource(comparisonSource(f,report));
      }}><option value="">Весь текст</option>{report.findings.map(f=><option key={f.code} value={f.code}>{f.title}</option>)}</select>}
      {canSync && <button className="btn" aria-pressed={sync} onClick={()=>setSync(!sync)}>{sync?<Link2/>:<Link2Off/>}Прокрутка вместе</button>}
    </div>
    {item && <p className="comparison-note"><FindingLabels item={item}/>{item.reason}
      {source!==comparisonSource(item,report) || ["template","policy"].includes(source) ? <b> {item.source}</b> : null}
    </p>}
    <div className="parallel">{column("contract",left,right)}{column(source,right,left)}</div>
  </div>;
}

function Original({report, original}) {
  const [file,setFile]=useState(original);
  const [page,setPage]=useState(1);
  const [result,setResult]=useState(null);
  const [error,setError]=useState("");
  useEffect(()=>{
    setResult(null);setError("");
    if(!file) return;
    if(file.size>50*1024*1024){setError("Выберите PDF размером до 50 МБ.");return;}
    const controller=new AbortController();
    const reader=new FileReader();
    async function read(){
      const body=new FormData();
      body.append("file",file);
      const r=await requestApi("reports/"+report.id+"/preview/"+page,{method:"POST",body,signal:controller.signal});
      if(!r.ok) throw new Error((await r.json()).error);
      const blob=await r.blob();
      if(controller.signal.aborted) return;
      const total=Number(r.headers.get("X-Pages"));
      if(blob.type!=="image/png" || !blob.size || blob.size>9_000_000 ||
         !Number.isInteger(total) || total<page) throw new Error("Не удалось показать страницу PDF.");
      // Показываем только отрисованную страницу. Политика img-src разрешает
      // локальные data: PNG, а адреса blob: в этом окне блокируются.
      reader.onload=()=>{
        if(!controller.signal.aborted) setResult({url:reader.result,total});
      };
      reader.onerror=()=>setError("Не удалось прочитать страницу PDF.");
      reader.readAsDataURL(blob);
    }
    read().catch(e=>{if(!controller.signal.aborted)setError(e.message||"Не удалось показать PDF.");});
    return ()=>{controller.abort();reader.abort();};
  },[file,page,report.id]);
  return <div className="modal-body pdf-sheet">
    <div className="flex between wrap">
      <label className="btn file-attach">Выбрать PDF<input type="file" accept=".pdf" aria-label="Выбрать PDF" onChange={e=>{
        if(e.target.files[0]){setFile(e.target.files[0]);setPage(1);}
        e.target.value="";
      }}/></label>
      {result&&<div className="flex"><button aria-label="Предыдущая страница" className="icon-btn" disabled={page===1} onClick={()=>setPage(page-1)}><ChevronLeft/></button>
        {page} из {result.total}
        <button aria-label="Следующая страница" className="icon-btn" disabled={page>=result.total} onClick={()=>setPage(page+1)}><ChevronRight/></button></div>}
    </div>
    <p className="subtle">Текст файла сверяется с проверенной редакцией. На странице выделены найденные дословные цитаты. Исходный PDF не сохраняется.</p>
    {error?<p role="alert" className="message error">{error}</p>:result?
      <img src={result.url} alt={"Страница договора "+page} onError={()=>setError("Не удалось показать страницу PDF.")}/>:
      file&&<Busy>Открываем страницу…</Busy>}
  </div>;
}

export default function Inspector({report,original,selected,visit,children}){
  const [tool,setTool]=useState("");
  const tools={map:["Карта рисков",ChartNoAxesColumn],pair:["Сверить документы",Columns2],pdf:["Исходный PDF",FileSearch]};
  return <>
    <div className="inspection-tools">{Object.entries(tools).filter(([id])=>id!=="pair" || report.findings.length || ["policy","template","deal"].some(k=>hasSource(report.inputs,k))).map(([id,[label,Icon]])=>
      <button key={id} onClick={()=>setTool(id)}><Icon size={17}/>{label}</button>)}{children}</div>
    {tool&&<Dialog title={tools[tool][0]} wide={tool!=="map"} onClose={()=>setTool("")}>
      {tool==="map"?<Coverage report={report} visit={row=>{setTool("");visit(row);}}/>:
       tool==="pdf"?<Original report={report} original={original}/>:<Parallel report={report} selected={selected}/>}
    </Dialog>}
  </>;
}
