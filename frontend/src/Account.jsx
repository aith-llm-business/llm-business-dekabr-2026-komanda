import React, {useEffect, useState} from "react";
import {Check, KeyRound, LogOut, MonitorSmartphone, RefreshCw, UserRound} from "lucide-react";
import {api, Busy, Dialog} from "./common";
import {useArtwork} from "./useArtwork";
import {MfaSettings, SessionList} from "./MfaSettings";
import DataSettings from "./DataSettings";
import "./account.css";

const roles = {employee:"Сотрудник", approver:"Согласующий", admin:"Администратор"};
const dateFormat = new Intl.DateTimeFormat("ru-RU", {day:"numeric", month:"short", year:"numeric"});
const timeFormat = new Intl.DateTimeFormat("ru-RU", {hour:"2-digit", minute:"2-digit", second:"2-digit"});

function Feedback({error, saved}) {
  if (error) return <p className="message error" role="alert">{error}</p>;
  if (saved) return <p className="recorded" role="status"><Check size={17} aria-hidden="true"/>{saved}</p>;
  return null;
}

function SeasonSettings({user, onChange, busy, setBusy}) {
  const [error,setError] = useState("");
  const sample = useArtwork();
  async function save(enabled) {
    if (busy) return;
    setError("");
    setBusy("season");
    try {
      const result = await api("account/season","PATCH",{enabled});
      onChange(result.user);
    } catch (e) {setError(e.message);}
    finally {setBusy("");}
  }
  return <div className="account-season">
    <label htmlFor="season-enabled">Праздничное оформление
      <small id="season-details" aria-live="polite">{busy==="season" ? "Сохраняем…" :
        user.season_enabled ? "Иллюстрации меняются по календарю." : "Украшения отключены для вашего аккаунта."}</small>
    </label>
    <div ref={sample} className="season-sample" aria-hidden="true"/>
    <input id="season-enabled" type="checkbox" aria-label="Праздничное оформление"
      aria-describedby="season-details" checked={user.season_enabled} disabled={!!busy}
      onChange={event => save(event.target.checked)}/>
    <Feedback error={error}/>
  </div>;
}

function SessionSettings({user, onChange, busy, setBusy}) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);

  async function revoke(event) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const current_password = new FormData(form).get("current_password");
    form.reset();
    setBusy("sessions");
    setError("");
    try {
      const result = await api("auth/logout-others", "POST", {current_password});
      onChange(result.user);
      setOpen(false);
      setDone(true);
    } catch (e) {
      setError(e.message);
    } finally {setBusy("");}
  }

  return <div className="account-sessions">
    <div>
      <strong>Сеансы</strong>
      {done ? <Feedback saved="Другие сеансы завершены. Вы остались в системе."/> :
        <p>Если вы забыли выйти в другом браузере, завершите сеанс здесь.</p>}
    </div>
    <div className="security-actions">
      <SessionList user={user} busy={busy} setBusy={setBusy}/>
      <button className="btn" disabled={!!busy} aria-haspopup="dialog"
        onClick={() => {setDone(false); setError(""); setOpen(true);}}>
        <MonitorSmartphone aria-hidden="true"/>Завершить другие сеансы
      </button>
    </div>
    {open && <Dialog title="Завершить другие сеансы?" onClose={() => setOpen(false)} busy={!!busy}>
      <form onSubmit={revoke}>
        <div className="modal-body">
          <p>Вы останетесь в этом профиле браузера. В остальных потребуется войти заново. Несохранённые изменения могут быть потеряны.</p>
          <input type="hidden" name="username" autoComplete="username" value={user.email}/>
          <label className="label">Подтвердите пароль
            <input type="password" required maxLength={128} autoComplete="current-password"
              name="current_password" disabled={!!busy} onInput={() => setError("")}/>
          </label>
          <Feedback error={error}/>
        </div>
        <div className="dialog-foot flex end wrap">
          <button type="button" className="btn" disabled={!!busy} onClick={() => setOpen(false)}>Отмена</button>
          <button type="submit" className="btn primary" disabled={!!busy}>
            {busy === "sessions" ? <Busy>Завершаем…</Busy> : "Завершить сеансы"}
          </button>
        </div>
      </form>
    </Dialog>}
  </div>;
}

