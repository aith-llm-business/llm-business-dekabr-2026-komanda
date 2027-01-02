import React, {useEffect, useMemo, useRef, useState} from "react";
import {Upload, Plus, FileText, Paperclip, ScanText, Check, Save, Trash2, ShieldCheck} from "lucide-react";
import {acceptedFiles, api, Busy, Dialog, documentLimit, DocumentLimit, formatHint, inputs, numbers,
  ocrNotice, UnsavedChanges, uploadDocument, useUnsavedChanges} from "./common";
import {useDraftEditor} from "./Drafts";
import RedactDialog from "./RedactDialog";
import {CounterpartyField} from "./Knowledge";
import IntakeCheck from "./IntakeCheck";
import {allowedExample, attachmentText, contractParts, dealLimits, editorInputs,
  importedTitle, invalidDraftTerm, validTerm} from "./intake.mjs";
import {AttachedDocuments, EditorOptions} from "./EditorOptions";

const textFields = ["contract", "template", "policy"];
const placeholders = {
  contract: "Вставьте текст договора или перетащите файл сюда",
  template: "Вставьте текст типового договора или загрузите файл",
  policy: "Вставьте текст регламента или загрузите файл",
};

const emptyInputs = {
  title: "", contract: "", template: "", policy: "",
  deal: {amount: "", payment_days: "", acceptance_days: ""},
};

