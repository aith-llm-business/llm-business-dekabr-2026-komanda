import React, {useEffect, useState} from "react";
import {createRoot} from "react-dom/client";
import {LogOut, Moon, Sun, FileText, LibraryBig, House, History, ChartNoAxesColumn} from "lucide-react";
import Insights from "./Insights";
import "@fontsource-variable/inter";
import "./style.css";
import Editor from "./Editor";
import Review from "./Review";
import "./theme.css";
import Auth from "./Auth";
import Account from "./Account";
import {api, bindUser, Brand, Busy, conditions, Dialog, formatDate, methods} from "./common";

import Overview from "./Overview";
import {Search as FindIcon} from "lucide-react";
import WorkspaceTools from "./WorkspaceTools";
import Library from "./Library";
import "./product.css";
import ReviewStart from "./ReviewStart";
import Notifications from "./Notifications";
import Horizon from "./Horizon";
import {startSeason, setSeasonEnabled} from "./season.mjs";
import "./season.css";
import "./workspace.css";

startSeason();

const Assessment = React.lazy(() => import("./Assessment"));
const navigation = [["home","Главная",House],["review","Проверка",FileText],["history","История",History],["library","Библиотека",LibraryBig],["insights","Аналитика",ChartNoAxesColumn]];
const route = () => location.hash.slice(1).split("/");

function Details({report, close}) {
  const [history,setHistory] = useState(false);
  const [events,setEvents] = useState(null);
  const [error,setError] = useState("");
  useEffect(()=>{
    if (history) api("reports/"+report.id+"/activity").then(setEvents).catch(e=>setError(e.message));
  },[history,report.id]);
  return <Dialog title={history ? "История действий" : "Что проверено"} onClose={close}>
    <div className="tabs account-tabs">
      <button aria-pressed={!history} onClick={()=>setHistory(false)}>Условия</button>
      <button aria-pressed={history} onClick={()=>setHistory(true)}>История действий</button>
    </div>
    <div className="modal-body">
    {history ? error ? <p className="message error">{error}</p> : !events ? <Busy>Загружаем историю…</Busy> :
      events.length ? events.map((item,index)=><div className="hint-row" key={index}>
        <strong>{item.action}</strong>
        <small>{item.actor} · {formatDate(item.at)}</small>
      </div>) : <p className="subtle">История пуста.</p> : <>
      <p className="subtle">{formatDate(report.created_at)} · {methods[report.mode]}</p>
      {report.mode==="llm" && report.local_model?.semantic &&
        <p className="subtle">Модель сопоставила пункты и проверила оговорки. Суммы и сроки сверены по правилам.</p>}
      {Object.entries(conditions).map(([key, title]) => <div key={key} className="hint-row">
        <strong>{title}</strong>
        <small>{report.findings.find(item => item.code === key)?.title || "Замечаний нет"}</small>
      </div>)}
      <p className="subtle">Дополнительно сверьте сумму прописью, вид акта и обязательства сторон.</p>
    </>}
    </div>
  </Dialog>;
}

function ThemeButton() {
  const [theme, setTheme] = useState(document.documentElement.dataset.theme || "light");
  const dark = theme === "dark";
  const label = dark ? "Включить светлую тему" : "Включить тёмную тему";
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.documentElement.style.colorScheme = theme;
    document.querySelector('meta[name="theme-color"]').content = dark ? "#0f1725" : "#f2f5fc";
  }, [theme]);
  function toggle() {
    const next = dark ? "light" : "dark";
    setTheme(next);
    try {localStorage.setItem("sverka.theme", next);} catch {}
  }
  return <button className="icon-btn theme-button" onClick={toggle} title={label} aria-label={label}>
    {dark ? <Sun size={20}/> : <Moon size={20}/>}
  </button>;
}

