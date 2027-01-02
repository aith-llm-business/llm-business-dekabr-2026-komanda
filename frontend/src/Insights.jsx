import React, {useEffect, useState} from "react";
import {ArrowRight, BarChart3, CheckCheck, Clock3, Download, Files, RefreshCw, RotateCcw} from "lucide-react";
import {api, Busy, Dialog, formatDate, methods} from "./common";
import "./insights.css";

const categories = {
  false_positive:"Ложное срабатывание", wrong_risk:"Неверный уровень риска",
  misread:"Неверное толкование условия", exception:"Согласованное исключение",
  wrong_edit:"Некорректная правка", other:"Другая причина",
};

export function feedbackLabel(value) {
  return Object.hasOwn(categories,value) ? categories[value] : "Без категории";
}

export function FeedbackSelect({value, onChange}) {
  return <label className="label">Категория
    <select value={value} onChange={event=>onChange(event.target.value)}>
      {Object.entries(categories).map(([code,text])=><option key={code} value={code}>{text}</option>)}
    </select>
  </label>;
}

const digits = new Intl.NumberFormat("ru-RU",{maximumFractionDigits:2});
const count = n=>digits.format(n);
const share = (n,total)=>total ? digits.format(n / total * 100)+" %" : "—";

function elapsed(ms) {
  if (ms==null) return "—";
  if (ms===0) return "0 с";
  if (ms<1) return "< 1 мс";
  if (ms<1000) return count(ms)+" мс";
  if (ms<60_000) return count(ms/1000)+" с";
  const minutes=Math.floor(ms/60_000);
  if (minutes<60) return minutes+" мин "+Math.floor(ms/1000%60)+" с";
  if (minutes<1440) return Math.floor(minutes/60)+" ч "+minutes%60+" мин";
  return Math.floor(minutes/1440)+" дн. "+Math.floor(minutes/60%24)+" ч";
}

function Metric({icon: Icon, label, value, hint}) {
  return <div className="panel insight-metric">
    <div><Icon size={18} aria-hidden="true"/>{label}</div>
    <strong>{value}</strong>
    <small>{hint}</small>
  </div>;
}

function Summary({data}) {
  const {cases,count:total,decision,calculation}=data;
  const completed=cases.forward+cases.returned;
  return <div className="insight-metrics">
    <Metric icon={Files} label="Проверки" value={count(total)}
      hint={"На рассмотрении · "+count(cases.pending)}/>
    <Metric icon={CheckCheck} label="С решением" value={count(completed)}
      hint={"Переданы дальше · "+count(cases.forward)}/>
    <Metric icon={RotateCcw} label="На доработку" value={share(cases.returned,completed)}
      hint={completed ? count(cases.returned)+" из "+count(completed)+" решений" : "Решений пока нет"}/>
    <Metric icon={Clock3} label="До решения" value={elapsed(decision.p50)}
      hint={decision.n ? "Медиана · замеров "+count(decision.n) : "Нет отметок о времени решения"}/>
    <Metric icon={BarChart3} label="Расчёт отчёта" value={elapsed(calculation.p50)}
      hint={calculation.n ? "Медиана · замеров "+count(calculation.n) : "Нет замеров времени"}/>
  </div>;
}

function Bars({title, items, hint, empty}) {
  const max=Math.max(1,...items.map(x=>x.count));
  return <section className="panel insight-card">
    <h2>{title}</h2>
    <p>{items.length ? hint : empty}</p>
    <ul className="insight-bars">{items.map(row=>
      <li key={row.label}>
        <span>{row.label}</span><strong>{count(row.count)}</strong>
        <progress value={row.count} max={max} aria-hidden="true"/>
      </li>)}
    </ul>
  </section>;
}

function TimeRow({label,stats,count:n}) {
  return <tr>
    <th scope="row">{label}</th>
    <td>{count(stats.n)}{stats.n!==n && " / "+count(n)}</td>
    <td>{elapsed(stats.mean)}</td><td>{elapsed(stats.p50)}</td><td>{elapsed(stats.p95)}</td>
  </tr>;
}

