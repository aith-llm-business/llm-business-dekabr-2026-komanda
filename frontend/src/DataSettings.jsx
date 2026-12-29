import React, {useEffect, useState} from "react";
import {DatabaseBackup, RefreshCw, Trash2} from "lucide-react";
import {api, Busy, Dialog} from "./common";
import "./privacy.css";

const emptySelection = {reports: [], drafts: []};
const localDate = new Intl.DateTimeFormat("ru-RU", {dateStyle:"medium", timeStyle:"short"});
const date = value=>value ? localDate.format(new Date(value)) : "—";

function StorageList({title, rows, selected, toggle, locked, blocked}) {
  if (!rows.length) return null;
  return <section className="storage-group" aria-label={title}>
    <h3>{title}</h3>
    <ul className="storage-list">
      {rows.map(item=><li key={item.id}>
        <label>
          <input type="checkbox" checked={selected.includes(item.id)} disabled={locked || !!item.blocked}
            onChange={()=>toggle(item.id)}/>
          <span>
            <strong>{item.title || "Без названия"}</strong>
            <small>{date(item.updated_at)}
              {item.versions && <> · Версий — {item.versions}</>}
            </small>
            {item.due_at && <small className={item.due ? "storage-due" : undefined}>
              {item.due ? "Срок истёк" : "Срок до " + date(item.due_at)}</small>}
            {(item.blocked || blocked(item)) && <small>{item.blocked || blocked(item)}</small>}
          </span>
        </label>
      </li>)}
    </ul>
  </section>;
}

function RetentionSettings({busy,setBusy,onRecordsDeleted}) {
  const [data,setData] = useState(null);
  const [form,setForm] = useState({report_days:"",draft_days:""});
  const [selected,setSelected] = useState(emptySelection);
  const [preview,setPreview] = useState(null);
  const [reload,setReload] = useState(0);
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  useEffect(()=>{
    const controller = new AbortController();
    api("retention","GET",undefined,controller.signal).then(result=>{
      if (controller.signal.aborted) return;
      setData(result);
      setForm({report_days: result.report_days ?? "", draft_days: result.draft_days ?? ""});
    }).catch(e=>{if (!controller.signal.aborted) setError(e.message);});
    return ()=>controller.abort();
  },[reload]);

  function refresh() {
    setData(null);
    setError("");
    setSelected(emptySelection);
    setReload(n=>n+1);
  }
  async function save(event) {
    event.preventDefault();
    if (busy) return;
    setBusy("retention");
    setError("");
    setNotice("");
    try {
      await api("retention","PUT",{
        revision:data.revision,
        report_days:form.report_days === "" ? null : Number(form.report_days),
        draft_days:form.draft_days === "" ? null : Number(form.draft_days)
      });
      setNotice("Сроки хранения сохранены.");
      refresh();
    } catch (e) {setError(e.message);}
    finally {setBusy("");}
  }
  async function prepare() {
    if (busy) return;
    setError("");
    setNotice("");
    setBusy("retention-preview");
    try {setPreview(await api("retention/preview","POST",selected));}
    catch (e) {setError(e.message);}
    finally {setBusy("");}
  }
  async function remove() {
    if (busy) return;
    setError("");
    setBusy("retention-delete");
    try {
      const result = await api("retention/delete","POST",{token:preview.token});
      onRecordsDeleted();
      setNotice("Удалено договоров — " + result.report_count + ", черновиков — " + result.draft_count + ".");
      refresh();
    } catch (e) {setError(e.message);}
    finally {setPreview(null);setBusy("");}
  }
  function toggle(group,id) {
    setSelected(previous=>({
      ...previous,[group]: previous[group].includes(id)
        ? previous[group].filter(value=>value!==id) : [...previous[group],id]
    }));
  }
  const count = selected.reports.length + selected.drafts.length;
  const missingLinked = item=>item.linked_drafts?.some(id=>!selected.drafts.includes(id));
  const allowDelete = data && count > 0 && count <= data.limits.selection &&
    !data.reports.some(item=>selected.reports.includes(item.id) && missingLinked(item));

  return <section className="storage-section">
    <div className="flex between wrap">
      <h2>Сроки хранения</h2>
      <button type="button" className="text-button" onClick={refresh} disabled={!!busy}>
        <RefreshCw size={16}/>Обновить список
      </button>
    </div>
    {notice && <p className="recorded" role="status">{notice}</p>}
    {error && <p className="message error" role="alert">{error}</p>}
    {!data ? !error && <Busy>Загружаем настройки…</Busy> : <>
      <p className="subtle">Срок отмечает записи для просмотра. Удаление выполняется после вашего подтверждения.</p>
      <form className="storage-form" onSubmit={save}>
        <label className="label">Завершённые договоры, дней
          <input type="number" step={1} placeholder="Без срока" disabled={!!busy} min={data.limits.min} max={data.limits.max}
            value={form.report_days} onChange={event=>setForm({...form,report_days:event.target.value})}/>
        </label>
        <label className="label">Черновики, дней
          <input type="number" step={1} placeholder="Без срока" disabled={!!busy} min={data.limits.min} max={data.limits.max}
            value={form.draft_days} onChange={event=>setForm({...form,draft_days:event.target.value})}/>
        </label>
        <button type="submit" className="btn" disabled={!!busy}>Сохранить сроки</button>
      </form>
      {data.reports.length || data.drafts.length ? <>
        <StorageList title="Мои договоры" rows={data.reports} selected={selected.reports} locked={!!busy}
          blocked={item=>missingLinked(item) ? "Для удаления отметьте также связанные черновики." : ""}
          toggle={id=>toggle("reports",id)}/>
        <StorageList title="Мои черновики" rows={data.drafts} selected={selected.drafts} locked={!!busy}
          blocked={()=>""} toggle={id=>toggle("drafts",id)}/>
        <div className="flex end wrap">
          <span className="subtle">{count > data.limits.selection ? "За раз можно выбрать до "+data.limits.selection+" записей." :
            count ? "Выбрано — "+count : ""}</span>
          <button type="button" className="btn" disabled={!!busy || !allowDelete} onClick={prepare}>
            <Trash2 size={17}/>Удалить выбранное
          </button>
        </div>
      </> : <p className="subtle">У вас пока нет сохранённых договоров и черновиков.</p>}
    </>}
    {preview && <Dialog title="Удалить выбранные записи?" busy={!!busy} onClose={()=>setPreview(null)}>
      <div className="modal-body">
        <p>Выбранные договоры, их редакции, маршруты, обсуждения и связанные записи журнала будут удалены. Выбранные черновики также удалятся.</p>
        <dl className="storage-summary">
          <dt>Договоры</dt><dd>{preview.report_count}</dd>
          <dt>Редакции договоров</dt><dd>{preview.version_count}</dd>
          <dt>Черновики</dt><dd>{preview.draft_count}</dd>
          <dt>Записи журнала</dt><dd>{preview.event_count}</dd>
        </dl>
        <p className="subtle">Ранее скачанные файлы и резервные копии сохранятся. Подтверждение действует пять минут.</p>
      </div>
      <div className="dialog-foot flex end wrap">
        <button type="button" className="btn" disabled={!!busy} onClick={()=>setPreview(null)}>Отмена</button>
        <button type="button" className="btn storage-remove" disabled={!!busy} onClick={remove}>
          {busy ? <Busy>Удаляем…</Busy> : "Удалить записи"}
        </button>
      </div>
    </Dialog>}
  </section>;
}

