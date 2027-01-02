import React, {useRef, useState} from "react";
import {ArrowRight, FilePenLine, FileUp, LibraryBig, TextCursorInput} from "lucide-react";
import {acceptedFiles, formatDate, formatHint} from "./common";
import "./intake.css";

function Folder() {
  return <svg className="intake-art" viewBox="0 0 220 145" aria-hidden="true">
    <defs>
      <linearGradient id="inside" x2="0.7" y2="1"><stop stopColor="#638efa"/><stop offset="1" stopColor="#143dba"/></linearGradient>
      <linearGradient id="sleeve" x2=".28" y2="1"><stop stopColor="#93c5ff"/><stop offset="1" stopColor="#3868ef"/></linearGradient>
    </defs>
    <ellipse cx="110" cy="127" rx="74" ry="5" fill="#3556c8" opacity=".14"/>
    <path d="M47 117 38 40Q37 30 47 30H83L97 42H170Q179 42 178 52L172 118Z" fill="url(#inside)"/>
    <g className="intake-pages">
      <rect x="61" y="24" width="82" height="90" rx="6" fill="#cde3ff" transform="rotate(-11 102 69)"/>
      <g transform="rotate(7 120 65)">
        <rect x="78" y="15" width="84" height="98" rx="6" fill="#fff" stroke="#bfd8ff"/>
        <path d="M91 31h23m-23 11h56M91 51h44" fill="none" stroke="#b3cbf7" strokeWidth="4" strokeLinecap="round"/>
        <path d="M91 31h23" stroke="#4a72dd" strokeWidth="4" strokeLinecap="round"/>
      </g>
    </g>
    <path d="M47 114 41 72Q40 64 49 64H102Q109 64 115 59L120 55Q124 52 130 52H178Q188 52 186 63L174 116Q172 125 162 125H59Q49 125 47 114Z" fill="url(#sleeve)" stroke="#b7daff" strokeWidth="1.25"/>
    <path d="M110 105V79m-11 11 11-11 11 11" stroke="white" fill="none" strokeWidth="5" strokeLinecap="round" strokeLinejoin="round"/>
    <path className="glints" fill="#77acff" d="M19 48q1 10 9 11-8 1-9 11-1-10-9-11 8-1 9-11M191 13q1 13 12 14-11 1-12 14-1-13-12-14 11-1 12-14M202 81q0 7 7 8-7 1-7 8-1-7-7-8 6-1 7-8"/>
  </svg>;
}

export default function ReviewStart({draft,resume,begin}) {
  const input = useRef(null);
  const [drag,setDrag] = useState(false);
  const [error,setError] = useState("");
  function choose(files) {
    setDrag(false);
    if (!files.length) return;
    if (files.length!==1) return setError("Добавьте один файл договора.");
    setError("");
    begin(files[0]);
  }
  return <section className="overview start intake">
    <div className="page-title"><h1>Проверка договора</h1>
      <a className="text-button" href="#library"><LibraryBig size={18}/>Библиотека</a>
    </div>
    {draft?.inputs && <div className="panel draft-summary">
      <FilePenLine aria-hidden="true"/><div><strong>{draft.inputs.title || "Без названия"}</strong>
      <p className="subtle">Черновик · {formatDate(draft.updated_at)}</p></div>
      <button className="btn" onClick={resume}>Продолжить<ArrowRight/></button>
    </div>}
    <div className="panel intake-body">
      <input type="file" ref={input} hidden accept={acceptedFiles} onChange={e=>{choose(e.target.files);e.target.value="";}}/>
      <button className={"intake-drop"+(drag?" over":"")} onClick={()=>input.current.click()}
        onDragOver={e=>{e.preventDefault();setDrag(true);}}
        onDragLeave={()=>setDrag(false)}
        onDrop={e=>{e.preventDefault();choose(e.dataTransfer.files);}}>
        <Folder/>
        <strong>{drag?"Отпустите файл":"Перетащите договор сюда"}</strong>
        <span>{formatHint}</span>
        <span className="btn primary"><FileUp/>Выбрать файл</span>
      </button>
      {error && <p className="message error" role="alert">{error}</p>}
      <div className="intake-other">
        <TextCursorInput size={23} aria-hidden="true"/>
        <div><h2>Договор в тексте?</h2><p>Вставьте текст в редактор. Для проверки достаточно одного договора.</p></div>
        <button className="btn" onClick={()=>begin()} >Новая проверка<ArrowRight/></button>
      </div>
    </div>
  </section>;
}
