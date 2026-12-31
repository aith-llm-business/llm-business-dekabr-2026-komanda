import React, {useEffect, useId, useState} from "react";
import {BookOpenCheck, ChevronDown, Plus, RefreshCw, Users} from "lucide-react";
import {api, Busy, Dialog, formatDate, UnsavedChanges, useUnsavedChanges} from "./common";
import {displayDay} from "./Policies";
import "./knowledge.css";

const states = {
  pending:"На рассмотрении", active:"Действует", planned:"Запланировано",
  rejected:"Отклонено", withdrawn:"Снято автором", revoked:"Отозвано", expired:"Срок истёк"
};
const actions = {
  approve:"Одобрить", reject:"Отклонить", revoke:"Отозвать", withdraw:"Снять с рассмотрения"
};
const tabs = {all:"Все записи", active:"Действующие", pending:"На рассмотрении", planned:"Запланированные", archive:"Архив"};
const group = row => ["active","pending","planned"].includes(row.state) ? row.state : "archive";

function CardText({item}) {
  return <div className="knowledge-text">
    <strong>{item.term}</strong>
    <p>{item.basis}</p>
    <p className="subtle">Источник · {item.source}</p>
    <p className="subtle">Период действия · {displayDay(item.valid_from)} — {displayDay(item.valid_until)}</p>
  </div>;
}

export function CounterpartyField({value, onChange}) {
  const [codes,setCodes] = useState([]);
  const [error,setError] = useState(false);
  const id = useId();
  useEffect(()=>{
    const controller = new AbortController();
    api("knowledge/codes","GET",undefined,controller.signal).then(result=>{
      if(!controller.signal.aborted) setCodes(result);
    }).catch(()=>{if(!controller.signal.aborted) setError(true);});
    return ()=>controller.abort();
  },[]);
  const code = value.trim().toUpperCase();
  return <div className="knowledge-key">
    <label className="label">Код контрагента
      <input type="text" list={id} autoComplete="off" maxLength={48} aria-describedby={id+"-hint"}
        placeholder="Необязательно" value={value} onChange={event=>onChange(event.target.value)}/>
    </label>
    <datalist id={id}>{codes.map(key=><option key={key} value={key}/>)}</datalist>
    <p id={id+"-hint"} className="subtle">Введите внутренний код из базы знаний. В черновике он не сохраняется.
      {code && <> Код и найденные условия увидят все согласующие этого договора.</>}</p>
    {error ? <p className="subtle">Список кодов недоступен. Код можно ввести вручную.</p> :
      code && <p className="subtle" role="status">{codes.includes(code) ?
        "Для этого кода есть согласованные условия." : "Доступных действующих записей с таким кодом пока нет."}</p>}
  </div>;
}

export function KnowledgeSnapshot({report}) {
  const snapshot = report.knowledge;
  const [status,setStatus] = useState(null);
  const [refresh,setRefresh] = useState(0);
  const count = snapshot?.entries.length || 0;
  useEffect(()=>{
    if(!count) return;
    const controller = new AbortController();
    const update = ()=>setRefresh(n=>n+1);
    window.addEventListener("focus",update);
    api("knowledge/reports/"+report.id+"/status","GET",undefined,controller.signal).then(value=>{
      if(!controller.signal.aborted) setStatus(value);
    }).catch(()=>{if(!controller.signal.aborted) setStatus({error:true});});
    return ()=>{controller.abort(); window.removeEventListener("focus",update);};
  },[report.id,count,refresh]);
  if(!snapshot) return null;
  if(!count) return <p className="panel knowledge-none">
    {snapshot.counterparty} · При проверке {displayDay(snapshot.as_of)} доступных действующих условий не найдено.
  </p>;
  const changed = status?.states && snapshot.entries.some(item=>status.states[item.id]!=="active");
  return <details className="panel knowledge-snapshot">
    <summary><BookOpenCheck size={19} aria-hidden="true"/>
      <span>База знаний · {snapshot.counterparty} · {count}
        {changed && <strong> Есть условия, которые больше не действуют</strong>}
        {status?.error && <strong> Не удалось подтвердить актуальность</strong>}
      </span>
      <ChevronDown size={17} aria-hidden="true"/>
    </summary>
    <div className="knowledge-content">
      <div className="flex between wrap">
        <p className="subtle">Снимок на {displayDay(snapshot.as_of)}. Сверьте применимость условий к сделке.
          Исключения не снимают замечаний автоматически.</p>
        <button className="text-button" type="button" onClick={()=>{setStatus(null);setRefresh(n=>n+1);}}>
          <RefreshCw size={15}/>Проверить актуальность
        </button>
      </div>
      {snapshot.entries.map(item=><div key={item.id} className="knowledge-link">
        <div className="flex wrap">
          <b>{item.topic_label} · {item.kind_label}</b>
          {item.related.length>0 && <span className="edition-state">Есть замечания по теме</span>}
          {status?.states && status.states[item.id]!=="active" &&
            <strong className="knowledge-alert">{states[status.states[item.id]] || "Актуальность не подтверждена"}</strong>}
        </div>
        <CardText item={item}/>
        <p className="subtle">Одобрено · {item.decided_by} · {formatDate(item.decided_at)}</p>
      </div>)}
      <p className="subtle" role="status">{!status ? "Сверяем актуальность…" :
        status.error ? "Перед решением проверьте актуальность в библиотеке." :
        "Статус записей проверен на "+displayDay(status.today)+". Новые записи учитываются при повторной проверке."}</p>
    </div>
  </details>;
}

