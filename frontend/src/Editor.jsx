import React, {useEffect, useRef, useState} from "react";
import {Upload, ArrowRight, ScanText, Check, Save, Trash2, ShieldCheck} from "lucide-react";
import {api, Busy, Dialog, documentLimit, DocumentLimit, inputs, numbers, UnsavedChanges, uploadText, useUnsavedChanges} from "./common";
import {useDraftEditor} from "./Drafts";
import RedactDialog from "./RedactDialog";
import {CounterpartyField} from "./Knowledge";
import IntakeCheck from "./IntakeCheck";
import {allowedExample, dealLimits, importedTitle, invalidDraftTerm, validTerm} from "./intake.mjs";

const textFields = ["contract", "template", "policy"];
const placeholders = {
  contract: "Вставьте текст договора или загрузите файл",
  template: "Вставьте текст типового договора или загрузите файл",
  policy: "Вставьте текст регламента или загрузите файл",
};

const emptyInputs = {
  title: "", contract: "", template: "", policy: "",
  deal: {amount: "", payment_days: "", acceptance_days: ""},
};

export default function Editor({initial, initialFile, initialParty="", model, onClose, onCreated, draft, parent, resuming}) {
  const original = initial || emptyInputs;
  const [values, setValues] = useState(original);
  const [counterparty,setCounterparty] = useState(initialParty);
  const [active, setActive] = useState("contract");
  const [mode, setMode] = useState(model ? "llm" : "rules");
  const [working, setWorking] = useState("");
  const [error, setError] = useState("");
  const upload = useRef(null);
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
  const invalidTerm = Object.keys(numbers).find(key=>!validTerm(key,values.deal[key]));
  const invalidDraft = invalidDraftTerm(values.deal);
  const saveBlocked = !!(oversized || invalidDraft);
  const [termError, setTermError] = useState("");
  const dealFields = useRef({});
  const filled = key => key==="deal" ? !invalidTerm
    : !!values[key].trim() && values[key].length<=documentLimit;
  const canSave = values.title.trim() || textFields.some(key=>values[key].trim()) || Object.values(values.deal).some(v=>v!=="");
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
  const missingText = textFields.find(key => !values[key].trim());
  const next = active !== "deal" && (!!missingText || !!invalidTerm);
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
    setFiles(previous=>Object.fromEntries(
      Object.entries(previous).filter(([key])=>redacted[key]===values[key])
    ));
    customTitle.current = !!redacted.title;
    setValues(redacted);
    setApproved(null);
    setError("");
    setRedacting(false);
  }
  async function importFile(file) {
    if (!file || working) return;
    setError("");
    setWorking("Читаем файл…");
    try {
      const text = await uploadText(file);
      if(active==="contract") originalPdf.current=/\.pdf$/i.test(file.name)?{file,text}:null;
      const title = active === "contract" && !customTitle.current ? importedTitle(file.name) : values.title;
      setValues({...values, [active]: text, title});
      setFiles({...files, [active]: file.name});
    } catch (e) {
      setError(e.message);
    } finally {setWorking("");}
  }
  // Один и тот же импорт и проверка несохранённых правок при обоих способах открытия.
  useEffect(() => {
    if (initialFile) importFile(initialFile);
  }, [initialFile]);
  async function submit(event) {
    event.preventDefault();
    setError("");
    if (working || confirm || oversized) return;
    if (next) {
      if (!values[active].trim()) {
        openField(active);
        setError("Вставьте текст или загрузите файл.");
        return;
      }
      openField(missingText || "deal");
      return;
    }
    for (const key of textFields) {
      if (!values[key].trim()) {
        openField(key);
        setError("Заполните поле «" + inputs[key] + "» текстом до 30 000 символов.");
        return;
      }
    }
    const deal = {};
    for (const key in numbers) {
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
      const data = {...values, title: values.title.trim() || Array.from(values.contract.trim().split("\n")[0]).slice(0, 180).join(""), deal};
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
    <form onSubmit={submit} noValidate>
      <fieldset disabled={!!working || !!confirm} className="editor-body">
        {draft && <label className="privacy-toggle">
          <input type="checkbox" checked={manualSave} onChange={event=>setManualSave(event.target.checked)}/>
          Ввод без автосохранения
        </label>}
        <label className="label">Название проверки
          <input value={values.title} maxLength="180" placeholder="Заполнится автоматически"
            onChange={event => {
              customTitle.current = !!event.target.value.trim();
              setValues({...values, title:event.target.value});
            }}/>
        </label>
        {resuming && parent && <label className="consent subtle">
          <input type="checkbox" checked={detached} onChange={event=>{setDetached(event.target.checked);setApproved(null);setError("");}}/>
          Создать отдельную проверку без связи с предыдущей версией
        </label>}
        <div className="tabs editor-tabs">{Object.entries(inputs).map(([key, label]) =>
          <button type="button" key={key} aria-pressed={key === active} aria-label={label} aria-description={filled(key) ? "Заполнено" : "Требуется заполнить"} onClick={() => openField(key)}>
            <span className={filled(key) ? "step ready" : "step"} aria-hidden="true">{filled(key) ? <Check size={14}/> : Object.keys(inputs).indexOf(key)+1}</span>{label}</button>
        )}</div>
        {oversized && <DocumentLimit name={inputs[oversized]}/>}
        {active === "deal" ? <div className="deal-fields">{Object.entries(numbers).map(([key, label]) =>
          <label key={key} className="label">{label}<input ref={node=>{dealFields.current[key]=node;}}
            type="number" inputMode="numeric" step="1" min="1" max={dealLimits[key]}
            aria-invalid={termError===key || invalidDraft===key}
            aria-describedby={termError===key ? "editor-error" : invalidDraft===key && !error ? "draft-term" : undefined}
            value={values.deal[key]} onChange={event => {
              if (termError===key) {setTermError("");setError("");}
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
              if(files.length!==1) return setError("Добавьте один файл.");
              importFile(files[0]);
            }} className="editor-text" aria-label={inputs[active]} key={active} value={values[active]}
            aria-invalid={values[active].length>documentLimit} aria-describedby={active===oversized ? "document-limit" : undefined}
            placeholder={placeholders[active]} onChange={event => {setValues({...values,[active]:event.target.value});setFiles({...files,[active]:""});}}/>
          <div className="flex between wrap">
            <input ref={upload} type="file" accept=".txt,.docx,.pdf" hidden onChange={e=>{importFile(e.target.files?.[0]);e.target.value="";}}/>
            <button type="button" className="text-button" onClick={() => upload.current.click()}><Upload size={16}/>Загрузить файл</button>
            <span className="subtle file-hint">{files[active] || "TXT, DOCX или PDF до 5 МБ"}</span>
            <span className="subtle">{values[active].length.toLocaleString("ru-RU")} / 30 000</span>
          </div>
          {active === "contract" && <p className="subtle">Используйте документы без персональных и конфиденциальных данных.</p>}
        </>}
        {(values.title || textFields.some(key=>values[key].trim())) &&
          <div className="privacy-entry">
            <button type="button" className="text-button" aria-haspopup="dialog" disabled={!!oversized}
              onClick={()=>setRedacting(true)}><ShieldCheck size={16}/>Скрыть данные в тексте</button>
          </div>}
        {active==="deal" && !external && <CounterpartyField value={counterparty} onChange={setCounterparty}/>}
        {(active==="deal" || !missingText) && <IntakeCheck values={values} library={library} openField={openField} mode={mode} model={model}/>}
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
        {error && <p className="message error" role="alert" id="editor-error">{error}</p>}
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
        </> : next ? <>
          <span className="subtle">Шаг {textFields.indexOf(active) + 1} из 4</span>
          <button className="btn primary" disabled={!!working || !!oversized}>{working ? <Busy>{working}</Busy> : <>Далее<ArrowRight/></>}</button>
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
