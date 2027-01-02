import {useArtwork} from "./useArtwork";
import React, {useEffect, useRef, useState} from "react";
import {DraftList} from "./Drafts";
import {ArrowRight, ArrowUpDown, Check, CheckCheck, ChevronRight, Clock3, FilePenLine, FileText,
  Files, FileUp, History, Inbox, LibraryBig, Plus, Search, SearchX, SlidersHorizontal, UserRoundCheck} from "lucide-react";
import {acceptedFiles, api, Busy, decisions, formatDate} from "./common";
import {dueDate} from "./Approval";

const statuses = {pending:decisions.pending,forward:"К согласованию",return:"На доработку"};
const orders = {
  recent: ["Сначала новые", (a,b) => b.created_at.localeCompare(a.created_at)],
  oldest: ["Сначала старые", (a,b) => a.created_at.localeCompare(b.created_at)],
  title: ["По названию", (a,b) => a.title.localeCompare(b.title,"ru",{numeric:true})],
  remaining: ["Больше нерешённых", (a,b) => (b.count-b.reviewed)-(a.count-a.reviewed)],
};
const plural = new Intl.PluralRules("ru");
function amount(value,one,few,many) {
  return value+" "+({one,few}[plural.select(value)] || many);
}

function ReportRow({row,user}) {
  const archived = Boolean(row.next_id);
  const role = row.owner_id !== user.id ? "От " + row.owner_name : row.assignee_id ? "Согласующий — " + row.assignee_name : "";
  return <a className="history-row" href={"#review/" + row.id}>
    <span className="file-symbol" aria-hidden="true"><FileText size={21}/></span>
    <span className="row-name"><strong>{row.title}</strong>
      <small>{formatDate(row.created_at)}{(archived || row.version>1) && " · Версия " + row.version}{role && " · " + role}</small>
      {row.approval_due_on && <small><span className={row.approval_overdue ? "approval-late" : undefined}>
        {row.approval_overdue ? "Просрочено · срок " : "Срок до "}{dueDate(row.approval_due_on)}</span></small>}
    </span>
    <span className="row-progress">
      {row.count ? <>Рассмотрено {row.reviewed} из {row.count}
        <span className="progress-track" aria-hidden="true"><i style={{width:100*row.reviewed/row.count+"%"}}/></span>
      </> : <><Check size={15} aria-hidden="true"/> Без замечаний</>}
    </span>
    <span className={"status " + (archived ? "archive" : row.decision)}>
      {archived ? "Предыдущая версия" : row.approval_status==="approved" ? "Согласован" : statuses[row.decision]}
    </span>
    <ChevronRight className="row-chevron" size={17} aria-hidden="true"/>
  </a>;
}

function Summary({active,pending,incoming}) {
  return <div className="totals">
    {[["active","Актуальные проверки",active.length,Files],["incoming","Мне на согласование",incoming.length,Inbox],
      ["pending","На рассмотрении",pending.length,Clock3],["done","С решением",active.length-pending.length,CheckCheck]
    ].map(([key,title,value,Icon]) => <a key={key} href={"#history/" + key} className={"stat-"+key}>
      <span className="stat-icon" aria-hidden="true"><Icon size={21}/></span>
      <span className="stat-title">{title}</span><strong>{value}</strong>
    </a>)}
  </div>;
}

function nextStep(pending,incoming) {
  // Переданную сотруднику проверку владелец видит только для чтения.
  const available = pending.filter(row=>!row.assignee_id);
  if (incoming.length) return {
    message:"На согласовании у вас " + amount(incoming.length,"договор","договора","договоров") + ".",
    url:incoming.length===1 ? "#review/"+incoming[0].id : "#history/incoming",
    action:incoming.length===1 ? "Открыть договор" : "К согласованию"
  };
  if (!available.length) return {
    message:pending.length ? "Ожидается решение коллег." : "Все актуальные проверки завершены."
  };
  const left=available.reduce((total,row)=>total+row.count-row.reviewed,0);
  return {
    message:left ? "Осталось рассмотреть " + amount(left,"замечание","замечания","замечаний") + "."
      : "Осталось принять решение по " + amount(available.length,"договору","договорам","договорам") + ".",
    action:available.length===1 ? "Продолжить проверку" : "Открыть список",
    url:available.length===1 ? "#review/"+available[0].id : "#history/pending"
  };
}