function Workspace({user,onChange,onLogout}) {
  const [locationState, setLocationState] = useState(route);
  const [section, requestedId] = locationState;
  const page = section === "account" || section === "assessment" || navigation.some(([id]) => id === section) ? section : "home";
  const [report,setReport] = useState(null);
  const [original,setOriginal] = useState(null);
  const [model,setModel] = useState(null);
  const [editor,setEditor] = useState(false);
  const [details,setDetails] = useState(false);
  const [draft,setDraft] = useState(null);
  const [drafts,setDrafts] = useState([]);
  const opening = React.useRef(null);
  const beforeLeave = React.useRef(null);
  const lastRoute = React.useRef(location.hash);
  const [refresh,setRefresh] = useState(0);
  function closeEditor() {
    setRefresh(n=>n+1);
    setEditor(false);
  }
  function recordsDeleted() {
    setReport(null);
    setOriginal(null);
    setRefresh(n=>n+1);
  }
  function newReview(initial=null,parent=null) {
    setEditor({initial,parent,initialParty:parent && parent===report?.id ? report.knowledge?.counterparty : ""});
  }
  // Тексты и номер ревизии должны относиться к одному и тому же черновику,
  // даже если при переходе в другую вкладку приложения обновится список.
  const resume = React.useCallback(async(id=null)=>{
    if(id!==null && (typeof id!=="string"||!/^[a-f0-9]{32}$/.test(id))) return;
    opening.current?.abort();
    const request=new AbortController();
    opening.current=request;
    try {
      const row=await api(id?"drafts/"+id:"draft","GET",undefined,request.signal);
      if(request.signal.aborted) return;
      if(!row.inputs) {
        setRefresh(n=>n+1);
        setError("Черновик уже закрыт. Проверьте историю.");
        return;
      }
      setEditor(current=>current||{initial:row.inputs,parent:row.parent_id,resuming:true,openedDraft:row});
    } catch(e){if(!request.signal.aborted) setError(e.message);}
  },[]);
  useEffect(()=>{
    const show=e=>{if(!document.querySelector("dialog[open]")) resume(e.detail);};
    window.addEventListener("sverka-open-draft",show);
    return ()=>{opening.current?.abort();window.removeEventListener("sverka-open-draft",show);};
  },[resume]);
  const [error,setError] = useState("");
  const [loading,setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    let sequence = 0;
    const navigate = async () => {
      const current = ++sequence;
      const target = location.hash;
      // Дожидаемся записи в текущем отчёте до размонтирования редактора.
      const allowed = !beforeLeave.current || await beforeLeave.current();
      if (!active || current !== sequence || location.hash !== target) return;
      if (!allowed) {
        history.replaceState(null, "", location.pathname + location.search + lastRoute.current);
        return;
      }
      lastRoute.current = target;
      setDetails(false);
      setLocationState(route());
      setError("");
      window.scrollTo(0,0);
    };
    window.addEventListener("hashchange", navigate);
    api("status").then(state => setModel(state.model)).catch(e => setError(e.message));
    return () => {active=false;window.removeEventListener("hashchange",navigate);};
  }, []);
  useEffect(()=>{
    const controller = new AbortController();
    Promise.all(["draft","drafts"].map(path=>api(path,"GET",undefined,controller.signal)))
      .then(([slot,items])=>{
        if(controller.signal.aborted) return;
        if(slot.inputs) items.push({id:null,title:slot.inputs.title,parent_id:slot.parent_id,updated_at:slot.updated_at});
        setDrafts(items.sort((a,b)=>b.updated_at.localeCompare(a.updated_at)));
        setDraft(slot);
      }).catch(e=>{if (!controller.signal.aborted) setError(e.message);});
    return ()=>controller.abort();
  },[page,refresh]);
  useEffect(() => {
    document.title = (navigation.find(([id])=>id===page)?.[1] || (page==="account" ? "Личный кабинет" : "Оценка проекта")) + " · Сверка";
    if (page !== "review") return;
    let active = true;
    async function readReport() {
      setLoading(true);
      try {
        const id = requestedId || (await api("reports"))[0]?.id;
        const data = id ? await api("reports/" + id) : null;
        if (active) setReport(data);
      } catch (e) {if (active) {setReport(null);setError(e.message);}}
      finally {if (active) setLoading(false);}
    }
    readReport();
    return () => {active = false;};
  }, [page, requestedId]);
  const open = id => {location.hash = "review/" + id;};
  return <>
    <header className="top"><div className="top-inner">
      <a className="brand" href="#home"><Brand/></a>
      <nav>{navigation.map(([key,label,Icon]) => <a key={key} href={"#" + key + (key === "review" && report ? "/" + report.id : "")}
        aria-current={page === key ? "page" : undefined}><Icon aria-hidden="true" size={17}/>{label}</a>)}</nav>
      <div className="workspace-controls">
        <button className="icon-btn sw-find" aria-label="Поиск по Сверке" title="Поиск по Сверке (Ctrl + K)" onClick={()=>window.dispatchEvent(new Event("sverka-search"))}><FindIcon size={19}/></button>
        <Notifications/>
        <ThemeButton/>
      </div>
      <div className="user-tools">
        <a className="avatar" title={user.name + " · Личный кабинет"} href="#account" aria-label="Личный кабинет"
           aria-current={page === "account" ? "page" : undefined}>
          {user.name.split(/\s+/).slice(0,2).map(p=>Array.from(p)[0]).join("").toUpperCase()}
        </a>
        {page !== "account" && <button className="icon-btn" title="Выйти" aria-label="Выйти"
          onClick={async () => {
            if (!beforeLeave.current || await beforeLeave.current()) onLogout().catch(e=>setError(e.message));
          }}><LogOut size={18}/></button>}
      </div>
    </div></header>
    <WorkspaceTools user={user} begin={()=>newReview()}/>
    <main className={"page-" + page}>
      {error && <div className="message error" role="alert">{error} <button className="text-button" onClick={() => location.reload()}>Повторить</button></div>}
      {page === "account" ? <Account user={user} onChange={onChange} onLogout={onLogout}
        onRecordsDeleted={recordsDeleted}/> :
        page === "history" || page === "home" ? <Overview key={page+requestedId} history={page==="history"} initial={requestedId}
          user={user} onNew={() => newReview()} onFile={file=>setEditor({initialFile:file})} drafts={drafts} resume={resume}/> :
        page === "library" ? <Library requestedId={requestedId}/> :
        page === "insights" ? <Insights user={user}/> :
        page === "assessment" ? <React.Suspense fallback={<Busy>Загружаем результаты…</Busy>}>
          <Assessment onOpen={values=>newReview(values)}/>
        </React.Suspense> :
        loading || model === null ? !error && <div className="empty"><Busy>Открываем проверку…</Busy></div> :
        report ? <Review user={user} key={report.id} beforeLeave={beforeLeave} original={original?.id===report.id?original.file:null} report={report} setReport={setReport} onNew={newReview} detail={() => setDetails(true)}/> :
        <ReviewStart draft={drafts.length?{...drafts[0],inputs:{title:drafts[0].title}}:null}
          resume={()=>resume(drafts[0]?.id)} begin={file => setEditor({initialFile:file})}/>}
    </main>
    {(page === "history" || page === "library") && <Horizon/>}
    {editor !== false && model !== null && <Editor {...editor} draft={editor.openedDraft || draft} model={model}
      onClose={closeEditor} onCreated={(data,file) => {setOriginal(file?{id:data.id,file}:null);closeEditor();setReport(data);open(data.id);}}/>}
    {details && report && page === "review" && <Details report={report} close={() => setDetails(false)}/>}
  </>;
}
function App() {
  const [session,setSession] = useState(null);
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const sequence = React.useRef(0);
  const userRef = React.useRef(null);

  function apply(next,reset = false) {
    sequence.current++;
    const changed = userRef.current && userRef.current !== next.user?.id;
    if (changed || reset) history.replaceState(null, "", location.pathname);
    if (changed && !reset) setNotice("Сеанс завершён. Войдите снова.");
    userRef.current = next.user?.id || null;
    bindUser(userRef.current);
    setSeasonEnabled(next.user?.season_enabled !== false);
    setError("");
    setSession(next);
  }
  function announce() {
    try { localStorage.setItem("sverka.auth-event", crypto.randomUUID()); } catch {}
  }
  function signedIn(user) {
    setNotice("");
    apply({...session,user,first:false},location.hash !== "#assessment");
    announce();
  }
  async function logout() {
    try {await api("auth/logout","POST",{});}
    catch(e){if (e.status !== 401) throw e;}
    setNotice("");
    apply({user:null,first:false,registration_closed:session.registration_closed},true);
    announce();
  }
  useEffect(() => {
    async function refresh() {
      const current = ++sequence.current;
      try {
        const next = await api("auth/session");
        if (sequence.current === current) apply(next);
      } catch(e) {
        if (sequence.current === current) setError(e.message);
      }
    }
    const storage = event => {if (event.key === "sverka.auth-event") refresh();};
    const visible = () => {if (!document.hidden) refresh();};
    const timer = setInterval(visible,60000);
    window.addEventListener("sverka-session",refresh);
    window.addEventListener("storage",storage);
    window.addEventListener("pageshow",refresh);
    document.addEventListener("visibilitychange",visible);
    refresh();
    return () => {
      clearInterval(timer);
      window.removeEventListener("sverka-session",refresh);
      window.removeEventListener("storage",storage);
      window.removeEventListener("pageshow",refresh);
      document.removeEventListener("visibilitychange",visible);
    };
  },[]);
  if (!session) return <div className="empty">{error ?
    <><p role="alert">{error}</p><button className="text-button" onClick={()=>location.reload()}>Повторить</button></> :
    <Busy>Открываем Сверку…</Busy>}</div>;
  if (!session.user) return <Auth key={String(session.first)+String(session.registration_closed)} first={session.first} closed={session.registration_closed} notice={notice}
    onAuth={signedIn} theme={<ThemeButton/>}/>;
  return <Workspace key={session.user.id} user={session.user}
    onChange={user=>{apply({...session,user,first:false});announce();}} onLogout={logout}/>;
}

createRoot(document.getElementById("root")).render(<App/>);
