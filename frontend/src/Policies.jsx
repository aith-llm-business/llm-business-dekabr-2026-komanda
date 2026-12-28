import React, {useEffect, useState} from "react";
import {CalendarDays, ChevronDown, History, ListChecks, Pencil, ShieldCheck} from "lucide-react";
import {api, Busy, Dialog, formatDate, UnsavedChanges, useUnsavedChanges} from "./common";
import "./policies.css";

const stateLabels={active:"Действует",planned:"Запланировано",archived:"Архив"};
export function localDay(){
  const now=new Date();
  return new Date(now.valueOf()-now.getTimezoneOffset()*60000).toISOString().slice(0,10);
}
export const displayDay=day=>day.split("-").reverse().join(".");

function useCatalog(path){
  const [values,setValues]=useState(null);
  const [error,setError]=useState("");
  useEffect(()=>{
    const controller=new AbortController();
    api(path,"GET",undefined,controller.signal).then(result=>{
      if(!controller.signal.aborted) setValues(result);
    }).catch(e=>{if(!controller.signal.aborted)setError(e.message);});
    return ()=>controller.abort();
  },[path]);
  return [values,setValues,error];
}

function Stamp({item}){
  return <div className="edition-stamp">
    <strong>Редакция {item.revision}</strong>
    <span className={"edition-state "+item.state}>{stateLabels[item.state]}</span>
    <time dateTime={item.effective}><CalendarDays size={15}/>с {displayDay(item.effective)}</time>
  </div>;
}

export function Editions({item,onClose,onEdit}){
  const [versions,,error]=useCatalog("library/"+item.id+"/editions");
  return <Dialog wide title="Редакции документа" onClose={onClose}>
    <div className="modal-body editions">
      {error?<p role="alert" className="message error">{error}</p>:!versions?<Busy>Открываем редакции…</Busy>:
        versions.map(version=><details key={version.revision} className="edition-entry" open={version.state==="active"}>
          <summary><Stamp item={version}/><ChevronDown size={17}/></summary>
          <div className="edition-detail">
            <h3>{version.title}</h3>
            <p className="subtle">Сохранено {formatDate(version.created_at)}</p>
            <div className="library-text">{version.text}</div>
            <button className="text-button" onClick={()=>onEdit({...item,...version,latest:versions[0].revision,
              scheduled:versions[0].state==="planned"?versions[0].effective:null})}>
              <Pencil size={16}/>Создать на основе этой редакции
            </button>
          </div>
        </details>)}
    </div>
  </Dialog>;
}

function Summary({data,version}){
  if(!version.enabled) return <p className="subtle">Дополнительные требования отключены для новых проверок.</p>;
  const selected=data.topics.filter(t=>version.required.includes(t.key));
  return <>
    <dl className="policy-summary">{data.limits.filter(m=>Object.hasOwn(version.limits,m.key)).map(m=>
      <div key={m.key}><dt>{m.title}</dt><dd>{version.limits[m.key].toLocaleString("ru-RU")} {m.unit}</dd></div>)}</dl>
    {!!selected.length && <div>
      <p className="subtle">Обязательные темы</p>
      <div className="policy-tags">{selected.map(t=><span key={t.key}>{t.title}</span>)}</div>
    </div>}
  </>;
}