function StepArt({icon:Icon,number}) {
  return <div className="step-art" aria-hidden="true"><Icon strokeWidth={1.7}/><span>{number}</span></div>;
}

function WorkspaceIntro({rows=[],user,onNew,onFile,hasDraft=false}) {
  const panel=useArtwork();
  const chooser=useRef(null);
  const [dragging,setDragging]=useState(false);
  const [error,setError]=useState("");
  function choose(files) {
    setDragging(false);
    if(!files?.length) return;
    if(files.length!==1) return setError("Перетащите один договор.");
    setError("");
    onFile(files[0]);
  }
  const active=rows.filter(row=>!row.next_id);
  const pending=active.filter(row=>row.decision==="pending");
  const incoming=pending.filter(row=>row.assignee_id===user.id);
  const first=!rows.length && !hasDraft;
  const step=rows.length ? nextStep(pending,incoming) : {
    message:hasDraft ? "Продолжите работу с черновиком или загрузите другой договор." :
      "Для проверки достаточно договора. При желании добавьте шаблон, регламент и условия сделки."
  };
  return <section className={"panel workspace-intro"+(first?" onboarding":"")}>
    <div className="page-title" data-drop={dragging}
      onDragOver={event=>{
        if(!event.dataTransfer.types.includes("Files")) return;
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={event=>{if(!event.currentTarget.contains(event.relatedTarget)) setDragging(false);}}
      onDrop={event=>{event.preventDefault();choose(event.dataTransfer.files);}}>
      <div className="desk-copy">
        <h1>Обзор проверок</h1>
        <p>{step.message}</p>
        <div className="desk-actions">
          <button className="btn primary" onClick={onNew}><Plus/>Новая проверка</button>
          {step.url ? <a href={step.url} className="btn">{step.action}<ArrowRight/></a> :
            first && <a className="btn" href="#library"><LibraryBig/>Открыть библиотеку</a>}
        </div>
        <input hidden ref={chooser} type="file" accept={acceptedFiles}
          onChange={event=>{choose(event.target.files);event.target.value="";}}/>
        <div className="desk-upload">
          <button type="button" className="text-button" onClick={()=>chooser.current.click()}>
            <FileUp size={16}/>Загрузить договор
          </button>
          <span>или перетащить файл сюда</span>
        </div>
        {error && <span role="alert" className="message error">{error}</span>}
      </div>
      <div ref={panel} className="desk-art" aria-hidden="true">
        <div className="desk-contract">
          <div className="desk-paper"><img src="/assets/mark.svg" alt=""/><i/><i/><i/><i/><i/></div>
          <div className="desk-seal"><Check size={31} strokeWidth={3}/></div>
        </div>
        <div className="season-scene"/>
      </div>
    </div>
    {first && <div className="welcome-steps">
      <div><StepArt icon={Files} number="01"/><h2>Документы</h2><p>Загрузите договор или вставьте текст. При необходимости выберите шаблон и регламент из библиотеки.</p></div>
      <div><StepArt icon={FilePenLine} number="02"/><h2>Замечания</h2><p>Сравните найденные расхождения с источниками. Примите или отклоните правки.</p></div>
      <div><StepArt icon={UserRoundCheck} number="03"/><h2>Решение</h2><p>Примите решение по договору или передайте проверку коллеге.</p></div>
    </div>}
    {!!rows.length && <Summary active={active} pending={pending} incoming={incoming}/>}
  </section>;
}

function EmptyHistory({filtered,reset}) {
  const Icon=filtered?SearchX:History;
  return <div className="history-empty">
    <span aria-hidden="true"><Icon size={31}/></span>
    <h2>{filtered ? "По вашему запросу ничего не найдено." : "История пока пуста"}</h2>
    {filtered ? <button className="text-button" onClick={reset}>Сбросить фильтры</button> :
      <p>Здесь появятся проверенные договоры и их версии.</p>}
  </div>;
}

function filterRows(rows,user,scope,term,order) {
  const filters = {
    all:()=>true,active:row=>!row.next_id, done:row=>!row.next_id && row.decision!=="pending", archive:row=>!!row.next_id,
    incoming:row=>!row.next_id && row.assignee_id===user.id && row.decision==="pending",
    outgoing:row=>row.owner_id===user.id && row.assignee_id,
    overdue:row=>row.approval_overdue,
  };
  return rows.filter(row => (Object.hasOwn(filters,scope) ? filters[scope](row) : !row.next_id && row.decision===scope)
    && row.title.toLowerCase().includes(term.trim().toLowerCase())).sort(orders[order][1]);
}

export default function Overview({user, history, initial, drafts=[], resume, onNew, onFile}) {
  const [rows, setRows] = useState(null);
  const [error,setError] = useState("");
  const [term,setTerm] = useState("");
  const [scope,setScope] = useState(["all","active","incoming","pending","done","outgoing","forward","return","archive","overdue"].includes(initial) ? initial : "all");
  const [order,setOrder] = useState("recent");
  useEffect(() => {
    const controller = new AbortController();
    const refresh = () => api("reports","GET",undefined,controller.signal)
      .then(items=>{setRows(items);setError("");}).catch(e=>{if (!controller.signal.aborted) setError(e.message);});
    refresh();
    const timer=setInterval(()=>{if (!document.hidden) refresh();},30000);
    window.addEventListener("focus",refresh);
    return () => {clearInterval(timer);controller.abort();window.removeEventListener("focus",refresh);};
  }, []);
  const shown = rows && (history ? filterRows(rows,user,scope,term,order) : rows.filter(row=>!row.next_id).slice(0,6));
  const filtered=scope!=="all" || !!term.trim();
  const reset = () => {setTerm(""); setScope("all");};
  const recent = !history && rows?.filter(row=>Date.parse(row.created_at)>=Date.now()-30*86400000).length;
  return <div className={history ? "overview" : "overview dashboard"}>
    {history && <div className="page-title"><h1>История проверок</h1>
      <button className="btn primary" onClick={onNew}><Plus/>Новая проверка</button>
    </div>}
    {error && <p className="message error">{error}</p>}
    {!rows && !error && <Busy>Загружаем историю…</Busy>}
    {!history && (rows || error) && <WorkspaceIntro user={user} rows={rows || []} onNew={onNew} onFile={onFile} hasDraft={!!drafts.length}/>}
    <DraftList items={drafts} resume={resume}/>
    {rows && (history || rows.length>0) && <div className="panel history">
      {history && rows.length>0 && <div className="filters flex wrap">
        <label><Search size={18}/><input type="search" value={term} onChange={event => setTerm(event.target.value)} placeholder="Поиск по названию" aria-label="Поиск по названию"/></label>
        <label><SlidersHorizontal size={17}/><select aria-label="Фильтр по решению" value={scope} onChange={event => setScope(event.target.value)}>
          <option value="all">Все проверки</option>
          <option value="active">Актуальные проверки</option>
          <option value="incoming">Мне на согласование</option>
          <option value="outgoing">Переданы сотрудникам</option>
          <option value="overdue">Просроченные</option>
          <option value="done">С решением</option>
          <option value="archive">Предыдущие версии</option>
          {Object.entries(statuses).map(([key,label]) => <option value={key} key={key}>{label}</option>)}
        </select></label>
        <label><ArrowUpDown size={17}/><select aria-label="Сортировка" value={order} onChange={e=>setOrder(e.target.value)}>
          {Object.entries(orders).map(([key,[title]]) => <option key={key} value={key}>{title}</option>)}
        </select></label>
      </div>}
      {!history && <div className="flex between list-title">
        <div><h2>Последние проверки</h2>
          <p className="subtle">{amount(recent,"проверка","проверки","проверок")} за 30 дней с учётом версий</p>
        </div><a href="#history" className="text-button">Все проверки <ArrowRight size={16}/></a>
      </div>}
      {history && shown.length>0 && filtered && <div className="filter-results">
        <span aria-live="polite">Найдено {shown.length} из {rows.length}</span>
        <button className="text-button" onClick={reset}>Сбросить фильтры</button>
      </div>}
      {shown.length===0 && <EmptyHistory filtered={rows.length>0 && filtered} reset={reset}/>}
      {shown.map(row => <ReportRow key={row.id} row={row} user={user}/>)}
    </div>}
  </div>;
}
