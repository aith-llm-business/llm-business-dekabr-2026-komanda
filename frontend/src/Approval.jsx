import React, {useEffect, useState} from "react";
import {ArrowDown, ArrowRight, ArrowUp, Check, Clock3, GitPullRequest, Plus, RefreshCw, X} from "lucide-react";
import {api, Busy, Dialog, formatDate} from "./common";
import "./approval.css";

const routeStatus = {
  active:"На согласовании",
  approved:"Согласован",
  returned:"Возвращён на доработку",
  cancelled:"Маршрут отменён"
};
const stageStatus = {
  waiting:"В очереди", active:"На согласовании", approved:"Согласован",
  returned:"Возвращён", cancelled:"Отменён"
};
const actionTitles = {
  start:"Маршрут согласования", approve:"Согласовать этап?", return:"Вернуть на доработку?",
  cancel:"Отменить маршрут?", reassign:"Заменить согласующего"
};
const actionButtons = {
  start:"Запустить маршрут", approve:"Согласовать этап", return:"Вернуть на доработку",
  cancel:"Отменить маршрут", reassign:"Сохранить назначение"
};
const formatDue = new Intl.DateTimeFormat("ru-RU", {dateStyle:"medium"});
export function dueDate(value) {
  return formatDue.format(new Date(value + "T12:00:00"));
}

export function ApprovalPanel({route, owner, activeReviewer, locked, onAction, onRefresh}) {
  const running = route.status==="active";
  const active = running ? route.stages[route.active_index] : null;
  const [unfolded,setUnfolded] = useState(false);
  return <section className="panel approval-panel" aria-label="Маршрут согласования">
    <header className="approval-head">
      <div className="approval-sign" aria-hidden="true"><GitPullRequest size={20}/></div>
      <div>
        <h2>{routeStatus[route.status]}</h2>
        {active && <p className="subtle">
          Этап {route.active_index + 1} из {route.stages.length} · {active.title} · {active.assignee_name}
        </p>}
      </div>
      {active?.due_on && <span className={"approval-date" + (active.overdue ? " overdue" : "")}>
        <Clock3 size={15} aria-hidden="true"/>{active.overdue ? "Просрочено · срок " : "Срок до "}{dueDate(active.due_on)}
      </span>}
    </header>
    {active?.available === false && <p role="status" className="message">
      Согласующий недоступен. Владелец может заменить его или отменить маршрут.
    </p>}
    <div className="approval-actions flex wrap">
      <button className="text-button" aria-expanded={unfolded} onClick={()=>setUnfolded(!unfolded)}>
        {unfolded ? "Свернуть этапы" : "Показать этапы"}
      </button>
      {running && <>
        <button className="text-button" disabled={locked} onClick={onRefresh}><RefreshCw size={15}/>Обновить</button>
        {owner && <button className="text-button remove" disabled={locked} onClick={()=>onAction("cancel")}>Отменить маршрут</button>}
        {activeReviewer && <>
          <button className="btn" disabled={locked} onClick={()=>onAction("return")}>Вернуть на доработку</button>
          <button className="btn primary" disabled={locked} onClick={()=>onAction("approve")}>Согласовать этап</button>
        </>}
      </>}
    </div>
    {unfolded && <ol className="approval-timeline">
      {route.stages.map((stage,index)=><li key={index} aria-current={stage.status==="active" ? "step" : undefined}>
        <span className={"approval-position " + stage.status} aria-hidden="true">
          {stage.status==="approved" ? <Check size={16}/> : index + 1}
        </span>
        <div className="approval-step">
          <div className="flex between wrap">
            <h3>{stage.title}</h3>
            <span className="approval-stage-status">{stageStatus[stage.status]}</span>
          </div>
          <p className="subtle">{stage.assignee_name}{stage.due_on && " · Срок до " + dueDate(stage.due_on)}</p>
          {stage.completed_at && <p className="subtle">{formatDate(stage.completed_at)}</p>}
          {stage.available === false && ["waiting","active"].includes(stage.status) &&
            <p className="approval-unavailable">Согласующий недоступен</p>}
          {stage.comment && <p className="approval-note">{stage.comment}</p>}
          {running && owner && ["waiting","active"].includes(stage.status) &&
            <button type="button" className="text-button" disabled={locked}
              aria-label={"Заменить согласующего на этапе «" + stage.title + "»"}
              onClick={()=>onAction("reassign",index)}>Заменить согласующего</button>}
        </div>
      </li>)}
    </ol>}
  </section>;
}

