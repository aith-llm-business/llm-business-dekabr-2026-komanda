import React, {useEffect, useRef, useState} from "react";
import {Monitor, Smartphone, ShieldCheck, RefreshCw, KeyRound, Check} from "lucide-react";
import {api, Busy, Dialog} from "./common";
import "./mfa.css";

const date = new Intl.DateTimeFormat("ru-RU", {
  day:"numeric", month:"short", hour:"2-digit", minute:"2-digit", second:"2-digit"
});

function Password({email}) {
  return <>
    <input type="hidden" name="username" autoComplete="username" value={email}/>
    <label className="label">Подтвердите пароль
      <input type="password" autoComplete="current-password" name="current_password"
        autoFocus required maxLength={128}/>
    </label>
  </>;
}

function Code({setup}) {
  return <label className="label">
    {setup ? "Шестизначный код из приложения" : "Код из приложения или резервный код"}
    <input name="code" type="text" autoComplete="one-time-code" autoCorrect="off"
      spellCheck={false} required inputMode={setup ? "numeric" : "text"}
      maxLength={setup ? 6 : 40} pattern={setup ? "[0-9]{6}" : undefined}/>
  </label>;
}

const titles = {
  start:"Двухфакторный вход", enable:"Подключите приложение",
  disable:"Отключить двухфакторный вход?", reissue:"Заменить резервные коды?",
  codes:"Сохраните резервные коды", expired:"Время настройки истекло"
};

function RecoveryCodes({codes, close}) {
  const box = useRef(null);
  const [saved, setSaved] = useState(false);
  const [notice, setNotice] = useState(false);
  function finish() {
    if (saved) close();
    else setNotice(true);
  }
  function select() {
    const range = document.createRange();
    range.selectNodeContents(box.current);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
  }
  return <Dialog title={titles.codes} onClose={finish}>
    <div className="modal-body">
      <p>Если телефон недоступен, после пароля введите один из этих кодов. Каждый действует один раз.</p>
      <p>Сохраните их отдельно от пароля. После закрытия окна увидеть эти коды снова нельзя.</p>
      <pre className="mfa-codes" ref={box}>{codes.join("\n")}</pre>
      <button className="text-button mfa-select" onClick={select}>Выделить все коды</button>
      <label className="mfa-confirm">
        <input type="checkbox" checked={saved} onChange={event=>setSaved(event.target.checked)}/>
        Я сохранил резервные коды
      </label>
      {notice && !saved && <p role="alert" className="message">Сначала сохраните коды и подтвердите это.</p>}
    </div>
    <div className="dialog-foot flex end">
      <button className="btn primary" disabled={!saved} onClick={finish}>Готово</button>
    </div>
  </Dialog>;
}

