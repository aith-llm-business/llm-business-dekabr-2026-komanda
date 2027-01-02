import React, {useRef, useState} from "react";
import {UserRoundCheck, Check, CircleCheck, CircleAlert, CircleHelp, CircleX, ChevronDown, Pencil, GitCompare, ArrowRight, Files, RefreshCw, GitPullRequest,
  FileCheck2, Undo2, Download, Plus, FileText, FileJson, MessageSquareText, CornerUpLeft} from "lucide-react";
import {api, requestApi, Busy, Dialog, decisions, formatDate, methods, useUnsavedChanges, UnsavedChanges} from "./common";
import Document from "./Document";
import Assistant from "./Assistant";
import Inspector from "./Inspector";
import Comparison from "./Comparison";
import {ApprovalDialog, ApprovalPanel} from "./Approval";
import FindingLabels from "./FindingLabels";
import {FeedbackSelect, feedbackLabel} from "./Insights";
import {KnowledgeSnapshot} from "./Knowledge";
import {allFindings, filterOptions, findingKind, findingRisk, matchesFinding, proposalLabel} from "./findings.mjs";

function FindingFilters({findings,filters,filter,shown}) {
  function select(field,label,all) {
    return <select value={filters[field]} aria-label={label}
      onChange={event=>filter({...filters,[field]:event.target.value})}>
      <option value="all">{all}</option>
      {filterOptions(findings,filters,field).map(({key,title,count})=>
        <option key={key} value={key}>{title} · {count}</option>)}
    </select>;
  }
  return <div className="finding-filters" role="group" aria-label="Фильтры замечаний">
    <div className="flex wrap">
      {select("kind","Тип замечания","Все типы замечаний")}
      {select("risk","Уровень риска","Все уровни риска")}
    </div>
    <div className="flex between wrap">
      <label><input type="checkbox" checked={filters.pendingOnly}
        onChange={event=>filter({...filters,pendingOnly:event.target.checked})}/>Осталось рассмотреть</label>
      <span role="status">Показано {shown} из {findings.length}</span>
    </div>
  </div>;
}

function ChangeDialog({item, kind, close, save, busy, error, closeGuard}) {
  const dismiss = kind === "dismiss";
  const withReason = dismiss || item.status === "dismissed";
  const [feedback,setFeedback] = useState(item.feedback || "other");
  const [note, setNote] = useState(item.note);
  const [edit, setEdit] = useState(item.edited_suggestion || item.suggestion);
  const [confirm,setConfirm] = useState(false);
  const changed = note !== item.note || edit !== (item.edited_suggestion || item.suggestion)
    || (withReason && feedback !== (item.feedback || "other"));
  useUnsavedChanges(changed);
  const requestClose = () => changed ? setConfirm(true) : close();
  React.useLayoutEffect(()=>{
    closeGuard.current = changed ? requestClose : null;
    return () => {closeGuard.current=null;};
  },[changed,closeGuard]);
  return <><Dialog title={dismiss ? "Отклонить замечание" : "Редакция сотрудника"} onClose={requestClose} busy={busy}>
    <form onSubmit={event => {
      event.preventDefault();
      save({...item, note:note.trim(), edited_suggestion: edit === item.suggestion ? "" : edit.trim(),
        status: dismiss ? "dismissed" : item.status, ...(withReason ? {feedback} : {})});
    }}>
      <div className="modal-body">
        <strong>{item.title}</strong>
        {!dismiss && <label className="label">{proposalLabel(item)}
          <textarea maxLength={4000} rows="4" value={edit} onChange={event => setEdit(event.target.value)}/>
        </label>}
        {withReason && <FeedbackSelect value={feedback} onChange={setFeedback}/>}
        <label className="label">{dismiss ? "Причина отклонения" : "Комментарий"}
          <textarea rows="3" maxLength={4000} required={dismiss || item.status === "dismissed"} value={note}
            onChange={event => setNote(event.target.value)} placeholder={dismiss ? "Почему замечание не относится к этой сделке?" : "При необходимости поясните решение"}/>
        </label>
        {error && <p className="message error" role="alert">{error}</p>}
      </div>
      <div className="dialog-foot flex end">
        <button type="button" className="btn" onClick={requestClose} disabled={busy}>Отмена</button>
        <button className="btn primary" disabled={busy || (dismiss || item.status === "dismissed") && !note.trim() || !dismiss && !edit.trim()}>
          {dismiss ? "Отклонить замечание" : "Сохранить"}
        </button>
      </div>
    </form>
  </Dialog>
  {confirm && <UnsavedChanges resume={()=>setConfirm(false)} discard={close}/>}</>;
}