function Profile({user, onChange, busy, setBusy}) {
  const [name, setName] = useState(user.name);
  const [profile, setProfile] = useState({});
  const [password, setPassword] = useState({});

  async function saveName(event) {
    event.preventDefault();
    if (busy || name.trim() === user.name) return;
    if (name.trim().length < 2) return setProfile({error:"Укажите имя длиной от 2 до 80 символов."});
    setBusy("name");
    setProfile({});
    try {
      const result = await api("auth/profile", "PATCH", {name:name.trim()});
      onChange(result.user);
      setName(result.user.name);
      setProfile({saved:"Имя сохранено"});
    } catch (error) {
      setProfile({error:error.message});
    } finally {setBusy("");}
  }

  async function savePassword(event) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    if (fields.get("password") !== fields.get("repeat")) {
      setPassword({error:"Пароли не совпадают. Повторите новый пароль."});
      form.elements.repeat.focus();
      return;
    }
    setBusy("password");
    setPassword({});
    try {
      const result = await api("auth/password", "POST", {
        current_password:fields.get("current_password"), password:fields.get("password")
      });
      form.reset();
      onChange(result.user);
      setPassword({saved:"Пароль изменён"});
    } catch (error) {
      setPassword({error:error.message});
    } finally {setBusy("");}
  }

  return <div className="account-profile">
    <form onSubmit={saveName}>
      <h2><UserRound size={21} aria-hidden="true"/>Личные данные</h2>
      <dl>
        <div><dt>Электронная почта</dt><dd>{user.email}</dd></div>
        <div><dt>Номер профиля</dt><dd>{user.id.slice(0,8).toUpperCase()}</dd></div>
        <div><dt>Роль</dt><dd>{roles[user.role]}</dd></div>
      </dl>
      <label className="label">Имя
        <input required minLength={2} maxLength={80} autoComplete="name" name="name"
          value={name} disabled={!!busy} onChange={event => {setName(event.target.value); setProfile({});}}/>
      </label>
      <div className="account-actions">
        <button className="btn primary" disabled={!!busy || name.trim() === user.name}>
          {busy === "name" ? <Busy>Сохраняем…</Busy> : "Сохранить имя"}
        </button>
        <Feedback {...profile}/>
      </div>
    </form>
    <form onSubmit={savePassword} onInput={() => setPassword({})}>
      <h2><KeyRound size={21} aria-hidden="true"/>Смена пароля</h2>
      <input type="hidden" name="username" autoComplete="username" value={user.email}/>
      <label className="label">Текущий пароль
        <input type="password" required maxLength={128} autoComplete="current-password"
          name="current_password" disabled={!!busy}/>
      </label>
      <label className="label">Новый пароль
        <input type="password" required minLength={8} maxLength={128} autoComplete="new-password"
          name="password" placeholder="От 8 до 128 символов" disabled={!!busy}/>
      </label>
      <label className="label">Повторите новый пароль
        <input type="password" required minLength={8} maxLength={128} autoComplete="new-password"
          name="repeat" disabled={!!busy}/>
      </label>
      <div className="account-actions">
        <button className="btn" disabled={!!busy}>
          {busy === "password" ? <Busy>Сохраняем…</Busy> : "Изменить пароль"}
        </button>
        <Feedback {...password}/>
      </div>
    </form>
    <MfaSettings user={user} busy={busy} setBusy={setBusy} onChange={onChange}/>
    <SessionSettings user={user} busy={busy} setBusy={setBusy} onChange={onChange}/>
    <SeasonSettings user={user} busy={busy} setBusy={setBusy} onChange={onChange}/>
  </div>;
}