function Timings({data}) {
  const {cases,routes,decision,approval,modes,automatic}=data;
  const fallback=modes.find(x=>x.mode==="fallback")?.count || 0;
  return <section className="panel insight-card">
    <h2>Время обработки</h2>
    <p>Первые строки показывают расчёт отчёта по способу проверки. Ниже учтено ожидание сотрудников.</p>
    <div className="insight-scroll" tabIndex={0} role="region" aria-label="Длительность обработки">
      <table>
        <thead><tr><th>Измерение</th><th>Замеры</th><th>Среднее</th><th>Медиана</th><th>p95</th></tr></thead>
        <tbody>{modes.map(({mode,duration,count:n})=><TimeRow key={mode}
          label={mode==="fallback" ? "Сбой ИИ, переход на правила" : methods[mode] || (mode==="auto" ? "Автоматически" : "Другой способ")}
          stats={duration} count={n}/>)}</tbody>
        <tbody className="insight-totals">
          <TimeRow label="Согласование по маршруту" stats={approval} count={routes.approved+routes.returned}/>
          <TimeRow label="От отчёта до решения" stats={decision} count={cases.forward+cases.returned}/>
        </tbody>
      </table>
    </div>
    <p className={fallback ? "insight-warning" : ""}>Переходов на правила после сбоя ИИ · {count(fallback)}. Учтены только сохранённые проверки.</p>
    {automatic.total>0 && <div className="insight-auto">
      <strong>Автоматический режим · {automatic.total}</strong>
      <p>Хватило правил · {automatic.rules} &nbsp; С ИИ · {automatic.local} &nbsp; Блокировки · {automatic.blocked} &nbsp; Сбои · {automatic.fallback}</p>
      {automatic.local>0 && <p>ИИ изменил выводы в {automatic.changed} из {automatic.local} успешных разборов. Изменения требуют проверки сотрудником.</p>}
    </div>}
  </section>;
}

function Stages({data}) {
  const {routes,stages}=data;
  const longest=stages.filter(s=>s.longest_open!=null).sort((a,b)=>b.longest_open-a.longest_open)[0];
  const overdue=stages.reduce((n,s)=>n+s.overdue,0);
  return <section className="panel insight-card">
    <h2>Этапы согласования</h2>
    <p>В работе · {routes.active} &nbsp; Согласовано · {routes.approved} &nbsp; Возвращено · {routes.returned} &nbsp; Отменено · {routes.cancelled}</p>
    {stages.length ? <>
      {longest && <div className="insight-queue">
        <Clock3 size={17} aria-hidden="true"/>
        <span>Дольше всего ждут решения на этапе {longest.position} · {elapsed(longest.longest_open)}</span>
        {overdue>0 && <strong>Просрочено · {overdue}</strong>}
      </div>}
      <div className="insight-scroll" role="region" tabIndex={0} aria-label="Сроки и очередь по этапам">
        <table>
          <thead><tr><th>Этап</th><th>В работе</th><th>Просрочено</th><th>Решения</th><th>Возвраты</th><th>Медиана</th></tr></thead>
          <tbody>{stages.map(stage=><tr key={stage.position}>
            <th scope="row">Этап {stage.position}</th>
            <td>{stage.active}</td>
            <td className={stage.overdue ? "insight-warning" : ""}>{stage.overdue}</td>
            <td>{stage.approved+stage.returned}</td>
            <td>{stage.returned}</td><td>{elapsed(stage.duration.p50)}</td>
          </tr>)}</tbody>
        </table>
      </div>
      <p>Этапы сгруппированы по порядку прохождения. В медиану входят только этапы с решением и обеими отметками времени.</p>
    </> : <p>Здесь появится очередь, когда вы запустите маршрут согласования.</p>}
  </section>;
}

function reference(row) {
  return {report_id:row.report_id,revision:row.revision,code:row.code};
}

