import React, {useEffect, useRef} from "react";
import {X, LoaderCircle} from "lucide-react";

export const decisions = {
  pending: "На рассмотрении",
  forward: "Передать на согласование",
  return: "Вернуть на доработку"
};
export const methods = {
  llm: "Проверка с ИИ",
  disputa: "Проверка через Disputa",
  rules: "Только правила",
  fallback: "Проверка по правилам без ИИ"
};
export const conditions = {
  amount: "Стоимость услуг", payment: "Срок оплаты", acceptance: "Срок приёмки",
  price_change: "Изменение цены", act: "Акт приёмки", confidentiality: "Конфиденциальность"
};
export const inputs = {
  contract: "Договор", template: "Шаблон", policy: "Регламент", deal: "Сделка"
};
// У textarea с maxLength браузер незаметно отсекает конец вставленного договора.
export const documentLimit = 500_000;
export const acceptedFiles = ".txt,.docx,.pdf,.png,.jpg,.jpeg";
export const formatHint = "TXT, DOCX, PDF, PNG, JPG · до 50 МБ";
export function DocumentLimit({name}) {
  return <p className="message error" role="alert" id="document-limit">
    В поле «{name}» больше 500 000 символов. Сократите текст, чтобы продолжить.
  </p>;
}
export const numbers = {
  amount: "Стоимость услуг, ₽", payment_days: "Срок оплаты после подписания акта, кал. дн.",
  acceptance_days: "Срок приёмки, кал. дн."
};

let activeId = null;
export function bindUser(id) {
  activeId = id || null;
}

export async function requestApi(path, options = {}) {
  const headers = new Headers(options.headers);
  if (activeId && !["auth/login","auth/register","auth/session"].includes(path)) {
    headers.set("X-Sverka-User", activeId);
  }
  const response = await fetch("/api/" + path, {...options, headers});
  if (response.status === 401 && !["auth/login","auth/register"].includes(path)) {
    window.dispatchEvent(new Event("sverka-session"));
  }
  return response;
}

export async function api(path, method = "GET", data, signal) {
  const options = {method, signal};
  if (data instanceof FormData) options.body = data;
  else if (data) {
    options.headers = {"Content-Type": "application/json"};
    options.body = JSON.stringify(data);
  }
  let response;
  try {
    response = await requestApi(path, options);
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("Сервер недоступен. Проверьте, что приложение запущено, и повторите попытку.");
  }
  const value = await response.json().catch(() => null);
  if (!response.ok || !value) {
    const error = new Error(value?.error || "Не удалось выполнить запрос. Повторите попытку.");
    error.status = response.status;
    throw error;
  }
  return value;
}

export function Dialog({title, onClose, children, wide = false, busy = false}) {
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current;
    el.showModal();
    return () => el.close();
  }, []);
  return <dialog ref={ref} className={wide ? "wide" : ""} aria-label={title} onCancel={event => {
    event.preventDefault();
    if (!busy) onClose();
  }}>
    <div className="dialog-top">
      <h2>{title}</h2>
      <button type="button" className="icon-btn" disabled={busy} aria-label="Закрыть" onClick={onClose}><X size={21}/></button>
    </div>
    {children}
  </dialog>;
}

export function Busy({children}) {
  return <span className="busy" role="status"><LoaderCircle size={18}/>{children}</span>;
}

export function useUnsavedChanges(changed) {
  useEffect(()=>{
    if (!changed) return;
    const warn = event => {
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener("beforeunload",warn);
    return ()=>window.removeEventListener("beforeunload",warn);
  },[changed]);
}

export function UnsavedChanges({resume, discard, save, saveLabel}) {
  return <Dialog title="Сохранить изменения?" onClose={resume}>
    <div className="modal-body">
      <p>Если закрыть окно без сохранения, последние изменения будут потеряны.</p>
      {save && <button className="btn primary" onClick={save}>{saveLabel}</button>}
      <button className="btn" onClick={resume}>Продолжить редактирование</button>
      <button className="text-button remove" onClick={discard}>Не сохранять</button>
    </div>
  </Dialog>;
}

const dateFormatter = new Intl.DateTimeFormat("ru-RU", {
  day:"numeric",month:"short",year:"numeric",hour:"2-digit",minute:"2-digit",
});

export function formatDate(stamp) {
  return dateFormatter.format(new Date(stamp));
}

export async function uploadDocument(file) {
  if (file.size > 50 * 1024 * 1024) throw new Error("Выберите файл до 50 МБ.");
  const form = new FormData();
  form.set("file", file);
  return api("import","POST",form);
}

export function ocrNotice(pages) {
  if (!pages?.length) return "";
  const where = pages.length > 10 ? pages.slice(0,10).join(", ")+"…" : pages.join(", ");
  return "Текст распознан со скана (стр. " + where + "). Сверьте текст, суммы и даты с оригиналом.";
}

export function Brand() {
  return <><span className="brand-icon" aria-hidden="true">
    <img src="/assets/mark.svg" alt="" width="34" height="34"/>
    <span className="season-cap"/>
  </span>Сверка</>;
}