function RuleEditor({data,base,onSave,onClose}){
  const initial=base || {enabled:true,limits:{},required:[]};
  const [limits,setLimits]=useState(initial.limits);
  const [required,setRequired]=useState(initial.required);
  const [enabled,setEnabled]=useState(initial.enabled);
  const [effective,setEffective]=useState(data.today);
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const [closing,setClosing]=useState(false);
  const latest=data.versions[0];
  const changed=limits!==initial.limits&&!!(Object.keys(limits).length||base)||
    required!==initial.required&&!!(required.length||base)||enabled!==initial.enabled||effective!==data.today;
  useUnsavedChanges(changed);
  const canSave=!!effective && (!enabled||!!(Object.keys(limits).length||required.length));
  const exit=()=>changed?setClosing(true):onClose();

  async function save(){
    if(!canSave||busy)return;
    setBusy(true);
    setClosing(false);
    setError("");
    try{
      const payload={enabled,effective,limits,required,revision:latest?.revision||0};
      onSave(await api("policies","POST",payload));
    } catch(e){setError(e.message);}
    finally{setBusy(false);}
  }
  return <><Dialog wide title="Настроить правила компании" onClose={exit} busy={busy}>
    <form onSubmit={e=>{e.preventDefault();save();}}>
      <fieldset className="modal-body policy-form" disabled={busy}>
        <div className="edition-controls">
          <label className="policy-toggle">
            <input type="checkbox" checked={enabled} onChange={e=>setEnabled(e.target.checked)}/>
            Применять к моим новым проверкам
          </label>
          <label className="label">Действует с
            <input type="date" min={data.today} required value={effective} onChange={e=>setEffective(e.target.value)}/>
          </label>
        </div>
        {latest?.state==="planned" && <p className="subtle">Уже есть редакция на {displayDay(latest.effective)}. Новая заменит её с выбранной даты, если она наступит не позже запланированной.</p>}
        {enabled ? <>
          <div><h3>Ограничения</h3><p className="subtle">Оставьте поле пустым, если ограничение не требуется.</p></div>
          <div className="policy-grid">{data.limits.map(m=><label key={m.key} className="label">{m.title}, {m.unit}
            <input type="number" step="1" min={m.low} max={m.high} value={limits[m.key]??""}
              placeholder="Не задано" onChange={e=>{
                const next={...limits};
                if(e.target.value==="")delete next[m.key];
                else next[m.key]=e.target.valueAsNumber;
                setLimits(next);
              }}/>
          </label>)}</div>
          <div><h3>Обязательные темы</h3><p className="subtle">Если тема не найдена, в отчёте появится вопрос для уточнения. Проверьте смысл пункта самостоятельно.</p></div>
          <div className="policy-choices">
            {data.topics.map(t=><label className="policy-toggle" key={t.key}>
              <input type="checkbox" checked={required.includes(t.key)}
                onChange={e=>setRequired(e.target.checked?[...required,t.key]:required.filter(k=>k!==t.key))}/>
              {t.title}
            </label>)}
          </div>
        </>:<p>С выбранной даты дополнительные требования не будут применяться. Прежние отчёты сохранятся.</p>}
        {error&&<p role="alert" className="message error">{error}</p>}
      </fieldset>
      <div className="dialog-foot flex end wrap">
        <button type="button" className="btn" disabled={busy} onClick={exit}>Отмена</button>
        <button className="btn primary" disabled={!canSave||busy}>{busy?<Busy/>:"Сохранить правила"}</button>
      </div>
    </form>
  </Dialog>
  {closing&&<UnsavedChanges resume={()=>setClosing(false)} discard={onClose} save={canSave?save:null} saveLabel="Сохранить правила"/>}
  </>;
}

export default function Policies(){
  const [data,setData,error]=useCatalog("policies");
  const [editor,setEditor]=useState(false);
  if(error)return <p role="alert" className="message error">{error}</p>;
  if(!data)return <Busy>Загружаем требования…</Busy>;
  const active=data.versions.find(x=>x.state==="active");
  const archive=data.versions.filter(x=>x.state!=="active");
  return <div className="policy-page">
    <section className="panel policy-main">
      <div className="policy-title">
        <div className="policy-symbol"><ShieldCheck size={26}/></div>
        <div><h2>Правила компании</h2><p className="subtle">Дополнительные требования для ваших проверок</p></div>
        <button className="btn primary" onClick={()=>setEditor({base:data.versions[0]})}>
          {active?<Pencil/>:<ListChecks/>}{data.versions.length?"Новая редакция":"Настроить правила"}
        </button>
      </div>
      {active?<><Stamp item={active}/><Summary version={active} data={data}/></>:
        <p className="subtle">Ограничьте стоимость, срок оплаты или аванс. Укажите, какие условия должны быть в договоре.</p>}
    </section>
    {!!archive.length && <section className="editions">
      <h3 className="flex"><History size={18}/>Другие редакции</h3>
      {archive.map(v=><details key={v.revision} className="edition-entry panel" open={v.state==="planned"}>
        <summary><Stamp item={v}/><ChevronDown size={17}/></summary>
        <div className="edition-detail">
          <Summary version={v} data={data}/>
          <button className="text-button" onClick={()=>setEditor({base:v})}>Создать на основе этой редакции</button>
        </div>
      </details>)}
    </section>}
    {editor&&<RuleEditor data={data} base={editor.base} onClose={()=>setEditor(false)}
      onSave={value=>{setData(value);setEditor(false);}}/>}
  </div>;
}
