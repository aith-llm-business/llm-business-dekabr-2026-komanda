import React, {useEffect, useRef, useState} from "react";
import {CalendarDays, ChevronRight, Plus, Search, SearchX, Trash2, Upload} from "lucide-react";
import {acceptedFiles, api, Busy, Dialog, documentLimit, DocumentLimit, formatHint, inputs, ocrNotice,
  UnsavedChanges, uploadDocument, useUnsavedChanges} from "./common";
import {importedTitle} from "./intake.mjs";
import Policies, {Editions, displayDay, localDay} from "./Policies";
import Knowledge from "./Knowledge";
import "./library.css";

function AddDocument({kind,base,onClose,onSave}) {
  const [values,setValues] = useState({kind,title:base?.title || "",text:base?.text || ""});
  const [effective,setEffective] = useState(base?localDay():"");
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  const [notice,setNotice] = useState("");
  const [closing,setClosing] = useState(false);
  const changed = values.title!==(base?.title || "") || values.text!==(base?.text || "") || effective!==(base?localDay():"");
  const oversized = values.text.length>documentLimit;
  const scheduled = base?.scheduled > localDay() ? base.scheduled : null;
  const dateAllowed = !base || (effective>=localDay() && (!scheduled || effective<=scheduled));
  const canSave = !!values.title.trim() && !!values.text.trim() && !oversized && dateAllowed;
  useUnsavedChanges(changed);
  const requestClose = () => changed ? setClosing(true) : onClose();
  const file = useRef(null);
  async function importFile(e) {
    const picked = e.target.files?.[0];
    e.target.value="";
    if (!picked) return;
    setBusy(true);
    setError("");
    try {
      const {text,ocr_pages} = await uploadDocument(picked);
      setNotice(ocrNotice(ocr_pages));
      setValues({...values, text, title:values.title.trim() ? values.title : importedTitle(picked.name)});
    } catch (e) {setError(e.message);}
    finally {setBusy(false);}
  }
  async function save() {
    if (busy || !canSave) return;
    setClosing(false);
    setBusy(true);
    setError("");
    try {
      const catalog = base ? await api("library/"+base.id+"/editions","POST",{
        title:values.title,text:values.text,effective,revision:base.latest
      }) : await api("library?editions=1","POST",effective?{...values,effective}:values);
      onSave(catalog,values.kind);
    }
    catch (e) {setError(e.message);}
    finally {setBusy(false);}
  }
  return <><Dialog wide title={base?"Новая редакция":"Добавить в библиотеку"} onClose={requestClose} busy={busy}>
    <form onSubmit={e=>{e.preventDefault();save();}}>
      <fieldset disabled={busy} className="editor-body">
        <div className="edition-controls">
        <label className="label">Тип документа
          <select disabled={!!base} value={values.kind} onChange={e=>setValues({...values,kind:e.target.value})}>
            <option value="template">Шаблон</option><option value="policy">Регламент</option>
          </select>
        </label>
        <label className="label">{base?"Действует с":"Действует с (по умолчанию сегодня)"}
          <input type="date" min={base?localDay():undefined} max={scheduled||undefined} required={!!base} value={effective} onChange={e=>setEffective(e.target.value)}/>
        </label>
        </div>
        {scheduled && <p className="subtle">Уже есть редакция на {displayDay(scheduled)}. Для её замены выберите ту же или более раннюю дату.</p>}
        <label className="label">Название документа
          <input required maxLength={180} value={values.title} onChange={e=>setValues({...values,title:e.target.value})}/>
        </label>
        {oversized && <DocumentLimit name="Содержимое документа"/>}
        <textarea required className="editor-text" aria-label="Содержимое документа"
          aria-invalid={oversized} aria-describedby={oversized ? "document-limit" : undefined}
          placeholder="Вставьте текст или загрузите файл" value={values.text} onChange={e=>setValues({...values,text:e.target.value})}/>
        <div className="flex between wrap">
          <input ref={file} type="file" accept={acceptedFiles} hidden onChange={importFile}/>
          <button type="button" className="text-button" onClick={()=>file.current.click()}><Upload size={16}/>Загрузить файл</button>
          <span className="subtle">{formatHint}</span>
        </div>
        {notice && <p className="message" role="status">{notice}</p>}
        <p className="subtle">Используйте документы без персональных и конфиденциальных данных.</p>
        {error && <p role="alert" className="message error">{error}</p>}
      </fieldset>
      <div className="dialog-foot flex end wrap">
        <button type="button" className="btn" disabled={busy} onClick={requestClose}>Отмена</button>
        <button className="btn primary" disabled={busy || !canSave}>{busy ? <Busy/> : base?"Сохранить редакцию":"Сохранить документ"}</button>
      </div>
    </form>
  </Dialog>
  {closing && <UnsavedChanges resume={()=>setClosing(false)} discard={onClose}
    saveLabel="Сохранить документ" save={canSave ? save : null}/>}
  </>;
}

