import React, {useEffect, useRef, useState} from "react";
import {ArrowRight, ChevronDown, ChevronUp, FilePenLine} from "lucide-react";
import {api, formatDate} from "./common";
import {currentDraftError, matchesDraft, waitForDraft} from "./intake.mjs";
import "./drafts.css";

export function DraftList({items,resume}) {
  const [expanded,setExpanded]=useState(false);
  if (!items.length) return null;
  const more=items.length>3;
  return <section className="panel draft-stack" aria-label="Черновики">
    <div className="draft-heading">
      <h2>Черновики <span className="count">{items.length}</span></h2>
      {more && <button className="text-button" aria-expanded={expanded} onClick={()=>setExpanded(!expanded)}>
        {expanded?<><ChevronUp size={15}/>Свернуть</>:<><ChevronDown size={15}/>Показать все</>}
      </button>}
    </div>
    {(more&&!expanded?items.slice(0,3):items).map(row=>
      <div key={row.id||"primary"} className="draft-summary">
        <FilePenLine aria-hidden="true"/>
        <div><strong>{row.title?.trim() || "Без названия"}</strong>
          <p className="subtle">{row.parent_id?"Новая версия":"Черновик"} · {formatDate(row.updated_at)}</p></div>
        <button className="btn" onClick={()=>resume(row.id)}>Продолжить<ArrowRight/></button>
      </div>
    )}
  </section>;
}

// Отправляем только поля проверки. Файлы, состояние переключателей и разрешение
// на внешний запрос остаются за пределами сохраняемого объекта.
export function useDraftEditor({draft,resuming,original,values,parent,related,paused,canSave}) {
  const initialSlot=useRef(draft);
  const [saved,setSaved]=useState(resuming?draft:null);
  const [saving,setSaving]=useState(false);
  const [failed,setFailed]=useState(null);
  const failure=currentDraftError(failed,values,related);
  const active=useRef(resuming?draft:null);
  const request=useRef(null);
  const mounted=useRef(true);
  const firstEdit=useRef(null);
  const changed=!!failure||!matchesDraft(saved||{inputs:original,parent_id:parent??null},values,related);

  useEffect(()=>{
    // Если редактор открыли до окончания запроса списка.
    if (!initialSlot.current&&draft) initialSlot.current=draft;
  },[draft]);
  useEffect(()=>{
    mounted.current=true;
    return ()=>{mounted.current=false;};
  },[]);

  async function persist({copy=false,replace=false,remove=false,linkOnly=false}={}) {
    if(request.current) await settled();
    const row=active.current;
    const slot=initialSlot.current;
    if(remove){
      if(!row) throw Error("Нет черновика для удаления.");
      return api(row.id?"drafts/"+row.id:"draft","DELETE",{revision:row.revision});
    }
    // Пока шло автосохранение, сотрудник мог вернуть прежнее значение.
    // Решаем, нужна ли запись, только после ответа на предыдущий запрос.
    const inputs=linkOnly?row.inputs:values;
    if(!copy&&!failure&&row&&matchesDraft(row,inputs,related)) return row;
    const body={inputs,parent_id:related??null};
    const create=copy||(!row&&!replace&&slot?.inputs);
    const target=row||slot;
    const task=async()=>{
      if(create||!target) return api("drafts","POST",body);
      try {
        return await api(target.id?"drafts/"+target.id:"draft","PUT",{...body,revision:target.revision});
      } catch(error) {
        // В двух вкладках одновременно начали разные договоры при пустой полке.
        // Вторая форма получает отдельный идентификатор, первую не перезаписываем.
        if(mounted.current&&error.status===409&&!row&&!slot.inputs&&!replace) return api("drafts","POST",body);
        throw error;
      }
    };
    setSaving(true);
    firstEdit.current=null;
    try {
      request.current={promise:task(),values,related};
      const result=await request.current.promise;
      active.current=result;
      setSaved(result);
      setFailed(null);
      return result;
    } catch(error) {
      setFailed({error,values,related});
      throw error;
    } finally {
      request.current=null;
      setSaving(false);
    }
  }

  useEffect(()=>{
    if(!changed) firstEdit.current=null;
    if(!draft||!canSave||!changed||paused||saving||failure) return;
    if(firstEdit.current===null) firstEdit.current=performance.now();
    const timeout=Math.min(2100,Math.max(0,12000-(performance.now()-firstEdit.current)));
    const timer=setTimeout(()=>persist().catch(()=>{}),timeout);
    return ()=>clearTimeout(timer);
  },[draft,values,related,canSave,changed,paused,saving,failure]);

  async function settled(){
    if(request.current) await waitForDraft(request.current,values,related);
    if(!mounted.current) throw Error("Редактор закрыт.");
    return active.current;
  }
  async function beforeSubmit(){
    const row=await settled();
    // При быстром возврате к предыдущей версии автосохранение ещё не успело
    // обновить связь. Даже в ручном режиме в черновик не попадёт новый текст.
    if(row&&related&&row.parent_id!==related) return persist({linkOnly:true});
    return row;
  }
  return {saved,changed,saving,failure,persist,beforeSubmit,existing:initialSlot.current?.inputs};
}