function Proposal({catalog,initial,update,close}) {
  const [form,setForm] = useState(()=>({
    kind:initial?.kind || "exception", counterparty:initial?.counterparty || "",
    topic:initial?.topic || "payment", term:initial?.term || "", source:initial?.source || "",
    basis:initial?.basis || "", valid_from:catalog.today, valid_until:""
  }));
  const [busy,setBusy] = useState(false);
  const [dirty,setDirty] = useState(false);
  const [closing,setClosing] = useState(false);
  const [error,setError] = useState("");
  useUnsavedChanges(dirty);
  function field(key) {
    return {value:form[key],required:true,onChange:e=>{
      setForm({...form,[key]:e.target.value});
      setDirty(true);
      setError("");
    }};
  }
  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    try {update(await api("knowledge","POST",form),"Предложение отправлено на согласование.");}
    catch(e) {setError(e.message); setBusy(false);}
  }
  const cancel = ()=>dirty ? setClosing(true) : close();
  return <><Dialog wide title="Предложить запись" busy={busy} onClose={cancel}>
    <form onSubmit={submit}>
      <fieldset className="modal-body" disabled={busy}>
        <div className="knowledge-columns">
          <label className="label">Вид записи<select {...field("kind")}>
            {Object.entries(catalog.kinds).map(([key,title])=><option key={key} value={key}>{title}</option>)}
          </select></label>
          <label className="label">Тема<select {...field("topic")}>
            {Object.entries(catalog.topics).map(([key,title])=><option key={key} value={key}>{title}</option>)}
          </select></label>
        </div>
        <label className="label">Код контрагента<input maxLength={48} autoComplete="off" {...field("counterparty")}
          placeholder="Внутренний код без пробелов"/></label>
        <label className="label">Условие<textarea rows={3} maxLength={1200} {...field("term")}
          placeholder={form.kind==="exception" ? "Какое отступление допустимо и при каких условиях?" : "Как поступать в такой ситуации?"}/></label>
        <label className="label">Источник<input maxLength={240} {...field("source")} placeholder="Документ, номер, дата и пункт"/></label>
        <label className="label">Обоснование<textarea rows={2} maxLength={800} {...field("basis")}
          placeholder="Почему условие применимо к этому контрагенту?"/></label>
        <div className="knowledge-columns">
          <label className="label">Действует с<input type="date" min={catalog.today} {...field("valid_from")}/></label>
          <label className="label">Действует по<input type="date" min={form.valid_from || catalog.today} {...field("valid_until")}/></label>
        </div>
        <p className="subtle">Предложение увидят согласующие и администраторы. После независимого одобрения
          условие, источник и обоснование попадут в проверки по этому коду и будут доступны их согласующим.
          Не указывайте персональные данные.</p>
        {error && <p className="message error" role="alert">{error}</p>}
      </fieldset>
      <div className="dialog-foot flex end wrap">
        <button className="btn" type="button" disabled={busy} onClick={cancel}>Отмена</button>
        <button className="btn primary" disabled={busy}>{busy ? <Busy/> : "Отправить на согласование"}</button>
      </div>
    </form>
  </Dialog>
    {closing && <UnsavedChanges resume={()=>setClosing(false)} discard={close}/>}
  </>;
}