function FolderArt() {
  return <svg className="library-folder" viewBox="0 0 160 110" aria-hidden="true">
    <ellipse cx="80" cy="97" rx="54" ry="6" fill="currentColor" opacity=".12"/>
    <path d="M29 86V34Q29 28 35 28H60L70 37H122Q128 37 128 43V86Z" fill="#2558c9"/>
    <g transform="rotate(-9 68 56)">
      <rect x="45" y="17" width="60" height="67" rx="5" fill="#a8c6ff"/>
    </g>
    <g transform="rotate(8 85 51)">
      <rect x="54" y="13" width="60" height="71" rx="5" fill="#fbfdff" stroke="#bfd3fe"/>
      <path d="M65 26H84" stroke="#5286f2" strokeWidth="4" strokeLinecap="round"/>
      <path d="M65 36H103M65 44H96" stroke="#c1d5ff" strokeWidth="3" strokeLinecap="round"/>
    </g>
    <path d="M29 86 21 55Q19 49 26 49H74L83 55H131Q139 55 136 62L128 88Q126 95 120 95H37Q31 95 29 86Z" fill="#447bf0"/>
    <path d="M28 82 21 55Q19 49 26 49H74L83 55H131Q139 55 136 62L134 68Q78 59 28 82" fill="#74a7ff"/>
    <path d="M66 74H92" stroke="white" strokeWidth="4" strokeLinecap="round"/>
    <path d="M133 11Q134 20 141 21Q134 22 133 31Q132 22 125 21Q132 20 133 11M15 31 17 36 22 38 17 40 15 45 13 40 8 38 13 36Z" fill="#89adff"/>
  </svg>;
}

function DocumentCard({item,onOpen}) {
  return <button className="library-row panel" onClick={onOpen} aria-haspopup="dialog" aria-label={item.title}>
    <svg viewBox="0 0 44 52" className="library-sheet" aria-hidden="true">
      <path d="M8 2H27L41 16V45Q41 50 36 50H8Q3 50 3 45V7Q3 2 8 2Z" fill="currentColor" opacity=".12"/>
      <path d="M8 2H27L41 16V45Q41 50 36 50H8Q3 50 3 45V7Q3 2 8 2Z" fill="none" stroke="currentColor" strokeWidth="2" opacity=".42"/>
      <path d="M26 1H28L42 15V17H31Q26 17 26 12Z" fill="currentColor" opacity=".8"/>
      <path d="M12 24H32M12 31H32M12 38H24" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round"/>
    </svg>
    <strong title={item.title}>{item.title}</strong>
    <span className="library-excerpt">{item.text.slice(0,600)}</span>
    <time dateTime={item.effective}><CalendarDays size={15} aria-hidden="true"/>
      <span>Ред. {item.revision} · {item.active?"с ":"планируется с "}{displayDay(item.effective)}
        {item.active && item.scheduled ? <small>Новая редакция с {displayDay(item.scheduled)}</small> : null}
      </span>
    </time>
    <ChevronRight className="library-arrow" size={18} aria-hidden="true"/>
  </button>;
}

