import React,{useEffect,useRef,useState} from "react";
import {Send, MessageCircle, BookOpen} from "lucide-react";
import {Dialog, api, Busy} from "./common";
import "./tools.css";

export default function Assistant({report}){
  const [open,setOpen]=useState(false);
  const [query,setQuery]=useState("");
  const [messages,setMessages]=useState([]);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const end=useRef(null), request=useRef(null);
  useEffect(()=>()=>request.current?.abort(),[]);
  useEffect(()=>{if(open) end.current?.scrollIntoView({block:"nearest"});},[messages,open,busy]);
  function close(){request.current?.abort();setOpen(false);setBusy(false);setError("");}
  async function ask(question) {
    if(!question.trim()||busy)return;
    const ac=new AbortController();
    request.current=ac;
    setError("");setBusy(true);setQuery(question);
    try{
      const answer=await api("reports/"+report.id+"/questions","POST",{question:question.trim()},ac.signal);
      if(!ac.signal.aborted){
        setMessages(rows=>[...rows.slice(-11),{question,...answer}]);setQuery("");
      }
    } catch(e){if(!ac.signal.aborted)setError(e.message);}
    finally{if(!ac.signal.aborted)setBusy(false);}
  }
  return <><button onClick={()=>setOpen(true)}><MessageCircle size={17}/>Спросить о договоре</button>
    {open&&<Dialog title="Вопросы по договору" onClose={close}>
      <div className="modal-body sw-answers">
        <p className="subtle">{report.title} · Версия {report.version}. Ответы формируются на этом компьютере. Сверяйте выводы с цитатами.</p>
        {!messages.length&&!busy&&["Какие риски требуют внимания?",...(report.law ? ["Какие правовые риски есть в договоре?"] : []),"Какие обязательства есть у сторон?"].map(q=>
          <button key={q} className="btn" onClick={()=>ask(q)}>{q}</button>)}
        {messages.map((m,i)=><section key={i}>
          <div className="sw-question">{m.question}</div>
          <small>{{local:"Локальная модель",search:"Поиск по материалам",report:"Из отчёта",rules:"Сверка"}[m.method]}</small>
          <p>{m.answer}</p>
          {m.sources.map((row,j)=><details key={j} open={j===0}>
            <summary><BookOpen size={14}/> {row.source} · {row.location}</summary>
            <blockquote>{row.quote}</blockquote>
            {row.url && <a target="_blank" rel="noopener noreferrer" href={row.url}>Открыть текст нормы ↗</a>}
          </details>)}
        </section>)}
        {busy&&<Busy>Проверяем основания…</Busy>}
        {error&&<p role="alert">{error}</p>}<div ref={end}/>
      </div>
      <form className="dialog-foot flex sw-ask" onSubmit={e=>{e.preventDefault();ask(query);}}>
        <input aria-label="Вопрос о договоре" autoFocus maxLength="500" placeholder="Задайте вопрос о договоре" value={query} disabled={busy} onChange={e=>setQuery(e.target.value)}/>
        <button className="btn primary" aria-label="Задать вопрос" disabled={busy||!query.trim()}><Send/></button>
      </form>
    </Dialog>}</>;
}