export function MfaSettings({user, busy, setBusy, onChange}) {
  const [info,setInfo] = useState(null);
  const [reload,setReload] = useState(0);
  const [loadError,setLoadError] = useState("");
  const [step,setStep] = useState("");
  const [setup,setSetup] = useState(null);
  const [codes,setCodes] = useState(null);
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const nowBusy = !!busy;

  useEffect(()=>{
    const controller = new AbortController();
    setLoadError("");
    api("auth/security","GET",undefined,controller.signal)
      .then(data=>{if (!controller.signal.aborted) setInfo(data);})
      .catch(e=>{if (!controller.signal.aborted) setLoadError(e.message);});
    return ()=>controller.abort();
  },[user, reload]);

  useEffect(()=>{
    if (!setup || nowBusy) return;
    const id = setTimeout(()=>{
      setSetup(null);
      setError("");
      setStep("expired");
    }, Math.max(0, setup.until - Date.now()));
    return ()=>clearTimeout(id);
  },[setup, nowBusy]);

  function open(next) {
    setNotice("");
    setError("");
    setStep(next);
  }
  async function close() {
    if (nowBusy) return;
    setStep("");
    setCodes(null);
    setError("");
    if (setup || step==="expired") {
      setSetup(null);
      setBusy("cancel");
      try {await api("auth/mfa/cancel","POST",{});}
      catch(e) {setLoadError(e.message);}
      finally {setBusy("");}
    }
  }

  async function submit(event) {
    event.preventDefault();
    if (nowBusy) return;
    const form = event.currentTarget;
    const body = Object.fromEntries(new FormData(form));
    delete body.username;
    form.reset();
    setBusy("mfa");
    setError("");
    try {
      const result = await api("auth/mfa/"+step,"POST",body);
      if (step==="start") {
        setSetup({secret:result.secret,qr:result.qr,until:Date.now()+result.expires_in*1000});
        setStep("enable");
        return;
      }
      setSetup(null);
      setInfo({enabled:!!result.codes,remaining:result.codes?.length || 0});
      setCodes(result.codes || null);
      setStep(result.codes ? "codes" : "");
      setNotice(step==="disable" ? "Двухфакторный вход отключён." :
        step==="enable" ? "Двухфакторный вход включён." : "Резервные коды заменены.");
      onChange(result.user);
    } catch (e) {
      if (e.status===409) {
        setSetup(null);
        setStep("");
        setReload(n=>n+1);
      }
      setError(e.message);
    } finally {setBusy("");}
  }

  const enabled = info?.enabled;
  return <div className="account-sessions mfa-settings">
    <div className="mfa-about">
      <strong><ShieldCheck size={19} aria-hidden="true"/>Двухфакторный вход
        {info && !loadError && <span className={enabled ? "mfa-badge active" : "mfa-badge"}>
          {enabled ? "Включён" : "Выключен"}</span>}
      </strong>
      {loadError ? <p role="alert">{loadError}</p> : !info ? <Busy>Проверяем настройки…</Busy> :
        <p>{enabled ? "Доступно резервных кодов — "+info.remaining+" из 8." :
          "После пароля понадобится одноразовый код из приложения."}</p>}
      {!loadError && enabled && info.remaining <= 2 && <p role="status" className="message">
        {info.remaining ? "Замените коды, пока есть запас. Для замены нужен код из приложения или один неиспользованный резервный код." :
          "Резервные коды закончились. Создайте новые с помощью приложения."}
      </p>}
      {!step && error && <p className="message error" role="alert">{error}</p>}
      {!step && notice && <p role="status" className="recorded"><Check size={16}/>{notice}</p>}
    </div>
    <div className="security-actions">
      {loadError ? <button className="btn" onClick={()=>setReload(n=>n+1)}>Повторить</button> :
        info && (enabled ? <>
          <button className="btn" disabled={nowBusy} onClick={()=>open("reissue")} aria-haspopup="dialog">
            <KeyRound size={17}/>Заменить коды</button>
          <button className="btn" disabled={nowBusy} onClick={()=>open("disable")} aria-haspopup="dialog">Отключить</button>
        </> : <button className="btn" disabled={nowBusy} onClick={()=>open("start")} aria-haspopup="dialog">Настроить</button>)}
    </div>
    {codes ? <RecoveryCodes codes={codes} close={close}/> : step &&
      <Dialog key={step} title={titles[step]} onClose={close} busy={nowBusy}>
        {step==="expired" ? <>
          <div className="modal-body">Старый QR-код больше не действует. Удалите прежнюю запись в приложении и начните заново.</div>
          <div className="dialog-foot flex end"><button className="btn primary" onClick={()=>open("start")}>Начать заново</button></div>
        </> : <form onSubmit={submit} onInput={()=>setError("")}>
          <fieldset className="modal-body" disabled={nowBusy}>
            {step==="start" && <p>Откройте на телефоне приложение для одноразовых кодов. После подтверждения пароля появится QR-код.</p>}
            {step==="disable" && <p>Для входа останется только пароль. Приложение и резервные коды перестанут действовать.</p>}
            {step==="reissue" && <p>Старые резервные коды перестанут действовать. Приложение останется подключённым.</p>}
            {setup ? <>
              <p>Отсканируйте QR-код в приложении для одноразовых кодов. На подключение есть 5 минут.</p>
              <img className="mfa-qr" src={setup.qr} alt="QR-код для настройки двухфакторного входа"/>
              <details className="mfa-manual">
                <summary>Ввести ключ вручную</summary>
                <p>Добавьте запись «Сверка» с кодами по времени. Никому не передавайте этот ключ.</p>
                <code>{setup.secret}</code>
              </details>
            </> : <Password email={user.email}/>}
            {step!=="start" && <Code setup={!!setup}/>}
            {step!=="start" && <small className="subtle">После подтверждения другие сеансы завершатся.</small>}
            {error && <p role="alert" className="message error">{error}</p>}
          </fieldset>
          <div className="dialog-foot flex end wrap">
            <button type="button" className="btn" disabled={nowBusy} onClick={close}>Отмена</button>
            <button type="submit" className="btn primary" disabled={nowBusy}>
              {nowBusy ? <Busy>Проверяем…</Busy> : {start:"Продолжить",enable:"Включить",reissue:"Заменить коды",disable:"Отключить"}[step]}
            </button>
          </div>
        </form>}
      </Dialog>}
  </div>;
}