export default function Library({requestedId}) {
  const [rows,setRows] = useState(null);
  const [error,setError] = useState("");
  const [kind,setKind] = useState("template");
  const [query,setQuery] = useState("");
  const search = useRef(null);
  const [dialog,setDialog] = useState(null);
  const [deleting,setDeleting] = useState(false);
  useEffect(()=>{
    if (!requestedId && rows) return;
    const controller = new AbortController();
    setError("");
    api("library?editions=1","GET",undefined,controller.signal).then(catalog=>{
      if (controller.signal.aborted) return;
      setRows(catalog);
      if (!requestedId) return;
      const item = catalog.find(row=>row.id===requestedId);
      if (item) {
        setKind(item.kind);
        setQuery("");
        setDialog(current=>current || {item});
      } else setError("Документ не найден в личной библиотеке.");
      // Повторный выбор того же документа в поиске тоже должен открыть карточку.
      location.replace("#library");
    }).catch(e=>{if (!controller.signal.aborted) setError(e.message);});
    return ()=>controller.abort();
  },[requestedId]);
  const current = rows?.filter(item=>item.kind===kind);
  const documents = kind==="template" || kind==="policy";
  const term = query.trim().toLowerCase();
  const shown = current?.filter(item=>item.title.toLowerCase().includes(term));
  function add(catalog,selected) {
    setRows(catalog);setKind(selected);setQuery("");setDialog(null);
  }
  async function remove() {
    setDeleting(true);
    try {
      await api("library/"+dialog.item.id+"?revision="+dialog.item.latest,"DELETE");
      setRows(rows.filter(row=>row.id!==dialog.item.id));
      setDialog(null);
    } catch(e) {setDialog({...dialog,error:e.message});}
    finally {setDeleting(false);}
  }
  return <div className="overview">
    <div className="page-title">
      <h1>Библиотека</h1>
      {documents && <button className="btn primary" disabled={!rows} onClick={()=>setDialog({add:true})}><Plus/>Добавить документ</button>}
    </div>
    {error && <p className="message error" role="alert">{error}</p>}
    <section className="library-shelf" data-kind={kind}>
      <div className="library-tools">
        <div className="tabs">
          {[["template","Шаблоны"],["policy","Регламенты"],["rules","Правила"],["knowledge","База знаний"]].map(([key,title])=>
            <button key={key} aria-pressed={kind===key} onClick={()=>{setKind(key);setQuery("");}}>
              {title}{rows && (key==="template" || key==="policy") && <span aria-hidden="true">{rows.filter(row=>row.kind===key).length}</span>}
            </button>)}
        </div>
        {!!current?.length && <label className="library-search">
          <Search size={17} aria-hidden="true"/>
          <input ref={search} aria-label="Поиск по названию" placeholder="Поиск по названию" type="search" value={query} onChange={e=>setQuery(e.target.value)}/>
        </label>}
      </div>
      {kind==="rules" && <Policies/>}
      {kind==="knowledge" && <Knowledge/>}
      {documents && !rows && !error && <div className="empty"><Busy>Загружаем документы…</Busy></div>}
      {documents && shown?.length===0 && <div className="panel library-empty">
        {term ? <SearchX size={38} aria-hidden="true"/> : <FolderArt/>}
        <h2 aria-live="polite">{term ? "Документы не найдены" : kind==="template" ? "Шаблонов пока нет" : "Регламентов пока нет"}</h2>
        {term ? <button className="text-button" onClick={()=>{setQuery("");search.current.focus();}}>Сбросить поиск</button> :
          <p>Добавьте {kind==="template" ? "типовой договор" : "регламент компании"}, чтобы выбирать его при каждой новой проверке.</p>}
      </div>}
      {!!shown?.length && <div className="library-grid">
        {shown.map(item=><DocumentCard key={item.id} item={item} onOpen={()=>setDialog({item})}/>)}
      </div>}
    </section>
    {dialog?.add ? <AddDocument kind={kind} base={dialog.base} onClose={()=>setDialog(null)} onSave={add}/> :
      dialog?.archive ? <Editions item={dialog.item} onClose={()=>setDialog(null)} onEdit={base=>setDialog({add:true,base})}/> :
      dialog?.item && <Dialog wide={!dialog.remove} title={dialog.remove ? "Удалить документ?" : inputs[dialog.item.kind]} onClose={()=>setDialog(null)} busy={deleting}>
        <div className="modal-body">
          <h3>{dialog.item.title}</h3>
          {dialog.remove ? <p>Документ и все его редакции исчезнут из библиотеки. В сохранённых проверках его текст останется.</p> :
            <div className="library-text">{dialog.item.text}</div>}
          {dialog.error && <p className="message error" role="alert">{dialog.error}</p>}
        </div>
        <div className="dialog-foot flex end wrap">
          {!dialog.remove && <>
            <button className="btn" onClick={()=>setDialog({...dialog,archive:true})}>Все редакции</button>
            <button className="btn primary" onClick={()=>setDialog({add:true,base:dialog.item})}>Новая редакция</button>
          </>}
          {dialog.remove && <button className="btn" disabled={deleting} onClick={()=>setDialog({item:dialog.item})}>Отмена</button>}
          <button className="text-button remove" disabled={deleting} onClick={dialog.remove ? remove : ()=>setDialog({...dialog,remove:true})}>
            <Trash2 size={16}/>{dialog.remove ? "Удалить" : "Удалить из библиотеки"}
          </button>
        </div>
      </Dialog>}
  </div>;
}