function emptyStage() {
  return {key:crypto.randomUUID(),title:"",assignee_id:"",due_on:""};
}
function localToday() {
  const now = new Date();
  const pad = number=>String(number).padStart(2,"0");
  return now.getFullYear()+"-"+pad(now.getMonth()+1)+"-"+pad(now.getDate());
}

export function ApprovalDialog({report, action, stageIndex, remaining, onClose, onSaved, onRevoked}) {
  const building = action==="start";
  const replacing = action==="reassign";
  const [stages,setStages] = useState(()=>[emptyStage()]);
  const [approvers,setApprovers] = useState(null);
  const [choice,setChoice] = useState("");
  const [comment,setComment] = useState("");
  const [error,setError] = useState("");
  const [submitting,setSubmitting] = useState(false);
  const done = remaining===0;
  const currentStage = report.approval?.stages[report.approval?.active_index];

  useEffect(()=>{
    if (!building && !replacing) return;
    const controller = new AbortController();
    api("approvers","GET",undefined,controller.signal)
      .then(items=>{if (!controller.signal.aborted) setApprovers(items);})
      .catch(e=>{if (!controller.signal.aborted) setError(e.message);});
    return ()=>controller.abort();
  },[building,replacing]);

  function update(key,field,value) {
    setStages(rows=>rows.map(row=>row.key===key ? {...row,[field]:value} : row));
  }
  function move(index,offset) {
    const next = index+offset;
    if (next<0 || next>=stages.length) return;
    const rows = [...stages];
    [rows[index],rows[next]] = [rows[next],rows[index]];
    setStages(rows);
  }
  async function submit(event) {
    event.preventDefault();
    if (submitting) return;
    setError("");
    setSubmitting(true);
    try {
      let result;
      const path = "reports/" + report.id + "/approval";
      if (building) {
        result = await api(path,"POST",{
          revision:report.revision, stages:stages.map(row=>({
            title:row.title.trim(),assignee_id:row.assignee_id,due_on:row.due_on || null
          }))
        });
      } else {
        const payload = {revision:report.revision,action};
        if (replacing) {
          payload.stage_index = stageIndex;
          payload.assignee_id = choice;
        }
        if (action==="approve" || action==="return") payload.comment = comment.trim();
        result = await api(path+"/action","POST",payload);
      }
      if (result.access_revoked) onRevoked();
      else onSaved(result);
    } catch (e) {setError(e.message);}
    finally {setSubmitting(false);}
  }
  const eligible = replacing && approvers
    ? approvers.filter(item=>!report.approval.stages.some(stage=>stage.assignee_id===item.id)) : approvers;
  const dates = stages.map(row=>row.due_on).filter(Boolean);
  const datesOutOfOrder = dates.some((value,index)=>index>0 && value<dates[index-1]);
  const missing = building ? !eligible?.length || stages.some(row=>!row.title.trim() || !row.assignee_id) :
    replacing ? !choice : action==="approve" ? !done : action==="return" && !comment.trim();
  return <Dialog wide={building} title={actionTitles[action]} onClose={onClose} busy={submitting}>
    <form onSubmit={submit}>
      <fieldset className="modal-body" disabled={submitting}>
        {(building || replacing) && !eligible && !error && <Busy>Загружаем согласующих…</Busy>}
        {(building || replacing) && eligible?.length===0 && <p className="subtle">
          Доступных согласующих пока нет. Попросите администратора назначить роль в личном кабинете.
        </p>}
        {building && !!eligible?.length && <>
          <p className="subtle">Доступ получит ответственный за текущий этап. После его решения проверка перейдёт к следующему.</p>
          <ol className="approval-builder">
            {stages.map((row,index)=><li key={row.key}>
              <div className="flex between wrap">
                <h3>Этап {index+1}</h3>
                <div className="flex">
                  <button type="button" className="icon-btn" disabled={index===0} aria-label={"Переместить этап "+(index+1)+" вверх"}
                    onClick={()=>move(index,-1)}><ArrowUp size={17}/></button>
                  <button type="button" className="icon-btn" disabled={index===stages.length-1} aria-label={"Переместить этап "+(index+1)+" вниз"}
                    onClick={()=>move(index,1)}><ArrowDown size={17}/></button>
                  <button type="button" className="icon-btn" disabled={stages.length===1} aria-label={"Удалить этап "+(index+1)}
                    onClick={()=>setStages(rows=>rows.filter(item=>item.key!==row.key))}><X size={17}/></button>
                </div>
              </div>
              <label className="label">Название этапа
                <input required maxLength={100} value={row.title} placeholder="Например, проверка условий оплаты"
                  onChange={event=>update(row.key,"title",event.target.value)}/>
              </label>
              <div className="approval-fields">
                <label className="label">Согласующий
                  <select required aria-label="Согласующий" value={row.assignee_id}
                    onChange={event=>update(row.key,"assignee_id",event.target.value)}>
                    <option value="">Выберите сотрудника</option>
                    {eligible.map(user=><option key={user.id} value={user.id}
                      disabled={stages.some(stage=>stage.key!==row.key && stage.assignee_id===user.id)}>{user.name}</option>)}
                  </select>
                </label>
                <label className="label">Срок, если нужен
                  <input type="date" min={localToday()} value={row.due_on}
                    onChange={event=>update(row.key,"due_on",event.target.value)}/>
                </label>
              </div>
            </li>)}
          </ol>
          <button type="button" className="text-button" disabled={stages.length>=Math.min(5,eligible.length)}
            onClick={()=>setStages(rows=>[...rows,emptyStage()])}><Plus size={16}/>Добавить этап</button>
        </>}
        {replacing && !!eligible?.length && <>
          <p>{report.approval.stages[stageIndex].title}</p>
          <label className="label">Новый согласующий
            <select required aria-label="Новый согласующий" value={choice} onChange={event=>setChoice(event.target.value)}>
              <option value="">Выберите сотрудника</option>
              {eligible.map(user=><option key={user.id} value={user.id}>{user.name}</option>)}
            </select>
          </label>
        </>}
        {action==="cancel" && <p>Текущий согласующий потеряет доступ. Замечания, комментарии и история этапов сохранятся.</p>}
        {action==="approve" && <p>
          {!done ? "Сначала рассмотрите все замечания по договору." :
            report.approval.active_index+1===report.approval.stages.length ?
              "Это последний этап. Итоговое решение сохранится, доступ согласующего завершится." :
              "Проверка перейдёт следующему согласующему. Ваш доступ к договору завершится."}
        </p>}
        {action==="return" && <p>Владелец получит причину возврата. Остальные этапы завершатся, замечания сохранятся.</p>}
        {(action==="return" || action==="approve") && <>
          <p className="subtle">{currentStage?.title}</p>
          <label className="label">{action==="return" ? "Причина возврата" : "Комментарий, если нужен"}
            <textarea required={action==="return"} rows={4} maxLength={2000} value={comment}
              onChange={event=>setComment(event.target.value)}/>
          </label>
        </>}
        {building && datesOutOfOrder && <p className="message" role="status">Укажите сроки в порядке прохождения этапов.</p>}
        {error && <p className="message error" role="alert">{error}</p>}
      </fieldset>
      <div className="dialog-foot flex end wrap">
        <button type="button" className="btn" disabled={submitting} onClick={onClose}>Закрыть</button>
        <button type="submit" className="btn primary" disabled={submitting || !!missing || (building && datesOutOfOrder)}>
          {submitting ? <Busy>Сохраняем…</Busy> : <>{actionButtons[action]}{building && <ArrowRight size={17}/>}</>}
        </button>
      </div>
    </form>
  </Dialog>;
}
