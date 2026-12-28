import React, {useState} from "react";
import {ShieldCheck} from "lucide-react";
import {api, Busy, Dialog, DocumentLimit, documentLimit, inputs} from "./common";
import "./privacy.css";

const fields = ["contract", "template", "policy"];

export default function RedactDialog({values, onApply, onClose}) {
  const [terms, setTerms] = useState("");
  const [result, setResult] = useState(null);
  const [draft, setDraft] = useState(null);
  const [active, setActive] = useState("contract");
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  const oversized = draft && fields.find(key=>draft[key].length > documentLimit);

  async function preview() {
    setError("");
    setWorking(true);
    try {
      const next = await api("privacy/redact", "POST", {
        inputs: values,
        terms: terms.split("\n").map(line=>line.trim()).filter(Boolean)
      });
      setResult(next);
      setDraft(next.inputs);
    } catch (e) {
      setError(e.message);
    } finally {setWorking(false);}
  }
  return <Dialog wide title="Скрыть данные в тексте" onClose={onClose} busy={working}>
    <div className="modal-body privacy-editor">
      {draft ? <>
        <p role="status">{result.total
          ? "Выполнено замен — " + result.total + ". Проверьте тексты перед применением."
          : "Подходящих реквизитов и фраз не найдено. Проверьте тексты и при необходимости исправьте их вручную."}</p>
        <label className="label">Название проверки
          <input value={draft.title} maxLength={180} onChange={event=>setDraft({...draft,title:event.target.value})}/>
        </label>
        <div className="tabs flex wrap" role="group" aria-label="Документы">
          {fields.map(key=><button type="button" aria-pressed={active===key} key={key} onClick={()=>setActive(key)}>
            {inputs[key]}</button>)}
        </div>
        {oversized && <DocumentLimit name={inputs[oversized]}/>}
        <textarea className="editor-text" aria-label={inputs[active]} value={draft[active]}
          onChange={event=>setDraft({...draft,[active]:event.target.value})}/>
        <p className="subtle">Изменения применятся к полям этой проверки. Исходные файлы, библиотека и прежние копии сохранятся.</p>
      </> : <>
        <p>«Сверка» предложит замены для найденных контактов и реквизитов. Добавьте имена, адреса и другие сведения, которые нужно скрыть.</p>
        <label className="label">Фразы для замены, каждая с новой строки
          <textarea rows={4} maxLength={2500} value={terms} disabled={working}
            placeholder={"Иванов Иван Иванович\nулица Примерная, дом 10"} onChange={event=>setTerms(event.target.value)}/>
        </label>
        <p className="subtle">Автоматический поиск может пропустить сведения. Просмотрите все документы перед применением.</p>
      </>}
      {error && <p className="message error" role="alert">{error}</p>}
    </div>
    <div className="dialog-foot flex end wrap">
      <button type="button" className="btn" disabled={working} onClick={onClose}>Отмена</button>
      {draft ? <button type="button" className="btn primary" disabled={!!oversized} onClick={()=>onApply(draft)}>
        <ShieldCheck size={18}/>Применить к проверке</button>
        : <button type="button" className="btn primary" disabled={working} onClick={preview}>
          {working ? <Busy>Ищем реквизиты…</Busy> : "Предпросмотр"}</button>}
    </div>
  </Dialog>;
}