function VerifyExample({row,close}) {
  const [detail,setDetail] = useState(null);
  const [choice,setChoice] = useState("");
  const [confirmed,setConfirmed] = useState(false);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [example,setExample] = useState(null);
  useEffect(()=>{
    const controller=new AbortController();
    api("insights/review","POST",reference(row),controller.signal).then(setDetail)
      .catch(e=>{if (!controller.signal.aborted) setError(e.message);});
    return ()=>controller.abort();
  },[row]);
  async function prepare(event) {
    event.preventDefault();
    if (!confirmed || !choice || busy) return;
    setError("");
    setBusy(true);
    try {
      setExample(await api("insights/example","POST",{...reference(row),confirmed,outcome:choice}));
    } catch (e) {setError(e.message);}
    finally {setBusy(false);}
  }
  function download() {
    const blob=new Blob([JSON.stringify(example,null,2)],{type:"application/json;charset=utf-8"});
    const link=document.createElement("a");
    link.href=URL.createObjectURL(blob);
    link.download="sverka-feedback.json";
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),30000);
  }
  return <Dialog title={example ? "Обезличенный пример" : "Разбор отклонения"} busy={busy} onClose={close}>
    {example ? <>
      <div className="modal-body">
        <p>В файл войдут только эти признаки. Сохраните его для разбора ошибки.</p>
        <dl className="insight-example">
          {Object.entries(example).map(([key,value])=><div key={key}>
            <dt>{key.replaceAll("_"," ")}</dt><dd>{value}</dd>
          </div>)}
        </dl>
      </div>
      <div className="dialog-foot flex end wrap">
        <button className="btn" onClick={close}>Готово</button>
        <button className="btn primary" onClick={download}><Download/>Скачать JSON</button>
      </div>
    </> : <form onSubmit={prepare}>
      <div className="modal-body insight-verify">
        {!detail && !error && <Busy>Загружаем основание…</Busy>}
        {detail && <>
          <div><strong>{row.topic}</strong><p>{detail.reason}</p></div>
          <div><strong>Договор</strong><p>{detail.quote || "Пункт не найден"}</p></div>
          <div><strong>{detail.source}</strong><p>{detail.source_quote || "Условия не указаны"}</p></div>
          <div><strong>{feedbackLabel(row.reason)}</strong><p>{detail.note}</p></div>
          <label className="label">Ожидаемое поведение
            <select required disabled={busy} value={choice} onChange={event=>{setChoice(event.target.value); setConfirmed(false);}}>
              <option value="">Выберите результат</option>
              {Object.entries(detail.options).map(([k,v])=><option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          <label className="insight-check"><input type="checkbox" checked={confirmed} required disabled={!choice || busy}
            onChange={event=>setConfirmed(event.target.checked)}/>Я сверил замечание с источником и подтверждаю выбранный результат</label>
          <p className="subtle">В пример попадут только категории. Тексты и реквизиты остаются в отчёте. Правила проверки и модель не изменятся.</p>
        </>}
        {error && <p className="message error" role="alert">{error}</p>}
      </div>
      <div className="dialog-foot flex end wrap">
        <button type="button" className="btn" disabled={busy} onClick={close}>Закрыть окно</button>
        <button className="btn primary" disabled={!confirmed || !choice || busy}>Подготовить пример</button>
      </div>
    </form>}
  </Dialog>;
}

function FeedbackReview({items}) {
  const [limit,setLimit]=useState(5);
  const [selected,setSelected]=useState(null);
  return <section className="panel insight-card">
    <h2>Разбор отклонений</h2>
    <p>Проверьте основания в своих отчётах. После сверки можно сохранить обезличенный пример для улучшения проверки.</p>
    {items.slice(0,limit).map(row=><div key={row.report_id+"/"+row.code} className="insight-review">
      <div><strong>{row.topic}</strong><p>{feedbackLabel(row.reason)} · {formatDate(row.created_at)}</p></div>
      <a className="text-button" href={"#review/"+row.report_id}>К отчёту</a>
      <button className="btn small" onClick={()=>setSelected(row)}>Разобрать <ArrowRight/></button>
    </div>)}
    {items.length>limit && <button className="text-button" onClick={()=>setLimit(n=>n+10)}>Ещё отклонения · {items.length-limit}</button>}
    {selected && <VerifyExample row={selected} close={()=>setSelected(null)}/>}
  </section>;
}

function Analytics({data}) {
  const {findings,cases}=data;
  const reviewed=findings.accepted+findings.dismissed;
  return <>
    <Summary data={data}/>
    {data.sources && <section className="panel insight-overview">
      <h2>Состав проверок</h2>
      <span>Только договор <b>{data.sources.single}</b></span>
      <span>Часть материалов <b>{data.sources.partial}</b></span>
      <span>Полный комплект <b>{data.sources.full}</b></span>
      <span>Из них с правовыми подсказками <b>{data.sources.legal}</b></span>
    </section>}
    <section className="panel insight-overview">
      <h2>Замечания</h2>
      <span>Принято <b>{findings.accepted}</b></span>
      <span>Отклонено <b>{findings.dismissed}</b></span>
      <span>Без решения <b>{findings.pending}</b></span>
      <span>Принято из рассмотренных <b>{share(findings.accepted,reviewed)}</b></span>
    </section>
    <div className="insight-grid">
      <Bars title="Темы замечаний" hint="Все замечания за период, включая отклонённые."
        items={data.topics} empty="В проверках за этот период замечаний нет."/>
      <Bars title="Причины отклонения" items={data.reasons}
        hint="Оценка сотрудников. Отклонение само по себе не доказывает ошибку."
        empty="За этот период отклонённых замечаний нет."/>
    </div>
    <div className="insight-grid">
      <Timings data={data}/><Stages data={data}/>
    </div>
    {data.candidates.length>0 && <FeedbackReview items={data.candidates}/>}
    <details className="panel insight-card">
      <summary>Как считаются показатели</summary>
      <p>Каждая сохранённая версия считается отдельно по дате создания отчёта. Период отсчитывается назад от момента обновления. Удалённые проверки в сводку не входят.</p>
      <p>Показаны текущие решения. Прежних версий без решения · {cases.superseded}. В показателе «На рассмотрении» учитываются только последние версии. Доля возвратов считается от проверок с решением.</p>
      <p>Время до решения начинается после создания отчёта и включает паузы и согласование. Подготовка документов в него не входит. Время согласования идёт от запуска маршрута до утверждения или возврата. Время расчёта отчёта показано отдельно.</p>
      <p>Для старых записей время решения может отсутствовать. При неполных данных указано число замеров из числа проверок. Медиана делит замеры пополам. В пределах p95 завершились как минимум 95 % измеренных операций. На малой выборке p95 близок к максимальному значению.</p>
    </details>
  </>;
}

export default function Insights({user}) {
  const [days,setDays]=useState("30");
  const [area,setArea]=useState("mine");
  const [refresh,setRefresh]=useState(0);
  const [result,setResult]=useState(null);
  const admin=user.role==="admin";
  const scope=admin ? area : "mine";
  const key=[user.id,scope,days,refresh].join("/");
  useEffect(()=>{
    const controller=new AbortController();
    api("insights?scope="+scope+"&days="+days,"GET",undefined,controller.signal)
      .then(data=>{if (!controller.signal.aborted) setResult({key,data});})
      .catch(error=>{if (!controller.signal.aborted) setResult({key,error:error.message});});
    return ()=>controller.abort();
  },[scope,days,key]);
  const {data,error}=result?.key===key ? result : {};
  return <div className="insights">
    <div className="page-title">
      <h1>Аналитика</h1>
      <div className="insight-actions">
        {admin && <select aria-label="Область анализа" value={scope} onChange={event=>setArea(event.target.value)}>
          <option value="mine">Мои проверки</option><option value="team">Все сотрудники</option>
        </select>}
        <select aria-label="Период аналитики" value={days} onChange={event=>setDays(event.target.value)}>
          {["7","30","90"].map(n=><option key={n} value={n}>{n} дней</option>)}
          <option value="all">Всё время</option>
        </select>
        <button className="btn" aria-label="Обновить сводку" title="Обновить сводку" onClick={()=>setRefresh(n=>n+1)}>
          <RefreshCw size={17}/>
        </button>
      </div>
    </div>
    {error ? <p className="message error" role="alert">{error}</p> :
      !data ? <Busy>Загружаем сводку…</Busy> : <>
        <p className="insight-scope">{data.team ? "Общие показатели этой базы данных" : "Созданные вами проверки"} · {formatDate(data.as_of)}</p>
        {data.count ? <Analytics data={data}/> : <div className="empty panel">
          <BarChart3 size={32} aria-hidden="true"/>
          <h2>За этот период проверок нет</h2>
          <p>{days==="all" ? "После первой проверки здесь появится сводка." : "Выберите более длинный период или проведите проверку."}</p>
        </div>}
      </>}
  </div>;
}