function Decision({entry,action,update,close}) {
  const [note,setNote] = useState("");
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  const [closing,setClosing] = useState(false);
  useUnsavedChanges(!!note);
  const cancel = ()=>note ? setClosing(true) : close();
  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    try {
      const result = await api("knowledge/"+entry.id+"/decision","POST",{action,note,revision:entry.revision});
      const messages = {approve:"Запись одобрена.", reject:"Предложение отклонено.",
        withdraw:"Предложение снято с рассмотрения.", revoke:"Запись отозвана."};
      update(result,messages[action]);
    } catch(e) {setError(e.message); setBusy(false);}
  }
  return <><Dialog title={actions[action]+" запись?"} busy={busy} onClose={cancel}>
    <form onSubmit={submit}>
      <fieldset className="modal-body" disabled={busy}>
        <h3>{entry.counterparty} · {entry.topic_label}</h3>
        <CardText item={entry}/>
        {action==="approve" && <p className="subtle">Сверьте источник и период действия. Запись станет доступна автору,
          согласующим, администраторам и сотрудникам с отдельным доступом. Её увидят все согласующие связанного договора.</p>}
        {action==="revoke" && <p className="subtle">Запись перестанет учитываться в новых проверках. В сохранённых отчётах останется снимок.</p>}
        <label className="label">Комментарий к решению<textarea maxLength={800} rows={3} required value={note}
          onChange={e=>setNote(e.target.value)} placeholder="Укажите причину решения"/></label>
        {error && <p className="message error" role="alert">{error}</p>}
      </fieldset>
      <div className="dialog-foot flex end wrap">
        <button className="btn" type="button" onClick={cancel} disabled={busy}>Отмена</button>
        <button className="btn primary" disabled={busy || !note.trim()}>{busy ? <Busy/> : actions[action]}</button>
      </div>
    </form>
  </Dialog>{closing && <UnsavedChanges resume={()=>setClosing(false)} discard={close}/>}</>;
}

function Readers({entry,update,close}) {
  const [people,setPeople] = useState(null);
  const [selected,setSelected] = useState(new Set(entry.readers));
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  useEffect(()=>{
    const controller = new AbortController();
    api("users","GET",undefined,controller.signal).then(users=>{
      if(!controller.signal.aborted) setPeople(users.filter(u=>u.role==="employee" && !u.suspended && u.id!==entry.author_id));
    }).catch(e=>{if(!controller.signal.aborted) setError(e.message);});
    return ()=>controller.abort();
  },[entry.author_id]);
  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    const readers = people.filter(u=>selected.has(u.id)).map(u=>u.id);
    try {
      update(await api("knowledge/"+entry.id+"/readers","PUT",{readers,revision:entry.revision}),"Права доступа обновлены.");
    } catch(e) {setError(e.message); setBusy(false);}
  }
  function toggle(id) {
    const next = new Set(selected);
    if(next.has(id)) next.delete(id);
    else next.add(id);
    setSelected(next);
  }
  return <Dialog title="Доступ к записи" busy={busy} onClose={close}>
    <form onSubmit={submit}>
      <fieldset className="modal-body" disabled={busy}>
        <h3>{entry.counterparty} · {entry.topic_label}</h3>
        <p className="subtle">Автор, согласующие и администраторы уже имеют доступ. Выбранные сотрудники увидят запись в период её действия.
          Удаление доступа не изменит прежние отчёты.</p>
        {!people && !error && <Busy>Загружаем сотрудников…</Busy>}
        {people?.length===0 && <p>Других сотрудников с активным доступом нет.</p>}
        {people?.map(user=><label key={user.id} className="flex knowledge-reader">
          <input type="checkbox" checked={selected.has(user.id)} onChange={()=>toggle(user.id)}/>
          <span>{user.name}<small>{user.email}</small></span>
        </label>)}
        {error && <p className="message error" role="alert">{error}</p>}
      </fieldset>
      <div className="dialog-foot flex end wrap">
        <button type="button" className="btn" onClick={close} disabled={busy}>Отмена</button>
        <button className="btn primary" disabled={busy || !people}>{busy ? <Busy/> : "Сохранить доступ"}</button>
      </div>
    </form>
  </Dialog>;
}