function sourceEvidence(item) {
  if (!item.source.startsWith("Параметры сделки") || !/^\d+$/.test(item.source_quote)) return item.source_quote;
  const amount = Number(item.source_quote);
  const number = amount.toLocaleString("ru-RU");
  if (item.code==="amount") return number + " ₽";
  const forms = {one:"календарный день",few:"календарных дня",many:"календарных дней"};
  const unit = forms[new Intl.PluralRules("ru-RU").select(amount)];
  return number + " " + unit + (item.code==="payment" ? " после подписания акта" : " на приёмку результата");
}

function Finding({item, active, expand, showEvidence, edit, change, locked, busy}) {
  const {status, code} = item;
  const StatusIcon = status === "accepted" ? CircleCheck : status === "dismissed" ? CircleX : findingKind(item) === "clarify" ? CircleHelp : CircleAlert;
  const sourceTab = item.source.startsWith("Договор") ? "basis" : item.source.startsWith("Шаблон") ? "template" : item.source.startsWith("Регламент") ? "policy" : "deal";
  const sourceLabel = sourceTab === "deal" && item.source.startsWith("Параметры сделки") ? "Параметры сделки" : item.source;
  const evidence = sourceEvidence(item);
  return <article className={["issue","risk-"+findingRisk(item),status,active && "expanded"].filter(Boolean).join(" ")} data-code={code}>
    <button className="issue-toggle" aria-expanded={active} onClick={expand}>
      <StatusIcon className="issue-status" aria-hidden="true" size={23}/>
      <span>{item.title}<FindingLabels item={item} showStatus/></span>
      <ChevronDown size={19} className="arrow" aria-hidden="true"/>
    </button>
    {active && <div className="issue-detail">
      <div className="explanation">
        <p>{item.reason}</p>
      </div>
      <div className="refs">
        <div><button onClick={()=>showEvidence("contract")}>{item.location.startsWith("п.") ? "В договоре · " : ""}{item.location}</button>
          <p>{item.quote || "Подходящий пункт не найден"}</p></div>
        <div>{item.law_url ? <><a href={item.law_url} target="_blank" rel="noopener noreferrer">{item.source} ↗</a>
          <small className="subtle"> · ред. {item.law_version}</small></> : evidence && !item.source.startsWith("Правила компании") ? <button onClick={()=>showEvidence(sourceTab)}>{sourceLabel}</button> :
          <strong>{item.source}</strong>}
          {evidence && <p>{evidence}</p>}</div>
      </div>
      <div className="proposal">
        <button className="proposal-heading" disabled={locked || busy} onClick={() => edit("edit")}>
          {locked ? <FileText size={17}/> : <Pencil size={17}/>}
          {proposalLabel(item)}
          {item.edited_suggestion && <small>Редакция сотрудника</small>}
        </button>
        <p>{item.edited_suggestion || item.suggestion}</p>
      </div>
      {item.feedback && status==="dismissed" && <p className="subtle">{feedbackLabel(item.feedback)}</p>}
      {item.note && <p className="note"><MessageSquareText size={16}/>{item.note}</p>}
      {!locked && <div className="flex wrap actions">
        {status === "pending" ? <>
          <button className="btn primary" disabled={busy} onClick={() => change({...item, status:"accepted"})}><Check/>Принять</button>
          <button className="btn" disabled={busy} onClick={() => edit("dismiss")}>Отклонить</button>
        </> : <button className="btn" disabled={busy} onClick={() => status==="dismissed" && item.note
          ? edit("reconsider") : change({...item,status:"pending"})}><Undo2/>Пересмотреть</button>}
      </div>}
    </div>}
  </article>;
}