function UserRow({item, self, onSaved, busy, setBusy, adminEmail}) {
  const [dialog,showDialog] = useState(false);
  const [error,setError] = useState("");
  const accessLabel = item.suspended ? "Восстановить доступ" : "Закрыть доступ";
  async function changeAccess(event) {
    event.preventDefault();
    if (busy || self) return;
    const form = event.currentTarget;
    const password = new FormData(form).get("current_password");
    form.reset();
    setBusy("access");
    setError("");
    try {
      const result = await api("users/" + encodeURIComponent(item.id) + "/access", "PATCH", {
        current_password:password, suspended:!item.suspended
      });
      setRole(result.user.role);
      onSaved(result.user);
      setFeedback({saved:result.user.suspended ? "Доступ закрыт" : "Доступ восстановлен"});
      showDialog(false);
    } catch (e) {setError(e.message);}
    finally {setBusy("");}
  }
  const [role, setRole] = useState(item.role);
  const [feedback, setFeedback] = useState({});
  const action = "role-" + item.id;
  async function save() {
    if (busy || self || role === item.role) return;
    setBusy(action);
    setFeedback({});
    try {
      const result = await api("users/" + encodeURIComponent(item.id), "PATCH", {role});
      onSaved({...item,...result.user});
      setRole(result.user.role);
      setFeedback({saved:"Роль изменена"});
    } catch (error) {
      setRole(item.role);
      setFeedback({error:error.message});
    } finally {setBusy("");}
  }
  return <li className="account-user">
    <div><strong>{item.name}{self && " (вы)"}</strong><p className="subtle">{item.email}</p></div>
    {self ? <span className="status">{roles[item.role]}</span> :
      <div className="account-role">
        {item.suspended ? <span className="subtle">Доступ закрыт</span> : <>
        <select aria-label={"Роль для " + item.email} value={role} disabled={!!busy}
          onChange={event => {setRole(event.target.value); setFeedback({});}}>
          {Object.entries(roles).map(([id, title]) => <option value={id} key={id}>{title}</option>)}
        </select>
        <button className="btn" aria-label={"Сохранить роль для " + item.email}
          disabled={!!busy || item.role === role} onClick={save}>
          {busy === action ? <Busy>Сохраняем…</Busy> : "Сохранить"}
        </button></>}
        <button className="text-button" disabled={!!busy} aria-haspopup="dialog"
          aria-label={accessLabel+" для "+item.email}
          onClick={()=>{setError("");setFeedback({});showDialog(true);}}>{accessLabel}</button>
      </div>}
    {dialog && <Dialog title={accessLabel+"?"} onClose={()=>showDialog(false)} busy={!!busy}>
      <form onSubmit={changeAccess}>
        <div className="modal-body">
          <strong>{item.name} · {item.email}</strong>
          <p>{item.suspended ? "Сотрудник сможет снова войти. Роль и прежние назначения сохранятся." :
            "Все сеансы сотрудника завершатся. Договоры и назначения сохранятся. Несохранённые изменения могут быть потеряны."}</p>
          <input type="hidden" name="username" autoComplete="username" value={adminEmail}/>
          <label className="label">Пароль администратора
            <input type="password" autoComplete="current-password" name="current_password"
              required maxLength={128} disabled={!!busy} onInput={()=>setError("")}/>
          </label>
          <Feedback error={error}/>
        </div>
        <div className="dialog-foot flex end wrap">
          <button type="button" className="btn" disabled={!!busy} onClick={()=>showDialog(false)}>Отмена</button>
          <button type="submit" className="btn primary" disabled={!!busy}>{accessLabel}</button>
        </div>
      </form>
    </Dialog>}
    <Feedback {...feedback}/>
  </li>;
}

