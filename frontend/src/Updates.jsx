import React, {useEffect, useRef, useState} from "react";
import {ArrowUpRight, CircleCheck, Download, RefreshCw, ShieldCheck} from "lucide-react";
import {api, Busy, requestApi} from "./common";
import "./updates.css";

const formatSize=bytes=>(bytes/1048576).toLocaleString("ru-RU",{maximumFractionDigits:1})+" МБ";
const localInfo=info=>info && ({current:info.current,system:info.system,page:info.page});

export default function Updates(){
  const [info,setInfo]=useState(null);
  const [busy,setBusy]=useState("");
  const [error,setError]=useState("");
  const [saved,setSaved]=useState(false);
  const controller=useRef();
  useEffect(()=>{
    const request=new AbortController();
    controller.current=request;
    api("updates","GET",undefined,request.signal).then(value=>{
      if(!request.signal.aborted) setInfo(value);
    }).catch(e=>{
      if(!request.signal.aborted) setError(e.message);
    });
    return ()=>controller.current?.abort();
  },[]);
  async function perform(action){
    if(busy) return;
    controller.current?.abort();
    const request=controller.current=new AbortController();
    setBusy(action);setError("");setSaved(false);
    try {
      if(action==="check"){
        setInfo(localInfo);
        const current=await api("updates/check","POST",{},request.signal);
        if(!request.signal.aborted) setInfo(current);
        return;
      }
      const response=await requestApi("updates/download",{
        method:"POST", headers:{"Content-Type":"application/json"}, signal:request.signal,
        body:JSON.stringify({version:info.latest,sha256:info.asset.sha256})
      });
      if(!response.ok){
        const detail=await response.json().catch(()=>null);
        throw new Error(detail?.error || "Не удалось загрузить обновление. Повторите проверку.");
      }
      const file=await response.blob();
      if(request.signal.aborted) return;
      if(file.size!==info.asset.size) throw new Error("Получен неполный файл. Повторите загрузку.");
      const link=document.createElement("a");
      link.href=URL.createObjectURL(file);
      link.download=info.asset.name;
      link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),60000);
      setSaved(true);
    } catch(e) {
      if(!request.signal.aborted){
        setInfo(localInfo);
        setError(e instanceof TypeError ? "Сервер недоступен. Повторите проверку позже." : e.message);
      }
    } finally {if(!request.signal.aborted) setBusy("");}
  }
  const platform=info?.system || "";
  const windows=platform.startsWith("Windows");
  return <div className="update-area">
    <div className="update-title">
      <div><h2>Обновления Сверки</h2>
      {info && <p>Версия {info.current} · {platform}</p>}</div>
      <button className="btn" disabled={!!busy} onClick={()=>perform("check")}>
        {busy==="check"?<Busy>Проверяем…</Busy>:<><RefreshCw size={17}/>Проверить обновления</>}
      </button>
    </div>
    <p className="subtle">Сверка обращается к GitHub только по вашему запросу. Содержимое договоров и данные аккаунта не передаются.</p>
    {error && <p className="message error" role="alert">{error}</p>}
    {info?.latest && !error && !info.available &&
      <div className="up-current" role="status"><CircleCheck size={19}/>У вас актуальная версия</div>}
    {info?.available && <section className="release-box">
      <h3>Доступна версия {info.latest}</h3>
      {info.asset ? <>
        <p>{info.asset.name} · {formatSize(info.asset.size)}</p>
        <div className="flex wrap">
          <button className="btn primary" disabled={!!busy} onClick={()=>perform("download")}>
            {busy==="download" ? <Busy>Загружаем и проверяем файл…</Busy> : <><Download size={17}/>Скачать обновление</>}
          </button>
        </div>
        {saved && <p className="up-current" role="status"><ShieldCheck size={19}/>Контрольная сумма совпала. Проверьте загрузки браузера.</p>}
        <details><summary>Контрольная сумма SHA-256</summary><code>{info.asset.sha256}</code></details>
      </> : <p>Для вашей платформы пока нет файла с подтверждённой контрольной суммой.</p>}
    </section>}
    <h3>Как обновиться</h3>
    <ol>
      <li>Сохраните изменения и убедитесь, что есть свежая резервная копия. Администратор управляет копиями в разделе «Хранение данных».</li>
      <li>{windows ? "После загрузки выберите «Завершить работу» у значка Сверки в области уведомлений Windows. Закрытия вкладки недостаточно." : "После загрузки завершите работу Сверки и закройте окно запуска."}</li>
      <li>{windows ? "Запустите скачанный EXE и выберите обновление в прежней папке. Удалять программу не нужно." :
        platform.startsWith("macOS") ? "Откройте DMG и замените Сверку в папке «Программы»." :
        platform.startsWith("Linux") ? "Замените AppImage и разрешите запуск нового файла в его свойствах." :
        "Откройте инструкцию для вашей системы в описании выпуска."}</li>
    </ol>
    <LawUpdate/>
    {info && <a className="text-button" href={info.page} target="_blank" rel="noreferrer">Выпуск на GitHub <ArrowUpRight size={17}/></a>}
  </div>;
}


function LawUpdate(){
  const [data,setData]=useState(null);
  const [state,setState]=useState("");
  useEffect(()=>{
    const controller=new AbortController();
    api("legal","GET",undefined,controller.signal).then(setData).catch(()=>{});
    return ()=>controller.abort();
  },[]);
  if(!data) return null;
  async function check(){
    setState("checking");
    try {
      const result=await api("legal/update","POST",{});
      setData(d=>({...d,edition:result.edition}));
      setState(result.changed?"Новая подборка установлена. Прежние отчёты сохранены.":"Новой подборки в выпуске нет.");
    } catch(e) {setState(e.message);}
  }
  return <section className="release-box">
    <h3>Правовые подсказки РФ</h3>
    <p>Подборка от {data.edition.split("-").reverse().join(".")} · {data.size} правил</p>
    <p className="subtle">Обновляются выдержки и рекомендации в новых отчётах. Для изменения алгоритмов установите новую версию приложения.</p>
    {data.admin ? <button className="btn" disabled={state==="checking"} onClick={check}>
      {state==="checking"?<Busy>Проверяем…</Busy>:"Обновить подборку с GitHub"}</button>:<p>Обновить подборку может администратор.</p>}
    {state && state!=="checking" && <p role="status">{state}</p>}
  </section>;
}