function ExportDialog({report, close}) {
  const [working,setWorking] = useState("");
  const [error,setError] = useState("");
  const [protocol,setProtocol] = useState(false);
  const files = protocol ? [["protocol-pdf","PDF","Для чтения и печати"],["protocol-docx","Word","Для редактирования"]] : [["pdf","PDF","Для чтения и печати"],["docx","Word","Для редактирования"],["json","JSON","Исходные материалы и результаты"]];
  if(!protocol && report.findings.some(f=>f.status==="accepted")) files.push(["changes-docx","Договор с исправлениями","Word с пометками и комментариями по тексту договора. Исходная вёрстка не переносится."]);
  async function download(ext) {
    setWorking(ext);
    setError("");
    try {
      const response = await requestApi("reports/" + report.id + "/export/" + ext);
      if (!response.ok) {
        const detail = await response.json().catch(()=>null);
        setError(detail?.error || "Отчёт не удалось скачать. Повторите попытку.");
        return;
      }
      const url = URL.createObjectURL(await response.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = report.title.replace(/[\\/:*?"<>|]/g,"_").slice(0,100) + (ext==="changes-docx" ? " — исправления.docx" : (protocol ? " — протокол разногласий." : " — отчёт.") + ext.replace("protocol-",""));
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
      close();
    } catch {
      setError("Не удалось скачать отчёт. Проверьте соединение и повторите попытку.");
    } finally {setWorking("");}
  }
  return <Dialog title="Скачать отчёт" onClose={close} busy={!!working}>
    <div className="tabs account-tabs">
      <button aria-pressed={!protocol} disabled={!!working} onClick={()=>setProtocol(false)}>Отчёт</button>
      <button aria-pressed={protocol} disabled={!!working} onClick={()=>setProtocol(true)}>Протокол разногласий</button>
    </div>
    <div className="modal-body">
      {protocol ? <p className="subtle">{report.findings.some(item=>item.status==="accepted")
        ? "В протокол войдут только принятые замечания и предложенные правки."
        : "Пока нет принятых замечаний. В протоколе не будет предложенных правок."}</p> :
        report.decision === "pending" && <p className="subtle">Решение по договору пока не принято.</p>}
      {files.map(([ext,name,desc]) =>
        <button key={ext} className="file-format" disabled={!!working} onClick={() => download(ext)}>
          {ext === "json" ? <FileJson/> : <FileText/>}<span><strong>{name}</strong><small>{desc}</small></span>
          {working === ext ? <Busy/> : <Download size={18}/>}
        </button>
      )}
      {error && <p className="message error" role="alert">{error}</p>}
    </div>
  </Dialog>;
}

function AssignmentDialog({report, close, onSaved}) {
  const revoke = !!report.assignee_id;
  const [members,setMembers] = useState(null);
  const [target,setTarget] = useState("");
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  React.useEffect(() => {
    if (!revoke) api("approvers").then(setMembers).catch(e=>setError(e.message));
  },[revoke]);
  async function send() {
    setBusy(true);
    setError("");
    try {
      const result = await api("reports/" + report.id + "/assign","POST",{
        revision:report.revision, assignee_id:revoke ? null : target
      });
      onSaved(result);
      close();
    } catch (e) {setError(e.message);}
    finally {setBusy(false);}
  }
  return <Dialog title={revoke ? "Отозвать доступ" : "Передать на согласование"} onClose={close} busy={busy}>
    <div className="modal-body assignment-options">
      <strong>{report.title}</strong>
      {revoke ? <p>Пользователь «{report.assignee_name}» потеряет доступ к проверке. Все сохранённые правки и решения останутся в отчёте.</p> :
        !members ? !error && <Busy>Загружаем список…</Busy> : !members.length ?
        <p>Нет доступных согласующих. Попросите администратора назначить согласующего.</p> :
        <>
          <label className="label">Согласующий
            <select value={target} onChange={event=>setTarget(event.target.value)} disabled={busy}>
              <option value="">Выберите сотрудника</option>
              {members.map(person => <option value={person.id} key={person.id}>{person.name} · № {person.id.slice(0,8).toUpperCase()}</option>)}
            </select>
          </label>
          <p className="subtle">Сверьте номер с профилем получателя. Сотрудник сможет просмотреть материалы, скачать отчёт и принять решение. Вы сможете следить за проверкой и отозвать доступ.</p>
        </>}
      {error && <p className="message error" role="alert">{error}</p>}
    </div>
    <div className="dialog-foot flex end wrap">
      <button className="btn" onClick={close} disabled={busy}>Отмена</button>
      <button className="btn primary" disabled={busy || (!revoke && !target)} onClick={send}>
        {busy ? "Сохраняем…" : revoke ? "Отозвать" : "Передать"}
      </button>
    </div>
  </Dialog>;
}

export default function Review({user,report, setReport, onNew, detail, original, beforeLeave}) {
  const {id,findings,decision} = report;
  const [filters,setFilters] = useState(allFindings);
  const visible = findings.filter(f=>matchesFinding(f,filters));
  const [selected, setSelected] = useState((findings.find(f => f.status === "pending") || findings[0])?.code);
  const [section, setSection] = useState("contract");
  const [jump,setJump] = useState(0);
  const [dialog, setDialog] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [choice, setChoice] = useState("");
  const [comment, setComment] = useState(report.comment);
  const reviewPanel = useRef(null);
  const closeGuard = useRef(null);
  const saving = useRef(null);
  const latestComment = useRef(comment);
  React.useLayoutEffect(()=>{latestComment.current=comment;},[comment]);
  const total = findings.length;
  const done = findings.filter(f => f.status !== "pending").length;
  const pending = findings.find(f=>f.status==="pending");
  const hiddenPending = pending && !visible.some(f=>f.status==="pending");
  const accepted = findings.filter(f=>f.status==="accepted");
  const finalized = decision !== "pending";
  const owner = report.owner_id === user.id;
  const delegated = Boolean(report.assignee_id);
  const approval = report.approval;
  const routed = approval?.status === "active";
  const archived = !!report.next_id;
  const readOnly = archived || owner && delegated;
  const dirty = comment.trim()!==report.comment;
  const canEdit = !finalized && !readOnly;
  useUnsavedChanges(canEdit && (dirty || busy));
  React.useLayoutEffect(()=>{
    beforeLeave.current = async () => {
      if (closeGuard.current) {
        if (!saving.current) closeGuard.current();
        return false;
      }
      if (saving.current) return await saving.current;
      if (!canEdit || !dirty) return true;
      return save(null,"pending",true);
    };
    return () => {beforeLeave.current=null;};
  });
  React.useEffect(()=>{
    if (!dirty || busy || error || dialog || !canEdit) return;
    const timer=setTimeout(()=>save(null,"pending",true),850);
    return ()=>clearTimeout(timer);
  },[comment,busy,error,dialog,canEdit,dirty,report.revision]);
  const refreshAssignment = React.useCallback(async ()=>{
    try {
      const current = await api("reports/"+id);
      if (current.revision<report.revision || saving.current || latestComment.current.trim()!==report.comment) return;
      setReport(previous=>previous?.id===id && previous.revision<=current.revision ? current : previous);
      if (current.revision===report.revision) return;
      setComment(current.comment);
      setError("");
    } catch (e) {
      if (e.status===404 && !owner) {
        setReport(previous=>previous?.id===id ? null : previous);
        if (location.hash==="#review/"+id || location.hash==="#review") location.hash="history";
      } else setError(e.message);
    }
  },[id,report.revision,owner,setReport]);
  React.useEffect(()=>{
    if (archived || dialog || busy || dirty) return;
    const refresh = ()=>{if (!document.hidden) refreshAssignment();};
    const timer=setInterval(refresh,20000);
    window.addEventListener("focus",refresh);
    return ()=>{clearInterval(timer);window.removeEventListener("focus",refresh);};
  },[archived,dialog,busy,dirty,refreshAssignment]);
  function applyAssignment(result) {
    setReport(result);
    setComment(result.comment);
    setChoice("");
    setError("");
    setDialog(null);
  }
  function openApproval(action,stageIndex) {
    setDialog({kind:"approval",action,stageIndex});
  }
  function filter(nextFilters) {
    setFilters(nextFilters);
    const first = findings.find(f=>matchesFinding(f,nextFilters));
    setSelected(first?.code);
    setSection("contract");setJump(n=>n+1);
  }
  function showEvidence(key) {
    setSection(key);
    setJump(n => n + 1);
  }
  function visitSource(key) {
    showEvidence(key);
    if (window.innerWidth<970) requestAnimationFrame(()=>{
      const doc = document.querySelector(".document");
      doc?.focus({preventScroll:true});
      doc?.scrollIntoView({behavior:scrollBehavior()});
    });
  }
  function scrollBehavior() {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth";
  }
  function pick(code) {
    if (!visible.some(f=>f.code===code)) setFilters(allFindings);
    setSelected(code);
    requestAnimationFrame(() => {
      const found = Array.from(reviewPanel.current?.querySelectorAll("[data-code]") || [])
        .find(node=>node.dataset.code===code);
      found?.querySelector(".issue-toggle")?.focus({preventScroll:true});
      found?.scrollIntoView({behavior:scrollBehavior(),block:"start"});
    });
  }
  function save(change, nextDecision = "pending", auto=false) {
    if (saving.current) return saving.current;
    saving.current=write(change,nextDecision,auto).finally(()=>{saving.current=null;});
    return saving.current;
  }
  async function write(change, nextDecision, auto) {
    setBusy(true);
    setError("");
    try {
      const rows = findings.map(item => {
        const {code,status,note,edited_suggestion,feedback} = item.code === change?.code ? change : item;
        return {code,status,note,edited_suggestion,...(status==="dismissed" && feedback ? {feedback} : {})};
      });
      const updated = await api("reports/" + id, "PATCH", {
        revision:report.revision, decision:nextDecision, comment:comment.trim(), findings:rows,
      });
      setReport(current=>current?.id===id ? updated : current);
      if (!auto) setDialog(null);
      if (!change && !auto) setChoice("");
      if (change && change.status !== "pending" && findings.find(f => f.code === change.code)?.status === "pending") {
        const next = rows.find(row => row.status === "pending" && visible.some(item=>item.code===row.code));
        setSelected(next?.code);
        if (next) showEvidence("contract");
      }
      return latestComment.current.trim()===comment.trim();
    } catch (e) {
      setError(e.message);
      return false;
    } finally {setBusy(false);}
  }
  return <>
    <div className="page-title">
      <div className="review-title">
        <h1>{report.title}</h1>
        <div className="review-meta flex wrap">
          <span>{formatDate(report.created_at)}</span>
          <span>Версия {report.version || 1}</span>
          <span>{report.automatic && "Автоматически · "}{methods[report.mode]}</span>
          {owner && report.parent_id && <button className="text-button" onClick={()=>setDialog({kind:"compare"})}><GitCompare size={16}/>Сравнить версии</button>}
        </div>
      </div>
      <div className="flex toolbar">
        <button className="btn" disabled={busy || dirty} onClick={() => setDialog({kind:"export"})}><Download/>Скачать отчёт</button>
        {owner && !archived && !delegated &&
          <button className="btn" onClick={()=>onNew(report.inputs,id)} disabled={busy || dirty}><Files/>Новая версия</button>}
        <button className="btn primary" onClick={() => onNew(null)}><Plus/>Новая проверка</button>
      </div>
    </div>
    {archived && <div className="panel assignment"><span>Вы открыли предыдущую версию. Решение и замечания сохранены.</span>
      <a className="text-button" href={"#review/" + report.next_id}>Открыть следующую версию<ArrowRight size={16}/></a>
    </div>}
    {report.warning && <p className="message" role="status">{report.warning}</p>}
    {report.automatic && <details className="auto-path panel">
      <summary>{report.automatic.message}</summary>
      {report.automatic.topics.map(topic=><p key={topic.code}><strong>{topic.title}</strong> · {topic.reason}</p>)}
      <p className="subtle">Правила · {Math.round(report.automatic.rules_ms)} мс
        {report.automatic.model_ms > 0 && <> · Модель · {(report.automatic.model_ms/1000).toLocaleString("ru-RU",{maximumFractionDigits:2})} с</>}
        {report.automatic.route === "local" && <> · Изменено замечаний по результатам проверки с ИИ — {report.automatic.changed.length}</>}
      </p>
    </details>}
    <ReportScope report={report}/>
    <KnowledgeSnapshot report={report}/>
    {delegated && !routed && <div className="panel assignment">
      <span>{owner ? <>Проверка передана сотруднику <b>{report.assignee_name}</b>. Доступен просмотр.</> :
        <>Вам на согласование от <b>{report.owner_name}</b>.</>}</span>
      {owner && <>
        <button className="text-button" onClick={refreshAssignment}><RefreshCw size={15}/>Обновить</button>
        <button className="text-button" onClick={()=>setDialog({kind:"assign"})}>Отозвать доступ</button>
      </>}
    </div>}
    {approval && <ApprovalPanel route={approval} owner={owner} activeReviewer={!owner && report.assignee_id===user.id}
      locked={busy || dirty} onAction={openApproval} onRefresh={refreshAssignment}/>}
    <Inspector report={report} original={original} selected={selected} visit={row=>{
      showEvidence("contract");pick(row.code);
    }}><Assistant report={report}/></Inspector>
    <div className="workspace">
      <Document report={report} section={section} selected={selected} jump={jump} pick={pick}
        navigate={key => {setJump(0);setSection(key);}} edit={owner && !archived && !delegated && !busy && !dirty ? () => onNew(report.inputs,id) : null}/>
      <section ref={reviewPanel} className="panel checks" aria-label="Результат проверки">
        <div className="checks-head flex between">
          <h2>Замечания <span className="count">{total}</span></h2>
          {total > 0 && <div className="tracker"><span role="status">{done} из {total} рассмотрено</span>
            <progress aria-label="Рассмотрено замечаний" max={total} value={done}/></div>}
        </div>
        {total>0 && <FindingFilters findings={findings} filters={filters} filter={filter} shown={visible.length}/>}
        <div className="issues">
          {total>0 && !visible.length && <div className="empty">
            <p>Нет замечаний по выбранным условиям.</p>
            <button className="text-button" onClick={()=>filter(allFindings)}>Сбросить фильтры</button>
          </div>}
          {visible.map(item => <Finding key={item.code} item={item} active={selected === item.code}
            expand={() => {
              if (item.code === selected) setSelected(null);
              else {setSelected(item.code);showEvidence("contract");}
            }}
            edit={kind => {setError(""); setDialog({item,kind});}} showEvidence={visitSource}
            change={item => save(item)} locked={finalized || readOnly} busy={busy}/>)}
          {!total && <div className="clean">
            <FileCheck2 size={32}/><h3>Отклонений не найдено</h3>
            <p>По выбранным условиям. Проверьте обязательства сторон и полноту материалов перед решением.</p>
          </div>}
        </div>
        {!!error && !dialog && <p role="alert" className="message error">{error}</p>}
        <div className="decision">
          <h3>Решение по договору</h3>
          {total>0 && done===total && <p className="decision-counts">
            <span>Принято <b>{accepted.length}</b></span>
            <span>Отклонено <b>{total-accepted.length}</b></span>
          </p>}
          {hiddenPending && <div className="hidden-findings" role="status">
            <p>Нерассмотренные замечания скрыты фильтрами.</p>
            <button type="button" className="text-button" onClick={()=>{showEvidence("contract");pick(pending.code);}}>
              Перейти к нерассмотренным<ArrowRight size={15}/>
            </button>
          </div>}
          {finalized ? <>
            <p className={"recorded "+decision} role="status">{decision==="return" ? <CornerUpLeft size={19}/> : <CircleCheck size={19}/>}{approval?.status==="approved" ? "Согласован" : "Решено " + decisions[decision].toLowerCase()}</p>
            {report.comment && <p className="note">{report.comment}</p>}
            {!delegated && !archived && !["approved","returned"].includes(approval?.status) &&
              <button className="text-button" disabled={busy} onClick={() => save(null)}><CornerUpLeft size={16}/>Вернуть на рассмотрение</button>}
          </> : routed ? <p className="subtle">{owner ? "Ожидается решение текущего согласующего." :
            "Рассмотрите замечания и примите решение в маршруте согласования."}</p> :
          readOnly ? <p className="subtle">{archived ? "Решение по этой версии не принято." : "Ожидается решение согласующего."}</p> : <>
            <select aria-label="Решение по договору" value={choice} onChange={event => setChoice(event.target.value)}>
              <option value="">Выберите решение</option>
              {["forward","return"].map(value => <option key={value} value={value}>{decisions[value]}</option>)}
            </select>
            {(choice || comment) && <textarea maxLength="4000" rows="2" placeholder="Комментарий к решению" aria-label="Комментарий к решению"
              value={comment} onChange={event => {setError("");setComment(event.target.value);}}/>}
            {comment && !error && <span className="subtle save-state" role="status">{busy || dirty ? "Сохраняем комментарий…" : "Комментарий сохранён"}</span>}
            {dirty && error && <div className="flex wrap">
              <button className="btn" disabled={busy} onClick={()=>save(null,"pending",true)}>Повторить сохранение</button>
              <button className="text-button" disabled={busy} onClick={()=>setDialog({kind:"discard"})}>Отменить ввод</button>
            </div>}
            {choice && done !== total && !hiddenPending && <p className="subtle">Сначала рассмотрите все замечания.</p>}
            {choice && done === total && <p role="status" className="subtle">
              {choice==="forward" && accepted.length>0 && <strong className="decision-caution">
                Принятие замечаний не меняет исходный договор. </strong>}
              Решение сохранится в отчёте. Договор никому не отправится.
            </p>}
            <button className="btn primary" disabled={!choice || done !== total || busy} onClick={() => save(null, choice)}>
              Применить решение
            </button>
          </>}
          {owner && !approval && !delegated && !finalized && !archived && <div className="approval-entry flex wrap">
            <button className="text-button" onClick={()=>setDialog({kind:"assign"})} disabled={busy || dirty}>
              <UserRoundCheck size={17}/>Передать сотруднику
            </button>
            <button className="text-button" onClick={()=>openApproval("start")} disabled={busy || dirty}>
              <GitPullRequest size={17}/>Настроить маршрут
            </button>
          </div>}
          <button className="method-link" onClick={detail}>Что проверено</button>
        </div>
      </section>
    </div>
    {dialog?.kind === "discard" ? <UnsavedChanges resume={()=>setDialog(null)} discard={()=>{
      setDialog(null);setComment(report.comment);setError("");setChoice("");
      requestAnimationFrame(refreshAssignment);
    }}/> :
    dialog?.kind === "reconsider" ? <Dialog title="Пересмотреть замечание?" busy={busy} onClose={()=>setDialog(null)}>
      <div className="modal-body">
        <p>Замечание снова потребует решения. Причина отклонения будет удалена из отчёта.</p>
        <p className="note">{dialog.item.note}</p>
        {error && <p className="message error" role="alert">{error}</p>}
      </div>
      <div className="dialog-foot flex end wrap">
        <button className="btn" disabled={busy} onClick={()=>setDialog(null)}>Отмена</button>
        <button className="btn primary" disabled={busy} onClick={()=>save({...dialog.item,status:"pending",note:""})}>Пересмотреть</button>
      </div>
    </Dialog> :
    dialog?.kind === "compare" ? <Comparison report={report} close={()=>setDialog(null)}/> :
    dialog?.kind === "assign" ? <AssignmentDialog report={report} close={()=>setDialog(null)}
      onSaved={applyAssignment}/> :
    dialog?.kind === "approval" ? <ApprovalDialog report={report} action={dialog.action} stageIndex={dialog.stageIndex}
      remaining={total-done} onClose={()=>setDialog(null)} onSaved={applyAssignment}
      onRevoked={()=>{setReport(null);location.hash="history";}}/> :
    dialog?.kind === "export" ? <ExportDialog report={report} close={() => setDialog(null)}/> : dialog &&
      <ChangeDialog {...dialog} closeGuard={closeGuard} busy={busy} error={error} close={() => {setError("");setDialog(null);}} save={save}/>}
  </>;
}


function ReportScope({report}) {
  const {options,policy,template,deal}=report.inputs;
  if (!options) return null;
  const labels={amount:"стоимость",payment_days:"срок оплаты",acceptance_days:"срок приёмки"};
  const docs=[template && "шаблон",policy && "регламент",...Object.keys(labels).filter(k=>deal[k]!=null).map(k=>labels[k])].filter(Boolean);
  const scope=docs.length===5?"Полный комплект":docs.length?"Договор и дополнительные условия":"Только договор";
  const checks=Object.entries({contradictions:"противоречия",completeness:"полнота условий",risks:"риски",legal:"правовые риски РФ"})
    .filter(([key])=>options[key]).map(([,label])=>label);
  const side={both:"обе стороны",customer:"заказчик",provider:"исполнитель"}[options.side];
  const skipped=[!template && "шаблон",!policy && "регламент",...Object.keys(labels).filter(k=>deal[k]==null).map(k=>labels[k])].filter(Boolean);
  return <details className="auto-path panel">
    <summary>{scope} · {side}{report.law?" · правовые риски РФ":""}</summary>
    <p>Проверка по тексту договора{checks.length?" · "+checks.join(", "):" · сравнение с источниками"}</p>
    {!!docs.length && <p>Сравнение с материалами · {docs.join(", ")}</p>}
    {!!skipped.length && <p>Не сравнивались · {skipped.join(", ")}</p>}
    {report.law && <p className="subtle">Подборка норм РФ от {report.law.edition.split("-").reverse().join(".")}. {report.law.services ?
      "Включены правила для возмездных услуг." : "Правила для возмездных услуг не применялись."} Проверяются отдельные признаки риска. Сверьте применимость и редакцию на дату сделки.</p>}
  </details>;
}
