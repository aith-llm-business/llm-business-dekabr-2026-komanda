import React, {useCallback, useEffect, useRef, useState} from "react";
import {ArrowRight, Bell, BellOff, CheckCheck, CircleAlert, CircleCheck, MessageSquare, RefreshCw, Route} from "lucide-react";
import {api, Busy, Dialog, formatDate} from "./common";
import "./notifications.css";

const eventLabels = {
  delegated:"Вам передан договор на согласование",
  forward:"Решено передать договор на внутреннее согласование",
  assigned:"Вам назначен этап согласования",
  advanced:"Этап согласования завершён",
  approved:"Договор согласован",
  returned:"Договор возвращён на доработку",
  canceled:"Маршрут согласования отменён",
  comment:"Новый комментарий к договору",
  overdue:"Срок согласования истёк"
};
const eventIcons = {approved:CircleCheck, comment:MessageSquare, overdue:CircleAlert};
const calendarDate = new Intl.DateTimeFormat("ru-RU", {dateStyle:"medium"});

export default function Notifications() {
  const [open,setOpen] = useState(false);
  const [inbox,setInbox] = useState(null);
  const [loadError,setLoadError] = useState("");
  const [writeError,setWriteError] = useState("");
  const [busy,setBusy] = useState(false);
  const reader = useRef(null);
  const writer = useRef(null);

  const refresh = useCallback(async () => {
    if (writer.current || document.hidden) return;
    reader.current?.abort();
    const controller = new AbortController();
    reader.current = controller;
    try {
      const result = await api("notifications","GET",undefined,controller.signal);
      if (!controller.signal.aborted) {setInbox(result);setLoadError("");}
    } catch (e) {
      if (!controller.signal.aborted) setLoadError(e.message);
    }
  },[]);

  useEffect(()=>{
    refresh();
    const interval = setInterval(refresh,20000);
    window.addEventListener("focus",refresh);
    window.addEventListener("hashchange",refresh);
    window.addEventListener("sverka-notifications",refresh);
    document.addEventListener("visibilitychange",refresh);
    return ()=>{
      clearInterval(interval);
      window.removeEventListener("focus",refresh);
      window.removeEventListener("hashchange",refresh);
      window.removeEventListener("sverka-notifications",refresh);
      document.removeEventListener("visibilitychange",refresh);
      reader.current?.abort();
      writer.current?.abort();
    };
  },[refresh]);

  async function read(item = null) {
    if (writer.current) return;
    const controller = new AbortController();
    writer.current = controller;
    reader.current?.abort();
    setBusy(true);
    setWriteError("");
    try {
      const result = await api("notifications/read","POST",{id:item?.id ?? null},controller.signal);
      if (controller.signal.aborted) return;
      setInbox(result);
      setLoadError("");
      if (item) {
        setOpen(false);
        location.hash = "review/" + item.report_id;
      }
    } catch (e) {
      if (!controller.signal.aborted) setWriteError(e.message);
    } finally {
      writer.current = null;
      if (!controller.signal.aborted) {
        setBusy(false);
        refresh();
      }
    }
  }
  const unread = inbox?.unread || 0;
  return <>
    <button className="icon-btn notice-trigger" type="button" aria-label="Уведомления" aria-haspopup="dialog"
      title={unread ? "Непрочитанных уведомлений — " + unread : "Уведомления"}
      onClick={()=>{setOpen(true);setWriteError("");refresh();}}>
      <Bell size={20} aria-hidden="true"/>
      {unread>0 && <span className="notice-count" aria-hidden="true">{unread>99 ? "99+" : unread}</span>}
    </button>
    {open && <Dialog title="Уведомления" onClose={()=>setOpen(false)} busy={busy}>
      <div className="modal-body notice-body">
        {writeError && <p className="message error" role="alert">{writeError}</p>}
        {loadError ? <p className="message error" role="alert">{loadError}</p> :
          !inbox ? <Busy>Загружаем уведомления…</Busy> :
          <>
            {!inbox.items.length ? <div className="notice-empty">
              <BellOff size={25} aria-hidden="true"/>
              <p>Пока нет уведомлений.</p>
            </div> : <ul className="notice-list">
              {inbox.items.map(item=>{
                const Icon = eventIcons[item.event] || Route;
                const when = item.due_on ? "Срок до " + calendarDate.format(new Date(item.due_on+"T00:00:00"))
                  : formatDate(item.created_at);
                return <li key={item.id}>
                  <button type="button" className="notice-item" disabled={busy}
                    data-unread={!item.read} data-overdue={item.event==="overdue"} onClick={()=>read(item)}>
                    <Icon className="notice-icon" size={18} aria-hidden="true"/>
                    <span className="notice-content">
                      <strong>{eventLabels[item.event] || "Обновление по договору"}</strong>
                      <span>{item.title}{item.stage && " · " + item.stage}</span>
                      <small>{when}{!item.read && <span className="sr-notice"> · Не прочитано</span>}</small>
                    </span>
                    <ArrowRight size={17} aria-hidden="true"/>
                  </button>
                </li>;
              })}
            </ul>}
            {inbox.total>inbox.items.length && <p className="notice-total subtle">
              Показано {inbox.items.length} из {inbox.total}.
            </p>}
          </>}
      </div>
      <div className="dialog-foot notice-footer">
        <button type="button" className="text-button" disabled={busy} onClick={refresh}>
          <RefreshCw size={17} aria-hidden="true"/>Обновить</button>
        {unread>0 && !loadError && <button type="button" className="text-button" disabled={busy} onClick={()=>read()}>
          <CheckCheck size={17} aria-hidden="true"/>Прочитать все</button>}
      </div>
    </Dialog>}
  </>;
}