function Backups({busy,setBusy}) {
  const [data,setData] = useState(null);
  const [error,setError] = useState("");
  const [submitError,setSubmitError] = useState("");
  const [confirm,setConfirm] = useState(null);
  const [reload,setReload] = useState(0);
  useEffect(()=>{
    const controller = new AbortController();
    const update = ()=>api("admin/automatic-backups","GET",undefined,controller.signal)
      .then(result=>{if (!controller.signal.aborted) {setData(result);setError("");}})
      .catch(e=>{if (!controller.signal.aborted) setError(e.message);});
    update();
    const timer = setInterval(update,5000);
    return ()=>{controller.abort();clearInterval(timer);};
  },[reload]);

  const enabled = !!data?.enabled;
  const state = {disabled:"Выключено",pending:"Ожидает первой копии",ready:"Копирование включено",failed:"Не удалось выполнить копирование"};
  function close() {setSubmitError("");setConfirm(null);}
  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const current_password = new FormData(form).get("current_password");
    form.reset();
    setBusy("backup");
    setSubmitError("");
    try {
      setData(await api("admin/automatic-backups","POST",{enabled:confirm,current_password}));
      close();
      setReload(n=>n+1);
    } catch (e) {setSubmitError(e.message);}
    finally {setBusy("");}
  }

  return <section className="storage-section">
    <h2><DatabaseBackup size={20} aria-hidden="true"/>Автоматические резервные копии</h2>
    <p className="subtle">Копия создаётся раз в сутки, пока «Сверка» запущена. Для восстановления нужны тот же профиль пользователя и доступ к системному хранилищу ключей.</p>
    {!data && !error ? <Busy>Проверяем состояние…</Busy> : data && <>
      <dl className="storage-summary">
        <dt>Состояние</dt><dd>{state[data.state]}</dd>
        <dt>Последняя копия</dt><dd>{date(data.last_success)}</dd>
        <dt>Доступно копий</dt><dd>{data.copies}</dd>
      </dl>
      <div className="flex wrap">
        <button type="button" className="btn" aria-haspopup="dialog" disabled={!!busy}
          onClick={()=>setConfirm(!enabled)}>{enabled ? "Отключить копирование" : "Включить копирование"}</button>
      </div>
    </>}
    {confirm === null && error && <p className="message error" role="alert">{error}</p>}
    {confirm !== null && <Dialog title={confirm ? "Включить копирование?" : "Отключить копирование?"}
      busy={!!busy} onClose={close}>
      <form onSubmit={submit}>
        <fieldset className="modal-body" disabled={!!busy}>
          <p>{confirm ? "Копия включает сохранённые документы и учётные записи. Хранятся до семи последних копий возрастом до семи дней." :
            "Ранее сделанные копии сохранятся до истечения срока хранения."}</p>
          <label className="label">Подтвердите пароль
            <input name="current_password" type="password" autoComplete="current-password" autoFocus maxLength={128} required/>
          </label>
          {submitError && <p className="message error" role="alert">{submitError}</p>}
        </fieldset>
        <div className="dialog-foot flex end wrap">
          <button type="button" className="btn" disabled={!!busy}
            onClick={close}>Отмена</button>
          <button type="submit" className="btn primary" disabled={!!busy}>{busy ? <Busy>Сохраняем…</Busy> :
            confirm ? "Включить" : "Отключить"}</button>
        </div>
      </form>
    </Dialog>}
  </section>;
}

export default function DataSettings({user,busy,setBusy,onRecordsDeleted}) {
  return <div className="storage-settings">
    <RetentionSettings busy={busy} setBusy={setBusy} onRecordsDeleted={onRecordsDeleted}/>
    {user.role==="admin" && <Backups busy={busy} setBusy={setBusy}/>}
  </div>;
}
