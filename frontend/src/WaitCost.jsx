import React, {useState} from 'react'
import {fields, invalidFields, waitScenario} from './economics.mjs'

const number = (value, digits = 2) => value.toLocaleString('ru-RU', {maximumFractionDigits: digits})
const money = value => number(value) + ' ₽'
const maxMinutes = fields.find(field => field.id === 'assisted').max

function Limit({seconds, limit}) {
  if (limit == null) return <>При нулевой ставке ожидание не влияет на затраты.</>
  if (limit < 0) return <>Даже при мгновенном ответе сервиса экономия не покроет расходы первого года.</>
  const difference = limit - seconds
  return <>
    Чтобы покрыть расходы за первый год, среднее ожидание должно быть <b>не более {number(limit)} с</b>.
    {' '}{Math.abs(difference) < 0.005 ? 'Сценарий на пороге окупаемости.' :
      difference > 0 ? 'Запас времени — ' + number(difference) + ' с.' :
      'Превышение — ' + number(-difference) + ' с.'}
  </>
}

export default function WaitCost({values, seconds, count, choices, timing, setTiming}) {
  const [extra, setExtra] = useState(0)
  if (invalidFields(values).length) return null
  const assisted = Number(values.assisted)
  if (!Number.isFinite(seconds) || seconds < 0) return null
  const heading = <h2>Как ожидание влияет на окупаемость</h2>
  const method = !!choices?.length && <label className="as-dataset as-current-filter">Замер
    <select aria-label="Метод для расчёта ожидания" value={timing} onChange={event=>{
      setTiming(event.target.value)
      setExtra(0)
    }}>
      {choices.map(row=><option key={row.id} value={row.id}>{row.name}</option>)}
    </select>
  </label>
  if (seconds > assisted * 60) return <section className="as-panel">
    {heading}
    {method}
    <p role="status">Среднее ожидание ответа составило {number(seconds, 3)} с.
      Увеличьте время проверки с сервисом, чтобы оно включало ожидание и работу сотрудника.</p>
  </section>
  const maxExtra = Math.min(600, Math.floor((maxMinutes - assisted) * 60))
  const extraSeconds = Math.min(extra, maxExtra)
  const result = waitScenario(values, seconds, extraSeconds)
  const payback = result.payback
  return <section className="as-panel">
    <div className="as-row">
      {heading}
      <button type="button" className="as-action" onClick={() => setExtra(0)}>Вернуться к замеру</button>
    </div>
    {method}
    <p>Среднее ожидание при локальной проверке {count} договоров — <b>{number(seconds, 3)} с</b>.
      Оно уже входит в {number(assisted, 3)} мин с сервисом. Считаем, что в это время сотрудник полностью занят.</p>
    <label style={{display:'block',marginTop:16}}>
      <span className="as-row">Дополнительное ожидание на договор <b>+{extraSeconds} с</b></span>
      <input type="range" min={0} max={maxExtra} step={1} value={extraSeconds}
        aria-label="Дополнительное ожидание на договор" aria-valuetext={extraSeconds + ' с'}
        disabled={!maxExtra} onChange={event => setExtra(Number(event.target.value))}
        style={{width:'100%',margin:'6px 0 0',padding:0,height:28,accentColor:'var(--as-blue)'}}/>
    </label>
    <dl className="as-calculation">
      <div><dt>Проверка с сервисом</dt><dd>{number(result.assistedMinutes)} мин</dd></div>
      <div><dt>Из них ожидание</dt><dd>{number(result.waitSeconds, 3)} с</dd></div>
      <div><dt>Стоимость времени ожидания за год</dt><dd>{money(result.annualWaitCost)}</dd></div>
      <div><dt>Чистый эффект за первый год</dt><dd>{money(result.yearBenefit)}</dd></div>
      <div><dt>Окупаемость</dt><dd>{payback == null ? 'Нет окупаемости' :
        payback === 0 ? 'Сразу' : (payback < 0.1 ? '< 0,1' : number(payback, 1)) + ' мес.'}</dd></div>
    </dl>
    <div className="as-summary" aria-live="polite">
      {extraSeconds > 0 && result.annualLoss > 0 &&
        <>Годовой эффект снизится на <b>{money(result.annualLoss)}</b>. </>}
      <Limit seconds={result.waitSeconds} limit={result.breakEvenSeconds}/>
    </div>
  </section>
}
