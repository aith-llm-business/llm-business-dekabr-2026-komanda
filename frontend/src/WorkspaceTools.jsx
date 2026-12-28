import React, {useEffect, useRef, useState} from "react";
import {Search, FileText, BookOpen, PencilLine, Plus} from "lucide-react";
import {api,Busy,Dialog} from "./common";
import "./tools.css";

const clean=value=>value.trim().toLowerCase().replaceAll("ё","е");

export default function WorkspaceTools({begin}) {
  const [open,setOpen]=useState(false);
  const [items,setItems]=useState(null);
  const [query,setQuery]=useState("");
  const [cursor,setCursor]=useState(0);
  const [error,setError]=useState("");
  const field=useRef(null);
  useEffect(()=>{
    function key(e) {
      if(e.altKey||e.shiftKey||!(e.ctrlKey||e.metaKey)||e.code!=="KeyK")return;
      if(document.querySelector("dialog[open]")&&!open)return;
      e.preventDefault();setOpen(!open);
    }
    const show=()=>setOpen(true);
    window.addEventListener("keydown",key);
    window.addEventListener("sverka-search",show);
    return ()=>{window.removeEventListener("keydown",key);window.removeEventListener("sverka-search",show);};
  },[open]);
  useEffect(()=>{
    if(!open)return;
    const controller=new AbortController();
    setQuery("");setCursor(0);setError("");setItems(null);
    field.current?.focus();
    Promise.all(["reports","draft","drafts","library"].map(url=>api(url,"GET",undefined,controller.signal)))
    .then(([reports,slot,drafts,library])=>{
      if(controller.signal.aborted)return;
      if(slot.inputs) drafts.unshift({id:null,title:slot.inputs.title});
      setItems([
        ...drafts.map(d=>({icon:PencilLine,kind:"Черновик",title:d.title||"Без названия",draft:d.id})),
        ...reports.map(r=>({icon:FileText,kind:"Версия "+r.version,title:r.title,href:"#review/"+r.id})),
        ...library.map(d=>({icon:BookOpen,kind:d.kind==="template"?"Шаблон":"Регламент",title:d.title,doc:d.id})),
      ]);
    }).catch(e=>{if(!controller.signal.aborted)setError(e.message);});
    return ()=>controller.abort();
  },[open]);
  const list=items?[{icon:Plus,title:"Новая проверка",kind:"Действие",create:true},...items]
    .filter(r=>clean(r.kind+" "+r.title).includes(clean(query))).slice(0,40):[];
  function choose(row) {
    if(!row)return;
    setOpen(false);
    if(row.href)location.hash=row.href;
    else if(row.doc)location.hash="library/"+row.doc;
    else if(row.create)begin();
    else requestAnimationFrame(()=>window.dispatchEvent(new CustomEvent("sverka-open-draft",{detail:row.draft})));
  }
  if(!open)return null;
  return <Dialog title="Поиск по Сверке" onClose={()=>setOpen(false)}>
    <div className="modal-body sw-palette">
      <label><Search size={18}/><input ref={field} autoFocus aria-label="Поиск по названию" placeholder="Договор, черновик или документ" value={query} onChange={e=>{setQuery(e.target.value);setCursor(0);}}
        onKeyDown={e=>{
          if(e.key==="Enter"){e.preventDefault();choose(list[cursor]);}
          if(["ArrowDown","ArrowUp"].includes(e.key)&&list.length){
            e.preventDefault();
            const next=(cursor+(e.key==="ArrowDown"?1:-1)+list.length)%list.length;
            setCursor(next);document.getElementById("sw-match-"+next)?.scrollIntoView({block:"nearest"});
          }
        }}/></label>
      {error?<p role="alert">{error}</p>:!items?<Busy>Открываем список…</Busy>:!list.length?<p>Совпадений нет</p>:
        list.map((r,i)=><button id={"sw-match-"+i} key={i} className={cursor===i?"picked":""} onClick={()=>choose(r)}>
          <r.icon size={16}/><span>{r.title}</span><small>{r.kind}</small>
        </button>)}
    </div>
  </Dialog>;
}