function EventRow({item}) {
  const date = new Date(item.at);
  return <li className="account-event">
    <time dateTime={item.at}>{dateFormat.format(date)} <span>{timeFormat.format(date)}</span></time>
    <strong>{item.actor}</strong>
    <div>{item.action}
      {item.title && <p><a className="text-button" href={"#review/" + item.report_id}>{item.title}</a></p>}
    </div>
  </li>;
}

function AccountList({section, user, busy, setBusy}) {
  const [items, setItems] = useState(null);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  const users = section === "users";
  useEffect(() => {
    const controller = new AbortController();
    const {signal} = controller;
    setError("");
    setItems(null);
    async function load() {
      const rows = await api(section, "GET", null, signal);
      if (users || !rows.some(row => row.report_id)) return rows;
      // Названия видны только для доступных пользователю проверок.
      const reports = await api("reports", "GET", null, signal);
      const titles = new Map(reports.map(report => [report.id, report.title]));
      return rows.map(row => ({...row, title:titles.get(row.report_id)}));
    }
    load().then(rows => {
      if (!signal.aborted) setItems(rows);
    }).catch(err => {if (!signal.aborted) setError(err.message);});
    return () => controller.abort();
  }, [section, users, version]);
  function updateUser(updated) {
    setItems(rows => rows.map(item => item.id === updated.id ? updated : item));
  }
  return <>
    <div className={"account-list-head flex wrap " + (users ? "end" : "between")}>
      {!users && <p className="subtle">{user.role === "admin" ? "Действия всех пользователей" : "Ваши действия"}</p>}
      <button className="text-button" disabled={!!busy || (!items && !error)}
        onClick={() => setVersion(n => n + 1)}><RefreshCw size={16}/>Обновить</button>
    </div>
    {error ? <Feedback error={error}/> : !items ? <div className="empty"><Busy>Загружаем…</Busy></div> :
      !items.length ? <p className="empty">{users ? "Пользователей пока нет." : "В журнале пока нет записей."}</p> :
      <ul className="account-list">
        {users ? items.map(item => <UserRow key={item.id} item={item} self={item.id === user.id} adminEmail={user.email}
          onSaved={updateUser} busy={busy} setBusy={setBusy}/>) :
          items.map((item, index) => <EventRow key={item.at + "-" + index} item={item}/>)}
      </ul>}
  </>;
}

import Updates from "./Updates";

export default function Account({user, onChange, onLogout, onRecordsDeleted}) {
  const [tab, setTab] = useState("profile");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const sections = {profile:"Профиль", data:"Хранение данных", events:"Журнал действий"};
  if (user.role === "admin") sections.users = "Пользователи";
  sections.updates = "Обновления";
  const section = sections[tab] ? tab : "profile";
  async function logout() {
    if (busy) return;
    setBusy("logout");
    setError("");
    try {await onLogout();}
    catch (err) {setError(err.message);}
    finally {setBusy("");}
  }
  return <div className="account-page">
    <div className="page-title">
      <h1>Личный кабинет</h1>
      <button className="btn" disabled={!!busy} onClick={logout}>
        {busy === "logout" ? <Busy>Выходим…</Busy> : <><LogOut aria-hidden="true"/>Выйти</>}
      </button>
    </div>
    <Feedback error={error}/>
    <section className="panel" aria-label={sections[section]}>
      <div className="tabs account-tabs" role="group" aria-label="Разделы личного кабинета">
        {Object.entries(sections).map(([id, title]) =>
          <button key={id} aria-pressed={section === id} disabled={!!busy}
            onClick={() => setTab(id)}>{title}</button>)}
      </div>
      {section === "updates" ? <Updates/> : section === "profile" ?
        <Profile user={user} onChange={onChange} busy={busy} setBusy={setBusy}/> :
        section === "data" ? <DataSettings user={user} busy={busy} setBusy={setBusy} onRecordsDeleted={onRecordsDeleted}/> :
        <AccountList key={section} section={section} user={user} busy={busy} setBusy={setBusy}/>}
    </section>
  </div>;
}