export default function Editor({initial, initialFile, initialParty="", model, onClose, onCreated, draft, parent, resuming}) {
  const [original] = useState(()=>editorInputs(initial || emptyInputs));
  const [values, setValues] = useState(original);
  const [counterparty,setCounterparty] = useState(initialParty);
  const [active, setActive] = useState("contract");
  const [mode, setMode] = useState(model ? "llm" : "rules");
  const [working, setWorking] = useState("");
  const [error, setError] = useState("");
  const upload = useRef(null);
  const attachmentsInput = useRef(null);
  const [notices,setNotices] = useState({});
  const [names,setNames] = useState({});
  const {main,attachments} = useMemo(()=>contractParts(values.contract),[values.contract]);
  const originalPdf = useRef(null);
  const customTitle = useRef(!!(parent || resuming) && !!original.title.trim());
  const [files,setFiles] = useState({});
  const [library,setLibrary] = useState([]);
  const [failure,setFailure] = useState("");
  const [detached,setDetached] = useState(false);
  const related = detached ? null : parent;
  const [confirm,setConfirm] = useState("");
  const [closing,setClosing] = useState(false);
  const [dragging,setDragging] = useState(false);
  const [redacting,setRedacting] = useState(false);
  const [manualSave,setManualSave] = useState(false);
  useEffect(()=>{
    api("library").then(setLibrary).catch(()=>setFailure("Не удалось открыть библиотеку документов."));
  },[]);
  const options = library.filter(item=>item.kind===active);
  const oversized = textFields.find(key=>values[key].length>documentLimit);
  const hasTerms = Object.values(values.deal).some(v=>v!=="");
  const invalidTerm = Object.keys(numbers).find(key=>values.deal[key]!=="" && !validTerm(key,values.deal[key]));
  const invalidDraft = invalidDraftTerm(values.deal);
  const saveBlocked = !!(oversized || invalidDraft);
  const [termError, setTermError] = useState("");
  const dealFields = useRef({});
  const alert=useRef(null);
  useEffect(()=>{
    if (error && !termError && main.trim()) alert.current?.scrollIntoView({block:"nearest"});
  },[error,termError,main]);
  const filled = key => key==="deal" ? hasTerms && !invalidTerm
    : !!values[key].trim() && values[key].length<=documentLimit;
  const canSave = values.title.trim() || textFields.some(key=>values[key].trim()) || hasTerms;
  const {changed,saving,saved,persist,beforeSubmit,existing,failure:saveError}=useDraftEditor({
    draft,original,values,parent,related,resuming,canSave:!!canSave,
    paused:!!(saveBlocked || working || confirm || closing || redacting || manualSave)
  });
  useUnsavedChanges(changed||saving);
  function requestClose() {
    if(confirm) setConfirm("");
    else if(changed||saving) setClosing(true);
    else onClose();
  }
  async function saveDraft(remove=false,copy=false) {
    if (!draft || working || (!remove && saveBlocked)) return;
    if (!confirm && !copy && (remove || !saved && existing && !saving)) {
      setConfirm(remove ? "remove" : "replace");
      return;
    }
    setWorking("Сохраняем…");
    setError("");
    try {
      await persist({remove,copy,replace:confirm==="replace"&&!copy});
      onClose();
    } catch(e) {
      // Ошибку записи показывает хук до следующего исправления ввода.
      if(remove) setError(e.message);
    }
    finally {setWorking("");setConfirm("");}
  }
  const field = useRef(null);
  const [course,setCourse] = useState(null);
  const [selectedModel, selectModel] = useState("disputa-standard");
  // Согласие относится к одной редакции полей. Любая правка создаёт новый объект.
  const [approved, setApproved] = useState(null);
  const confirmed = approved === values;
  const external = mode === "disputa";
  const eligible = course?.configured && allowedExample(values, course.examples);
  const blocked = external && (!eligible || !confirmed || !course?.models?.includes(selectedModel));
  useEffect(() => {api("disputa").then(setCourse).catch(() => setCourse(null));}, []);
  function openField(key, term) {
    setActive(key);
    setError("");
    setTermError(term || "");
    requestAnimationFrame(() => {
      if (key === "deal") dealFields.current[term || invalidTerm || "amount"]?.focus();
      else field.current?.focus();
    });
  }
  function applyRedaction(redacted) {
    originalPdf.current = null;
    setNames({});
    setFiles(previous=>Object.fromEntries(
      Object.entries(previous).filter(([key])=>redacted[key]===values[key])
    ));
    customTitle.current = !!redacted.title;
    setValues(editorInputs({...redacted,options:values.options}));
    setApproved(null);
    setError("");
    setRedacting(false);
  }
  async function importFiles(selected, append=false) {
    const queue=Array.from(selected);
    if (!queue.length || working) return;
    if (active!=="contract" && queue.length>1) return setError("Добавьте один файл.");
    if (append && !main.trim()) return setError("Сначала добавьте основной договор.");
    setError("");
    // Весь пакет применяется только после успешного чтения последнего файла.
    // При ошибке исходные тексты и настройки остаются на месте.
    let text=values[active];
    let title=values.title;
    let pdf=originalPdf.current;
    const updatedNames={...names};
    let index=attachments.reduce((n,item)=>Math.max(n,item.index),0);
    const updatedNotices={...notices};
    try {
      for (const [i,file] of queue.entries()) {
        setWorking(queue.length>1 ? "Читаем файл "+(i+1)+" из "+queue.length+"…" : "Читаем файл…");
        const doc=await uploadDocument(file);
        const notice=ocrNotice(doc.ocr_pages);
        if (append || i>0) {
          updatedNames[++index]={name:file.name,notice};
          text+=attachmentText(index,doc.text,!!notice);
        } else {
          text=doc.text;
          updatedNotices[active]=notice;
          if(active==="contract") {
            if (!customTitle.current) title=importedTitle(file.name);
            pdf=/\.pdf$/i.test(file.name) && !notice ? {file,text} : null;
            text+=values.contract.slice(main.length);
          }
        }
        if (text.length>documentLimit) throw new Error(active==="contract"
          ? "Договор с приложениями превышает 500 000 знаков. Уменьшите объём документов."
          : "Документ превышает 500 000 знаков. Сократите текст.");
      }
      originalPdf.current=pdf;
      setNames(updatedNames);
      setNotices(updatedNotices);
      setValues({...values,[active]:text,title});
      if (!append) setFiles({...files,[active]:queue[0].name});
    } catch (e) {
      setError(e.message);
    } finally {setWorking("");}
  }
  function removeAttachment(item) {
    setValues({...values,contract:values.contract.slice(0,item.start)+values.contract.slice(item.end)});
    const updated={...names};
    delete updated[item.index];
    setNames(updated);
    setError("");
  }
  // Один и тот же импорт и проверка несохранённых правок при обоих способах открытия.
  useEffect(() => {
    if (initialFile) importFiles([initialFile]);
  }, [initialFile]);
  async function submit(event) {
    event.preventDefault();
    setError("");
    if (working || confirm || oversized) return;
    if (!main.trim()) {
      openField("contract");
      setError("Вставьте текст или загрузите файл.");
      return;
    }
    const {risks,legal,contradictions,completeness}=values.options;
    if (!risks && !legal && !contradictions && !completeness &&
        !values.template.trim() && !values.policy.trim() && !hasTerms) {
      setError("Выберите хотя бы одно направление проверки или добавьте материал для сравнения.");
      return;
    }
    const deal = {};
    for (const key in numbers) {
      if (values.deal[key]==="") {
        deal[key]=null;
        continue;
      }
      const value = Number(values.deal[key]);
      if (!validTerm(key, values.deal[key])) {
        openField("deal",key);
        setError("В поле «" + numbers[key] + "» укажите целое число от 1 до " + dealLimits[key].toLocaleString("ru-RU") + ".");
        return;
      }
      deal[key] = value;
    }
    if (blocked) return;
    setWorking(external ? "Ожидаем ответ Disputa…" : mode === "llm" ? "Сопоставляем пункты договора…" : "Сверяем условия…");
    try {
      const data = {...values, title:values.title.trim() || Array.from(main.trim().slice(0,360).split("\n")[0]).slice(0,180).join(""), deal};
      const payload = {inputs:data, mode};
      if (!external && counterparty.trim()) payload.counterparty = counterparty.trim();
      if (parent) payload.parent_id = related;
      const current=await beforeSubmit();
      if(current) {
        payload.draft_revision=current.revision;
        if(current.id) payload.draft_id=current.id;
      }
      if (external) Object.assign(payload, {model:selectedModel,consent:confirmed});
      const report = await api("reports", "POST", payload);
      onCreated(report,originalPdf.current?.text.trim()===data.contract.trim()?originalPdf.current.file:null);
    } catch (e) {
      setError(e.message);
      setApproved(null);
    } finally {setWorking("");}
  }
  return <><Dialog wide title={resuming ? "Черновик проверки" : parent ? "Новая версия договора" : "Новая проверка"} onClose={requestClose} busy={!!working||saving}>
    <form className="contract-form" onSubmit={submit} noValidate>
      <fieldset disabled={!!working || !!confirm} className="editor-body">
        <div className="editor-heading">
          <label className="label">Название проверки
            <input value={values.title} maxLength="180" placeholder="Заполнится автоматически"
              onChange={event => {
                customTitle.current = !!event.target.value.trim();
                setValues({...values, title:event.target.value});
              }}/>
          </label>
          {draft && <label className="privacy-toggle">
            <input type="checkbox" checked={manualSave} onChange={event=>setManualSave(event.target.checked)}/>
            Ввод без автосохранения
          </label>}
        </div>
        {resuming && parent && <label className="consent subtle">
          <input type="checkbox" checked={detached} onChange={event=>{setDetached(event.target.checked);setApproved(null);setError("");}}/>
          Создать отдельную проверку без связи с предыдущей версией
        </label>}
        <div className="editor-columns">
        <div className="editor-materials">
        <div className="tabs editor-tabs" role="group" aria-label="Материалы проверки">{Object.entries(inputs).map(([key, label]) =>
          <button type="button" key={key} aria-pressed={key === active} aria-label={label}
            aria-description={filled(key) ? "Заполнено" : key==="contract" ? "Обязательно" : "Необязательно"}
            onClick={() => openField(key)}>
            <span className={filled(key) ? "step ready" : "step"} aria-hidden="true">
              {filled(key) ? <Check size={14}/> : key==="contract" ? <FileText size={14}/> : <Plus size={14}/>}
            </span>{label}</button>
        )}</div>
        <p className="subtle material-tip" id="material-tip">{{
          contract:"Достаточно договора. Шаблон, регламент и условия сделки можно добавить по желанию.",
          template:"Необязательно. Добавьте типовой договор, чтобы найти отклонения от образца.",
          policy:"Необязательно. Добавьте внутренние правила компании, чтобы сверить с ними договор.",
          deal:"Все поля необязательны. Укажите только согласованные условия. Если цены нет, оставьте поле пустым.",
        }[active]}</p>
        {oversized && <DocumentLimit name={inputs[oversized]}/>}
        {active === "deal" ? <div className="deal-fields">{Object.entries(numbers).map(([key, label]) =>
          <label key={key} className="label">{label}<input ref={node=>{dealFields.current[key]=node;}}
            type="text" inputMode="numeric" autoComplete="off" placeholder="Необязательно"
            aria-invalid={termError===key || invalidDraft===key}
            aria-describedby={termError===key ? "editor-error" : invalidDraft===key && !error ? "draft-term" : "material-tip"}
            value={values.deal[key]} onChange={event => {
              setTermError("");setError("");
              setValues({...values, deal:{...values.deal, [key]:event.target.value}});
            }}/></label>
        )}</div> : <>
          {active!=="contract" && (failure ? <p className="message">{failure}</p> : options.length>0 && <label className="label">
            Выбрать из библиотеки
            <select value={options.find(item=>item.text===values[active])?.id || ""} onChange={event=>{
              const item = options.find(row=>row.id===event.target.value);
              if (!item) return;
              setValues({...values, [active]:item.text});
              setFiles({...files, [active]:item.title});
              setNotices({...notices,[active]:""});
              setError("");
            }}>
              <option value="" disabled>Выберите документ</option>
              {options.map(item=><option value={item.id} key={item.id}>{item.title}</option>)}
            </select>
          </label>)}
          <textarea ref={field} data-dragging={dragging}
            onDragOver={event=>{if(event.dataTransfer.types.includes("Files")){event.preventDefault();setDragging(true);}}}
            onDragLeave={()=>setDragging(false)}
            onDrop={event=>{
              setDragging(false);
              const {files}=event.dataTransfer;
              if(!files.length) return;
              event.preventDefault();
              importFiles(files,active==="contract" && !!main.trim() && files.length>1);
            }} className="editor-text" aria-label={inputs[active]} key={active} value={values[active]}
            aria-required={active==="contract"} spellCheck={false}
            aria-invalid={values[active].length>documentLimit} aria-describedby={active===oversized ? "document-limit" : "material-tip"}
            placeholder={placeholders[active]} onChange={event => {
              const text=event.target.value;
              setValues({...values,[active]:text});
              setFiles({...files,[active]:""});
              if (!text.trim()) {
                setNotices({...notices,[active]:""});
                if (active==="contract") {setNames({});originalPdf.current=null;}
              }
              setError("");
            }}/>
          <div className="flex wrap editor-imports">
            <input ref={upload} type="file" accept={acceptedFiles} hidden onChange={e=>{importFiles(e.target.files);e.target.value="";}}/>
            <button type="button" className="text-button" onClick={() => upload.current.click()}>
              <Upload size={16}/>{values[active].trim()?"Заменить файл":"Загрузить файл"}</button>
            {active==="contract" && !!main.trim() && <>
              <input ref={attachmentsInput} aria-label="Файлы приложений" type="file" accept={acceptedFiles} multiple hidden
                onChange={e=>{importFiles(e.target.files,true);e.target.value="";}}/>
              <button type="button" className="text-button" onClick={()=>attachmentsInput.current.click()}>
                <Paperclip size={16}/>Добавить приложения</button>
            </>}
            {active!=="contract" && !!values[active] && <button className="text-button remove" type="button"
              onClick={()=>{setValues({...values,[active]:""});setFiles({...files,[active]:""});setNotices({...notices,[active]:""});setError("");}}>
              Очистить
            </button>}
            <span className="subtle">{values[active].length.toLocaleString("ru-RU")} / 500 000</span>
          </div>
          <span className="subtle file-hint">{files[active] || formatHint}</span>
          {active==="contract" && originalPdf.current && !!attachments.length &&
            <p className="subtle">С приложениями в отчёте доступен только объединённый текст. Просмотр исходного PDF доступен для договора без приложений и правок.</p>}
          {active==="contract" && <AttachedDocuments items={attachments} names={names} onRemove={removeAttachment}/>}
        </>}
        {Object.entries(notices).filter(([,notice])=>notice).map(([key,notice])=>
          <p key={key} className="ocr-note" role="status">{inputs[key]} · {notice}</p>)}
        {active==="deal" && !external && <CounterpartyField value={counterparty} onChange={setCounterparty}/>}
        <p className="subtle editor-safety">Используйте документы без персональных и конфиденциальных данных.</p>
        {(values.title || textFields.some(key=>values[key].trim())) &&
          <div className="privacy-entry">
            <button type="button" className="text-button" aria-haspopup="dialog" disabled={!!oversized}
              onClick={()=>setRedacting(true)}><ShieldCheck size={16}/>Скрыть данные в тексте</button>
          </div>}
        </div>
        <EditorOptions options={values.options} onChange={options=>{setValues({...values,options});setError("");}}/>
        </div>
        {(values.contract.trim() || invalidTerm || oversized) && <IntakeCheck values={values} openField={openField} mode={mode} model={model}/>}
        {(canSave || saved) && draft && <div className="flex between wrap draft-buttons">
          <button type="button" className="text-button" onClick={()=>saveDraft()} disabled={saveBlocked || !canSave}>
            <Save size={16}/>Сохранить черновик
          </button>
          {!saveError && !saveBlocked && <span className="subtle draft-notice" role="status">
            {saving ? "Сохраняем…" : !changed && saved ? "Сохранено · "+new Date(saved.updated_at).toLocaleTimeString("ru-RU",{hour:"2-digit",minute:"2-digit"}) :
              changed && canSave ? manualSave ? "Новые изменения ещё не сохранены" : "Автосохранение включено" : ""}
          </span>}
          {saved && <button type="button" className="text-button remove" onClick={()=>saveDraft(true)}><Trash2 size={16}/>Удалить черновик</button>}
        </div>}
        {invalidDraft && !error && <p className="message error" role="alert" id="draft-term">
          Чтобы сохранить черновик, в поле «{numbers[invalidDraft]}» оставьте только цифры (до 16) или очистите его.
        </p>}
        {saveError && !error && <p className="message error" role="alert">{saveError.message}</p>}
        {saveError && [404,409].includes(saveError.status) && <button type="button" className="text-button"
          disabled={saveBlocked||!canSave} onClick={()=>saveDraft(false,true)}>Сохранить отдельную копию</button>}
        {error && <p className="message error" role="alert" ref={alert} id="editor-error">{error}</p>}
      </fieldset>
      <div className="dialog-foot flex between wrap">
        {confirm ? <>
          <div className="draft-question"><span>{confirm==="remove" ? "Удалить сохранённый черновик?" : "Заменить сохранённый черновик?"}</span>
            {confirm==="replace" && <small>{existing?.title || "Без названия"}</small>}
          </div>
          <div className="flex wrap">
            <button type="button" disabled={!!working} className="btn" onClick={()=>setConfirm("")}>Отмена</button>
            <button type="button" disabled={!!working} className={confirm==="remove"?"btn primary":"btn"} onClick={()=>saveDraft(confirm==="remove")}>
              {confirm==="remove" ? "Удалить" : "Заменить"}
            </button>
            {confirm==="replace" && <button type="button" className="btn primary" disabled={!!working}
              onClick={()=>saveDraft(false,true)}>Сохранить отдельно</button>}
          </div>
        </> : <>
          {external && !eligible && <p className="remote-block" role="status">
            <ShieldCheck size={18} aria-hidden="true"/>
            Для Disputa доступен только встроенный пример без изменений. Выберите локальную проверку или откройте исходный пример заново.
          </p>}
          {external && eligible && <div className="remote-options">
            <label className="label">Модель Disputa
              <select value={selectedModel} disabled={!!working} onChange={event => {setApproved(null);selectModel(event.target.value);}}>
                {course?.models.map(name => <option value={name} key={name}>{name}</option>)}
              </select>
            </label>
            <label className="consent"><input type="checkbox" checked={confirmed} disabled={!!working} onChange={e => setApproved(e.target.checked ? values : null)}/>
              Проверен встроенный вымышленный договор. Разрешаю отправить его текст в Disputa и списать стоимость одного запроса из лимита команды.
            </label>
          </div>}
          <select disabled={!!working} aria-label="Способ проверки" value={mode} onChange={event => {setApproved(null);setMode(event.target.value);}}>
            <option value="auto">Автоматически</option>
            {model && <option value="llm">Проверка с ИИ</option>}<option value="rules">Только правила</option>
            {course?.configured && <option disabled={!eligible} value="disputa">Через Disputa{eligible ? "" : " · только исходные примеры"}</option>}
          </select>
          <button className="btn primary" disabled={!!working || !!oversized || blocked}>{working ? <Busy>{working}</Busy> : <><ScanText/>Проверить договор</>}</button>
        </>}
      </div>
    </form>
  </Dialog>
  {redacting && <RedactDialog values={values} onApply={applyRedaction} onClose={()=>setRedacting(false)}/>}
  {closing && <UnsavedChanges resume={()=>setClosing(false)} discard={onClose}
    saveLabel="Сохранить черновик" save={canSave && draft && !saveBlocked ? ()=>{setClosing(false);saveDraft();} : null}/>}
  </>;
}