export function SessionList({user,busy,setBusy}) {
  const [open,setOpen] = useState(false);
  const [sessions,setSessions] = useState(null);
  const [target,setTarget] = useState(null);
  const [error,setError] = useState("");
  const [done,setDone] = useState(false);
  const [refresh,setRefresh] = useState(0);
  useEffect(()=>{
    if (!open) return;
    const ac = new AbortController();
    setSessions(null);
    setError("");
    api("auth/security","GET",undefined,ac.signal)
      .then(data=>{if (!ac.signal.aborted) setSessions(data.sessions);})
      .catch(e=>{if (!ac.signal.aborted) setError(e.message);});
    return ()=>ac.abort();
  },[open,refresh]);

  function close() {
    if (target) {setTarget(null);setError("");}
    else {setOpen(false);setDone(false);setSessions(null);}
  }
  async function revoke(event) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const current_password = new FormData(form).get("current_password");
    form.reset();
    setError("");
    setBusy("revoke");
    try {
      await api("auth/sessions/"+target.id+"/revoke","POST",{current_password});
      setTarget(null);
      setDone(true);
      setRefresh(n=>n+1);
    } catch (e) {
      if (e.status===404) {setTarget(null);setRefresh(n=>n+1);}
      setError(e.message);
    } finally {setBusy("");}
  }
  return <>
    <button className="btn" aria-haspopup="dialog" disabled={!!busy} onClick={()=>setOpen(true)}>Все сеансы</button>
    {open && <Dialog key={target?.id || "all"} title={target ? "Завершить сеанс?" : "Активные сеансы"} busy={!!busy} onClose={close}>
      {target ? <form onSubmit={revoke} onInput={()=>setError("")}>
        <fieldset className="modal-body" disabled={!!busy}>
          <p>В выбранном браузере потребуется войти заново. Несохранённые изменения могут быть потеряны.</p>
          <Device session={target}/>
          <Password email={user.email}/>
          {error && <p className="message error" role="alert">{error}</p>}
        </fieldset>
        <div className="dialog-foot flex end wrap">
          <button type="button" className="btn" onClick={close} disabled={!!busy}>Отмена</button>
          <button type="submit" className="btn primary" disabled={!!busy}>{busy ? <Busy>Завершаем…</Busy> : "Завершить сеанс"}</button>
        </div>
      </form> : <div className="modal-body">
        {done && <p role="status" className="recorded"><Check size={17}/>Сеанс завершён</p>}
        {error ? <p role="alert" className="message error">{error}</p> :
          !sessions ? <Busy>Загружаем сеансы…</Busy> :
          sessions.map(row=><Device key={row.id} session={row} onRevoke={()=>{setDone(false);setTarget(row);}}/>)}
        <button className="text-button mfa-select" onClick={()=>{setDone(false);setRefresh(n=>n+1);}}>
          <RefreshCw size={16}/>Обновить список</button>
      </div>}
    </Dialog>}
  </>;
}

function Device({session,onRevoke}) {
  const Icon = ["iPhone","iPad","Android"].includes(session.platform) ? Smartphone : Monitor;
  return <div className="mfa-device">
    <Icon size={20} aria-hidden="true"/>
    <div>
      <strong>{[session.browser,session.platform].filter(Boolean).join(" · ")}</strong>
      {session.started_at && <small>Вход {date.format(session.started_at*1000)}</small>}
      <small>До {date.format(session.expires_at*1000)}</small>
    </div>
    {session.current ? <span className="mfa-badge active">Текущий</span> :
      onRevoke && <button className="text-button remove" onClick={onRevoke}>Завершить</button>}
  </div>;
}
