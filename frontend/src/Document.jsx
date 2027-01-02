import React, {useEffect, useRef, useState} from "react";
import {MessageCircle, Pencil, RefreshCw} from "lucide-react";
import {inputs, numbers} from "./common";
import ContractComments, {ParagraphCommentButton, useContractComments} from "./ContractComments";
import {findingKind, findingRisk, kindLabels, legacyRequest, riskLabels, stateLabels} from "./findings.mjs";

const emphasis = {
  payment: /(?:\d+|[а-яё]+)(?:\s*\([^)]+\))?\s+(?:календарн\w*|рабоч\w*|банковск\w*)[а-яё]*\s+(?:день|дня|дней)(?:\s+(?:со?\s+дня|с\s+момента|после)\s+[^,.;\n]{1,90})?/i,
  amount: /\d[\d \u00a0]*(?:[.,]\d+)?\s*(?:₽|руб[а-яё]*)/i,
  price_change: /(?:измен[а-яё]*|пересм[а-яё]*|увелич[а-яё]*)[^.,]{0,80}/i,
};

function Highlight({text, item}) {
  const part = text.match(emphasis[item.code === "acceptance" ? "payment" : item.code] || /$^/);
  const target = part?.[0] || item.quote || text;
  const start = text.indexOf(target);
  if (start < 0) return text;
  return <>{text.slice(0,start)}<mark>{target}</mark>{text.slice(start + target.length)}</>;
}

export function hasSource(values,key) {
  return key==="deal" ? Object.values(values.deal).some(v=>v!=null && v!=="") : !!values[key];
}

export function DealData({data, current, focus, withHeading=true}) {
  return <div className="deal-data">
    {withHeading && <h2>Параметры сделки</h2>}
    {Object.entries(numbers).map(([key,label]) => {
      if (data[key]==null || data[key]==="") return null;
      const active = current?.source?.startsWith("Параметры сделки") && key.startsWith(current.code);
      return <div key={key} className={active ? "cited" : ""} ref={active ? focus : null}>
        <span>{label}</span><strong>{data[key].toLocaleString("ru-RU")}</strong>
      </div>;
    })}
  </div>;
}

export default function Document({report, section, selected, jump, navigate, edit, pick}) {
  const paper = useRef(null);
  const focus = useRef(null);
  const [showComments,setShowComments] = useState(false);
  const [lineNumber,setLineNumber] = useState(null);
  const showContractComments = section==="contract" && showComments;
  const comments = useContractComments(report,showContractComments);
  useEffect(() => {
    if (!paper.current) return;
    if (!jump) {
      paper.current.scrollTop = 0;
      return;
    }
    if (!focus.current) {
      paper.current.scrollTop = 0;
      return;
    }
    const root = paper.current;
    const target = focus.current;
    const top = target.getBoundingClientRect().top - root.getBoundingClientRect().top + root.scrollTop;
    root.scrollTo({top: Math.max(0, top - 75),
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth"});
  }, [jump, section, report.id]);
  const current = report.findings.find(f => f.code === selected) || report.coverage?.find(row=>row.code===selected && row.quote);
  const text = section==="basis" ? report.inputs.contract : report.inputs[section];
  const lines = section === "deal" ? [] : text.split(/\r?\n/);
  let paragraph = 0;
  function decorate(line, index) {
    const row = line.trim();
    if (!row) return null;
    paragraph++;
    const title = index === 0 && !/^\d+[.)]/.test(row) && row.length < 110;
    const heading = /^\d+[.)]\s+[^\d.!?;]{2,65}$/.test(row);
    const matches = f => f.quote ? row.includes(f.quote) : f.location === "Раздел " + row;
    const issue = section === "contract" ? (current && matches(current) ? current : report.findings.find(matches)) : null;
    const cited = section==="basis" ? current?.source_quote && row.includes(current.source_quote) : (section==="template" || section==="policy") && current?.source_quote &&
      current.source.startsWith(inputs[section]+" · ") && row.includes(current.source_quote);
    const focused = issue?.code === selected && !!issue || cited;
    const Tag = title ? "h2" : heading ? "h3" : "p";
    const description = issue?.status
      ? [issue.title,legacyRequest(issue),kindLabels[findingKind(issue)],riskLabels[findingRisk(issue)],stateLabels[issue.status]].filter(Boolean).join(" · ")
      : issue?.title;
    const style = [issue && "annotated",issue && "risk-"+findingRisk(issue),focused && "focused",cited && "cited"].filter(Boolean).join(" ");
    const body = <Tag key={index} ref={focused ? focus : null} className={style}>
      {issue ? <button className="source-line" onClick={() => pick(issue.code)} title={description} aria-description={description}>
        <Highlight text={row} item={issue}/>
      </button> : row}
    </Tag>;
    const thread = comments.threads.get(index);
    if (!showContractComments || !(comments.state?.can_write || thread)) return body;
    return <div key={index} className="contract-comment-row">
      {body}
      <ParagraphCommentButton number={paragraph} thread={thread} open={()=>setLineNumber(index)}/>
    </div>;
  }
  return <section className="panel document" tabIndex={-1} aria-label="Исходные материалы">
    <div className="tabs paper-tabs">
      {Object.entries(inputs).filter(([key])=>hasSource(report.inputs,key)).map(([field,label]) =>
        <button key={field} onClick={() => navigate(field)} aria-pressed={(section==="basis" ? "contract" : section)===field}>{label}</button>)}
      {edit && <button className="pencil" title="Изменить данные и проверить заново" aria-label="Изменить данные" onClick={edit}><Pencil size={18}/></button>}
    </div>
    {section==="contract" && <div className="contract-comment-toolbar">
      <button type="button" className="text-button" aria-pressed={showComments}
        onClick={()=>setShowComments(open=>!open)}><MessageCircle size={16}/>Комментарии
      </button>
      {showContractComments && comments.state && <small className="subtle">
        {comments.state.can_write ? "Выберите абзац" :
          comments.threads.size ? "Выберите обсуждение" : "Нет комментариев"}
      </small>}
      {showContractComments && comments.loadError && <button type="button" className="text-button"
        onClick={comments.refresh}><RefreshCw size={16}/>Обновить</button>}
    </div>}
    {showContractComments && comments.loadError && <p className="contract-comment-error message error" role="alert">
      {comments.loadError}
    </p>}
    <div className="paper" ref={paper}>
      {section === "deal" ? <DealData data={text} current={current} focus={focus}/> : lines.map(decorate)}
    </div>
    {current?.status && <button className="back-to-card text-button" onClick={()=>pick(current.code)}>К замечанию</button>}
    {showContractComments && lineNumber!==null && <ContractComments key={lineNumber}
      data={comments} line={lineNumber} excerpt={lines[lineNumber]?.trim()} close={()=>setLineNumber(null)}/>}
  </section>;
}