export default function Knowledge() {
  const [catalog,setCatalog] = useState(null);
  const [error,setError] = useState("");
  const [message,setMessage] = useState("");
  const [dialog,setDialog] = useState(null);
  const [query,setQuery] = useState("");
  const [filter,setFilter] = useState("all");
  const [refresh,setRefresh] = useState(0);
  const [loading,setLoading] = useState(true);
  useEffect(()=>{
    const controller = new AbortController();
    setLoading(true);
    setError("");
    api("knowledge","GET",undefined,controller.signal).then(result=>{
      if(!controller.signal.aborted) setCatalog(result);
    }).catch(e=>{if(!controller.signal.aborted) setError(e.message);})
      .finally(()=>{if(!controller.signal.aborted) setLoading(false);});
    return ()=>controller.abort();
  },[refresh]);
  function update(result,notice) {
    setCatalog(result);
    setMessage(notice);
    setError("");
    setDialog(null);
    setFilter("all");
    setQuery("");
  }
  const term = query.trim().toLowerCase();
  const shown = (catalog?.entries || []).filter(item=>
    (filter==="all" || group(item)===filter) &&
    [item.counterparty,item.topic_label,item.term,item.source,item.kind_label,item.basis]
      .some(value=>value.toLowerCase().includes(term)));
  const props = {update, close:()=>setDialog(null)};
  return <section className="knowledge-page" aria-label="База знаний">
    <div className="panel knowledge-intro">
      <div className="flex wrap between">
        <div className="flex">
          <span className="policy-symbol"><BookOpenCheck size={24} aria-hidden="true"/></span>
          <h2>Условия по контрагентам</h2>
        </div>
        <div className="flex wrap">
          <button className="icon-btn" aria-label="Обновить базу знаний" title="Обновить" disabled={loading}
            onClick={()=>{setMessage(""); setRefresh(n=>n+1);}}><RefreshCw size={17}/></button>
          <button className="btn primary" disabled={!catalog || loading} onClick={()=>setDialog({add:true})}><Plus/>Предложить запись</button>
        </div>
      </div>
      <p className="subtle">Согласуйте исключение или рекомендацию. Чтобы найти действующие условия при проверке,
        введите код контрагента на вкладке «Сделка».</p>
    </div>
    {loading && <Busy>Загружаем записи…</Busy>}
    {error && <p role="alert" className="message error">{error}</p>}
    {message && <p role="status" className="subtle">{message}</p>}
    {catalog && !catalog.entries.length && <div className="panel library-empty">
      <h3>Доступных записей пока нет</h3>
      <p>Первую запись должен одобрить другой сотрудник с правами согласующего или администратора.</p>
    </div>}
    {!!catalog?.entries.length && <>
      <div className="knowledge-filters">
        <input type="search" aria-label="Поиск по базе знаний" placeholder="Код, тема или условие"
          value={query} onChange={e=>setQuery(e.target.value)}/>
        <select aria-label="Статус записи" value={filter} onChange={e=>setFilter(e.target.value)}>
          {Object.entries(tabs).map(([key,title])=><option key={key} value={key}>{title}</option>)}
        </select>
      </div>
      {!shown.length && <div className="panel library-empty">
        <h3>Записей не найдено</h3>
        <button className="text-button" onClick={()=>{setQuery(""); setFilter("all");}}>Сбросить фильтры</button>
      </div>}
      {shown.map(item=><article key={item.id} className="panel knowledge-entry">
        <div className="flex between wrap">
          <h3>{item.counterparty} · {item.topic_label}</h3>
          <div className="flex wrap">
            <span className="subtle">{item.kind_label}</span>
            <span className={"edition-state "+(group(item)==="archive" ? "archived" : group(item))}>{states[item.state]}</span>
          </div>
        </div>
        <CardText item={item}/>
        <details>
          <summary>Сведения о записи № {item.id.slice(0,8).toUpperCase()}</summary>
          {item.author && <p>Предложено · {item.author} · {formatDate(item.created_at)}</p>}
          {item.decided_at && <p>{["rejected","withdrawn"].includes(item.state) ? states[item.state] : "Одобрено"} · {item.decided_by} · {formatDate(item.decided_at)}</p>}
          {item.note && <p>{item.note}</p>}
          {item.revoked_by && <p>Отозвано · {item.revoked_by} · {formatDate(item.revoked_at)}</p>}
          {item.revocation && <p>{item.revocation}</p>}
        </details>
        <div className="flex wrap">
          {item.actions.map(action=><button key={action} disabled={loading}
            className={action==="approve" ? "btn small primary" : "btn small"}
            onClick={()=>setDialog({entry:item,action})}>{actions[action]}</button>)}
          {item.readers && <button className="btn small" disabled={loading} onClick={()=>setDialog({entry:item,share:true})}>
            <Users/>Доступ к записи</button>}
          {group(item)==="archive" && <button className="text-button" disabled={loading}
            onClick={()=>setDialog({add:true,entry:item})}>Создать на основе записи</button>}
        </div>
      </article>)}
    </>}
    {dialog?.add ? <Proposal {...props} catalog={catalog} initial={dialog.entry}/> :
      dialog?.share ? <Readers {...props} entry={dialog.entry}/> :
      dialog && <Decision {...props} entry={dialog.entry} action={dialog.action}/>}
  </section>;
}
