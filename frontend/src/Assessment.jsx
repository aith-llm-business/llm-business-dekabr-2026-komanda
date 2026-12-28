import React, { useEffect, useState } from 'react'
import { CircleAlert, RotateCcw } from 'lucide-react'
import { defaults, fields, estimate, invalidFields, sensitivity } from './economics.mjs'
import { api, conditions as codeNames } from './common.jsx'
import './assessment.css'
import WaitCost from './WaitCost.jsx'

const labels = codes => codes.map(code => codeNames[code] || code).join(', ') || 'Нет'
const number = (value, digits = 1) => value.toLocaleString('ru-RU', {maximumFractionDigits: digits})
const amount = (value, digits = 0) => number(value, digits) + ' ₽'
const percent = value => value == null ? '—' : number(value * 100) + ' %'
const latency = ms => ms < 1000 ? number(ms, 3) + ' мс' : number(ms / 1000, 2) + ' с'
const months = value => {
  if (value == null) return 'Нет окупаемости'
  if (value === 0) return 'Сразу'
  return (value < 0.1 ? '< 0,1' : number(value)) + ' мес.'
}

function Switch({items, value, onChange, label}) {
  return <div className="as-switch" role="group" aria-label={label}>
    {items.map(([id, name]) =>
      <button key={id} type="button" aria-pressed={value === id} onClick={() => onChange(id)}>{name}</button>
    )}
  </div>
}

function DetailsTable({method, split}) {
  const section = method[split]
  return <div className="as-panel">
    <h2>Проверки по условиям</h2>
    <p>{method.name} · верные замечания — {section.tp}, лишние — {section.fp}, пропуски — {section.fn}</p>
    <div className="as-overflow">
      <table>
        <thead>
          <tr><th>Условие</th><th>Найдено</th><th>Лишние</th><th>Пропуски</th><th>F1</th></tr>
        </thead>
        <tbody>
          {Object.entries(section.by_code).map(([code, value]) => <tr key={code}>
            <th scope="row">{codeNames[code]}</th>
            <td data-label="Найдено">{value.tp} из {value.tp + value.fn}</td><td data-label="Лишние">{value.fp}</td><td data-label="Пропуски">{value.fn}</td>
            <td data-label="F1">{value.tp + value.fn + value.fp === 0 ? '—' : percent(value.f1)}</td>
          </tr>)}
        </tbody>
      </table>
    </div>
  </div>
}

function Errors({method, split}) {
  const errors = method[split].errors
  return <div className="as-panel">
    <h2>Разбор ошибок</h2>
    <p>{method.name} · договоров с несовпадениями или сбоями — {errors.length}</p>
    <div className="as-errors" key={method.id + split + errors.length}>
      {errors.length === 0 && <p>Все наборы замечаний совпали с разметкой на этой выборке.</p>}
      {errors.map(error => {
        const row = method.cases?.find(item => item.id === error.id)
        return <details key={error.id}>
          <summary><span className="as-error-id">{error.id}</span>{error.title}</summary>
          {error.missed.length > 0 && <p><b>Пропущено</b> {labels(error.missed)}</p>}
          {error.extra.length > 0 && <p><b>Лишнее</b> {labels(error.extra)}</p>}
          {error.failure && <p><b>Сбой модели</b> {error.failure}. Применены правила.</p>}
          {row && <>
            <p><b>Эталон</b> {labels(row.expected)}</p>
            <p><b>Результат</b> {labels(row.predicted)}</p>
            {row.evidence?.filter(item => error.extra.includes(item.code)).map(evidence =>
              <div className="as-evidence" key={evidence.code}>
                <p>{evidence.location} · {evidence.quote || 'Пункт не найден'}</p>
                <p>{evidence.source} · {evidence.source_quote || 'Требование не найдено'}</p>
              </div>)}
          </>}
        </details>
      })}
    </div>
  </div>
}

function MethodDelta({hybrid, rules}) {
  const change = (hybrid.f1 - rules.f1) * 100
  const comparison = change === 0
    ? 'Добавление модели не изменило F1.'
    : 'С моделью F1 ' + (change > 0 ? 'выше' : 'ниже') + ' на ' + number(Math.abs(change), 2) + ' п. п.'
  return <p className="as-summary">{comparison} Среднее время с моделью — {latency(hybrid.mean_ms)}, по правилам — {latency(rules.mean_ms)}.</p>
}

function Study({data}) {
  const [sample, setSample] = useState('z')
  const trial = data?.series?.[sample]
  if (!trial) return null
  const primary = sample === 'z'
  return <section className="as-panel as-study">
    <div className="as-row">
      <h2>Сравнение с внешними моделями</h2>
      <Switch items={[['z', 'Четыре входа · Z'], ['y', 'Поиск пунктов · Y']]}
        value={sample} onChange={setSample} label="Эксперимент"/>
    </div>
    <p>{primary
      ? '10 новых договоров. Внешние модели получили договор, шаблон, регламент и параметры сделки. Локальные модели извлекают пункты, которые затем сверяют правила. Сравниваем способы проверки целиком.'
      : '20 договоров до уточнения правил. Все модели извлекали пункты и распознавали оговорки. Остальные материалы обрабатывались локально.'}</p>
    <div className="as-overflow">
      <table>
        <thead><tr><th>Метод</th><th>Точность</th><th>Полнота</th><th>F1</th><th>С основанием</th><th>Без ответа ИИ</th><th>Медиана</th></tr></thead>
        <tbody>{Object.entries(trial.methods).map(([id,m])=><tr key={id}>
          <th scope="row">{m.name}</th>
          <td data-label="Точность">{percent(m.precision)}</td>
          <td data-label="Полнота">{percent(m.recall)}</td>
          <td data-label="F1">{percent(m.f1)}</td>
          <td data-label="С основанием">{m.grounded == null ? '—' : m.grounded + ' из ' + m.n_true}</td>
          <td data-label="Без ответа ИИ">{m.completed == null ? '—' : m.calls_fallback.length + ' из ' + m.count}</td>
          <td data-label="Медиана">{latency(m.p50_ms)}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <p>Все показатели относятся к первому прогону. «С основанием» учитывает совпадение и места в договоре, и требования с разметкой. Время включает обработку по правилам.</p>
    <p>{primary
      ? 'В двух договорах ответ Qwen4 не прошёл проверку формата. Результат по ним дали правила. При повторе на трёх договорах обе модели воспроизвели замечания с допустимым ответом лишь в одной паре из трёх каждая.'
      : 'Один договор содержал постороннюю инструкцию. Защита оставила его на проверке по правилам во всех режимах.'}</p>
    <details className="as-explain">
      <summary>Что изменилось после разбора ошибок</summary>
      <p>Повторная сверка уже знакомых договоров с сохранёнными ответами моделей. Она показывает результат исправлений на тех же примерах.</p>
      <ul className="as-paired">{Object.entries(trial.rechecked).map(([id,m])=>
        <li key={id}><b>{trial.methods[id].name}</b>
          {' · F1 ' + percent(trial.methods[id].f1) + ' → ' + percent(m.f1) + ', с верным видом всех замечаний — ' + m.typed + ' из ' + trial.methods[id].count}
        </li>)}</ul>
    </details>
  </section>
}

function CurrentQuality({report}) {
  const [methodId,setMethodId] = useState("rules")
  if (!report?.complete || !report.methods?.length) return null
  const method = report.methods.find(row=>row.id === methodId) || report.methods[0]
  return <section className="as-panel as-current">
    <h2>Контрольная проверка · серия Z</h2>
    <p>{report.total} вымышленных договоров. Показан первый прогон до разбора ошибок. Разметку подготовил ИИ, эксперт её пока не проверял.
      Сравниваем шесть основных условий и отдельно различаем отклонения и уточнения.</p>
    <div className="as-overflow">
      <table>
        <thead><tr><th>Метод</th><th>F1</th><th>Лишние</th><th>Пропуски</th><th>Коды и виды</th>
          <th>Медиана</th><th>p95</th><th>Сбои модели</th></tr></thead>
        <tbody>{report.methods.map(({id,name,test})=><tr key={id}>
          <th scope="row">{name}</th>
          <td data-label="F1">{percent(test.f1)}</td>
          <td data-label="Лишние">{test.fp}</td>
          <td data-label="Пропуски">{test.fn}</td>
          <td data-label="Коды и виды">{test.typed_exact==null ? "—" : test.typed_exact + " из " + test.count}</td>
          <td data-label="Медиана">{latency(test.p50_ms)}</td>
          <td data-label="p95">{latency(test.p95_ms)}</td>
          <td data-label="Сбои модели">{report.configuration.model_sha256[id] ? test.failures + " из " + test.count : "—"}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <p>Замер включает первый запуск. Для правил и моделей измерена сборка отчёта, для ключевых слов — поиск по тексту.
      Время чтения и решения сотрудника в замер не входит.</p>
    {!!report.paired?.length && <details className="as-explain">
      <summary>На каких договорах модель изменила результат</summary>
      <ul className="as-paired">{report.paired.map(row=><li key={row.model}>
        <b>{report.methods.find(item=>item.id===row.model)?.name}</b>
        {" · меньше ошибок — " + row.fewer_errors.length +
          ", больше — " + row.more_errors.length + ", столько же — " + row.equal_errors.length}
      </li>)}</ul>
      <p>Количество ошибок на договоре — сумма лишних и пропущенных кодов замечаний.</p>
    </details>}
    <details className="as-explain">
      <summary>Разбор по условиям и договорам</summary>
      <label className="as-dataset as-current-filter">Метод
        <select aria-label="Метод контрольного замера" value={method.id} onChange={event=>setMethodId(event.target.value)}>
          {report.methods.map(row=><option key={row.id} value={row.id}>{row.name}</option>)}
        </select>
      </label>
      <div className="as-grid">
        <DetailsTable method={method} split="test"/>
        <Errors method={method} split="test"/>
      </div>
    </details>
  </section>
}

function Trials({items}) {
  if (!items?.length) return null
  return <section className="as-panel">
    <h2>Выбор локальной модели</h2>
    <p>Одни и те же 16 сложных договоров, по шесть условий в каждом. Модель выбирает пункт или отмечает его отсутствие. F1 оценивает итоговые замечания после сверки с правилами.</p>
    <div className="as-overflow">
      <table className="as-trials">
        <thead><tr><th>Модель</th><th>Верные указания</th><th>F1</th><th>Среднее</th><th>p95</th><th>Пик памяти</th><th>Сбои</th></tr></thead>
        <tbody>{items.map(m=><tr key={m.name}>
          <th scope="row">{m.name}</th>
          <td data-label="Верные указания">{m.complete ? m.correct + ' из ' + m.total : 'Прервано'}</td>
          <td data-label="F1">{m.complete ? percent(m.f1) : '—'}</td>
          <td data-label="Среднее">{latency(m.mean_ms)}</td>
          <td data-label="p95">{latency(m.p95_ms)}</td>
          <td data-label="Пик памяти">{m.peak_kib ? number(m.peak_kib / 1048576, 2) + ' ГиБ' : '—'}</td>
          <td data-label="Сбои">{m.failures} из {m.count}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <p>Показана пиковая память процесса модели. Время первого запуска учтено. Прерванные прогоны исключены из сравнения качества.</p>
  </section>
}

function Rechecks({rows}) {
  if (!rows?.length) return null
  const titles = {'blind-v2':'N · Версия 2.0', 'fresh-v21':'F · Версия 2.1', 'final-v22':'Z · Версия 2.2', 'independent-v23':'V · Контроль 2.3'}
  return <section className="as-panel">
    <h2>Как изменились результаты</h2>
    <p>При первом прогоне версия 2.3 пропустила два условия в договоре V18. Повторный запуск показывает результат исправлений на уже знакомых данных. Последний столбец учитывает разницу между отклонением и запросом на уточнение.</p>
    <div className="as-overflow">
      <table className="as-rechecks">
        <thead><tr><th>Набор</th><th>F1 при первом запуске</th><th>F1 после исправлений</th><th>Совпали все коды</th><th>Совпали коды и виды</th></tr></thead>
        <tbody>{rows.map(row=><tr key={row.name}>
          <th scope="row">{titles[row.name]}</th>
          <td data-label="Первый запуск">{percent(row.first)}</td>
          <td data-label="После исправлений">{percent(row.latest)}</td>
          <td data-label="Все коды">{row.exact} из {row.count}</td>
          <td data-label="Коды и виды">{row.typed} из {row.count}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <p>Указаны результаты модели вместе с правилами. Результаты после исправлений и два последних столбца относятся к версии 2.3.1. Каждый договор учитывается целиком.</p>
  </section>
}

function Comparison({data: regular, challenge, holdout, blind, fresh, previous, final, trials, rechecks, examples, onOpen}) {
  const [subset, setSubset] = useState(final?.methods?.length ? 'independent-v23' : 'test')
  const [exampleId, chooseExample] = useState('')
  const split = subset === 'dev' ? 'dev' : 'test'
  const data = {'independent-v23': final, 'final-v22': previous, 'fresh-v21': fresh, 'blind-v2': blind, challenge, holdout}[subset] || regular
  const choices = examples.filter(item => item.split === subset)
  const example = choices.find(item => item.id === exampleId) || choices[0]
  const sets = [['test', 'Основные · ' + regular.splits.test], ['dev', 'Разработка · ' + regular.splits.dev]]
  if (holdout?.methods?.length) sets.unshift(['holdout','Отложенные · ' + holdout.total])
  if (blind?.methods?.length) sets.unshift(['blind-v2', 'Версия 2.0 · ' + blind.total])
  if (fresh?.methods?.length) sets.unshift(['fresh-v21', 'Версия 2.1 · ' + fresh.total])
  if (previous?.methods?.length) sets.unshift(['final-v22', 'Версия 2.2 · ' + previous.total])
  if (final?.methods?.length) sets.unshift(['independent-v23', 'Контроль 2.3 · ' + final.total])
  if (challenge?.methods?.length) sets.push(['challenge','Сложные · ' + challenge.total])
  const [selection, select] = useState('hybrid')
  const method = data.methods.find(item => item.id === selection) || data.methods.at(-1)
  const hybrid = data.methods.find(item => item.id === 'hybrid')
  const rules = data.methods.find(item => item.id === 'rules')
  const total = data.splits[split]
  const reused = hybrid?.cases?.filter(item => item.split === split && item.reused).length || 0
  return <>
    <section className="as-panel">
      <div className="as-row">
        <h2>Сравнение методов</h2>
        <label className="as-dataset">Выборка
          <select value={subset} onChange={e=>setSubset(e.target.value)}>
            {sets.map(([id, name])=><option key={id} value={id}>{name}</option>)}
          </select>
        </label>
      </div>
      <p>{subset === 'independent-v23'
        ? 'Первый независимый прогон версии 2.3. Разметку зафиксировали до эксперимента. В версии 2.3.1 исправили два пропуска по результатам этой проверки.'
        : subset === 'final-v22' ? 'Первый прогон версии 2.2. После него уточнили правила для отсылок к приложениям и сроков хранения. Повторный запуск использует текущие правила.'
        : subset === 'fresh-v21' ? 'Первый прогон версии 2.1 до уточнения правил о подписях и взаимном согласии. Повторный запуск использует текущие правила.'
        : subset === 'blind-v2' ? 'Первый прогон версии 2.0 до исправления разбора условий об акте. Повторная проверка примера использует текущую версию.'
        : 'Архив предыдущей версии. Эти договоры уже использовались для анализа ошибок.'} Договоров в выборке — {total}. В каждом проверены шесть условий.</p>
      <div className="as-overflow">
        <table className="as-comparison">
          <thead>
            <tr><th>Метод</th><th>Точность</th><th>Полнота</th><th>F1</th>
              <th>Совпали все коды</th><th>Время, ср.</th><th>p95</th><th>Сбои</th></tr>
          </thead>
          <tbody>{data.methods.map(item => {
            const result = item[split]
            return <tr key={item.id}>
              <th scope="row">{item.name}</th>
              <td data-label="Точность">{percent(result.precision)}</td><td data-label="Полнота">{percent(result.recall)}</td>
              <td data-label="F1"><div className="as-f1"><span className="as-track"><span style={{width: result.f1 * 100 + '%'}}/></span>
                {percent(result.f1)}</div></td>
              <td data-label="Совпали все коды">{Math.round(result.exact_match * total)} из {total}</td>
              <td data-label="Среднее время">{latency(result.mean_ms)}</td><td data-label="p95">{latency(result.p95_ms)}</td><td data-label="Сбои">{result.failures}</td>
            </tr>
          })}</tbody>
        </table>
      </div>
      {hybrid && rules && <MethodDelta hybrid={hybrid[split]} rules={rules[split]}/>}
      {hybrid?.[split].failures > 0 && <p className="as-warning"><CircleAlert size={18}/>
        Сбоев модели — {hybrid[split].failures}. В этих случаях в метрики гибрида вошла проверка по правилам.</p>}
      <details className="as-explain">
        <summary>Как читать результаты</summary>
        <p>Точность показывает долю верных замечаний среди выданных. Полнота показывает долю найденных замечаний среди ожидаемых. F1 — их гармоническое среднее.</p>
        <p>Для каждого договора сравниваются типы замечаний. Выбор между отклонением и уточнением, а также происхождение цитат проверяются отдельно. Смысл цитат и предложений оценивает человек. Прочерк в F1 означает, что для условия нет положительных примеров и срабатываний.</p>
        <p>Время относится к автоматической обработке. 95 % проверок укладываются в p95. Для оценки обобщения используйте отложенные договоры. Для настройки служат примеры разработки.</p>
        <p>Прогон от {new Date(data.generated_at).toLocaleString('ru-RU')}.
          {hybrid && <> Модель {data.model_id}. Результатов из кэша с исходным временем измерения — {reused}.</>}</p>
      </details>
    </section>
    <Trials items={trials}/>
    <Rechecks rows={rechecks}/>
    {example && <section className="as-panel as-row as-replay">
      <h2>Проверить пример</h2>
      <select aria-label="Пример из выборки" value={example.id} onChange={e => chooseExample(e.target.value)}>
        {choices.map(item => <option key={item.id} value={item.id}>{item.id} · {item.title}</option>)}
      </select>
      <button className="btn" onClick={() => onOpen({...example.data, title:example.id + ' · ' + example.title})}>Открыть договор</button>
    </section>}
    <div className="as-row as-detail-header">
      <h2>Результаты по методу</h2>
      <Switch label="Метод для разбора" items={data.methods.map(item => [item.id, item.name])}
        value={method.id} onChange={select}/>
    </div>
    <div className="as-grid">
      <DetailsTable method={method} split={split}/>
      <Errors method={method} split={split}/>
    </div>
  </>
}

function Quality({onOpen, final}) {
  const [data, setData] = useState(null)
  const [failure, setFailure] = useState(false)
  const [attempt, retry] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    async function getReport() {
      setFailure(false)
      try {
        const [report, trials, challenge, holdout, examples, fresh, blind, rechecks, previous] = await Promise.all(['evaluation', 'evaluation/models', 'evaluation?set=challenge', 'evaluation?set=holdout', 'evaluation/examples', 'evaluation?set=fresh-v21', 'evaluation?set=blind-v2', 'evaluation/rechecks', 'evaluation?set=final-v22']
          .map(path => api(path, 'GET', null, controller.signal)))
        if (!controller.signal.aborted) setData({...report, trials, challenge, holdout, examples, fresh, blind, rechecks, previous})
      } catch {
        if (!controller.signal.aborted) setFailure(true)
      }
    }
    getReport()
    return () => controller.abort()
  }, [attempt])
  if (failure || data?.methods?.length === 0) {
    return <section className="as-panel">
      <h2>{failure ? 'Не удалось прочитать результаты' : 'Пока нет результатов'}</h2>
      <button className="as-action" onClick={() => retry(attempt + 1)}><RotateCcw size={16}/>Обновить</button>
    </section>
  }
  if (!data || !final) return <p role="status">Загружаем результаты измерений…</p>
  return <Comparison final={final} previous={data.previous} blind={data.blind} fresh={data.fresh} trials={data.trials} rechecks={data.rechecks} data={data} challenge={data.challenge} holdout={data.holdout} examples={data.examples} onOpen={onOpen}/>
}

function EconomicsResult({values}) {
  const result = estimate(values)
  const metrics = [
    ['За первый год', amount(result.yearBenefit)],
    ['ROI за год', percent(result.roi)],
    ['Окупаемость', months(result.payback)],
  ]
  const rows = [
    ['Вручную, за договор', amount(result.manualCost, 2)],
    ['С сервисом, за договор', amount(result.assistedCost, 2)],
    ['Экономия времени в месяц', number(result.savedHours, 2) + ' ч'],
    ['Эффект до разовых затрат, в месяц', amount(result.monthlyBenefit, 2)],
    ['Затраты на проект за год', amount(result.yearCost, 2)],
  ]
  const threshold = result.threshold
  return <section className="as-panel">
    <h2>Ожидаемый эффект</h2>
    <div className="as-metrics">
      {metrics.map(([label, text]) => <div key={label}><span>{label}</span><strong>{text}</strong></div>)}
    </div>
    <dl className="as-calculation">
      {rows.map(([label, text]) => <div key={label}><dt>{label}</dt><dd>{text}</dd></div>)}
    </dl>
    <div className="as-summary">
      {threshold != null
        ? <>Порог окупаемости за год — <b>{number(threshold)} дог./мес.</b> В расчёте учтены внедрение и поддержка.
          {result.yearBenefit > 0 ? ' Проверьте экономию времени в пилоте.' : ' При текущем объёме стоит сократить время обработки или затраты.'}</>
        : <>Затраты на одну проверку с сервисом поглощают всю экономию времени. Для положительного эффекта нужно пересмотреть процесс или расходы на запуск модели.</>}
    </div>
  </section>
}

function ScenarioTable({values}) {
  return <section className="as-panel">
    <h2>Чувствительность расчёта</h2>
    <p>Меняем только один параметр за раз. Все варианты используют текущую ставку и затраты на проект.</p>
    <div className="as-overflow">
      <table>
        <thead><tr><th>Сценарий</th><th>Дог./мес.</th><th>Мин. с сервисом</th>
          <th>Эффект за год</th><th>ROI за год</th><th>Окупаемость</th></tr></thead>
        <tbody>
          {sensitivity(values).map(item => <tr key={item.name} className={item.name === 'Текущий расчёт' ? 'as-selected' : ''}>
            <th scope="row">{item.name}</th><td data-label="Дог./мес.">{number(item.volume)}</td><td data-label="Мин. с сервисом">{number(item.assisted, 2)}</td>
            <td data-label="Эффект за год">{amount(item.yearBenefit)}</td><td data-label="ROI за год">{percent(item.roi)}</td><td data-label="Окупаемость">{months(item.payback)}</td>
          </tr>)}
        </tbody>
      </table>
    </div>
    <details className="as-explain">
      <summary>Формулы и допущения</summary>
      <p>Для ручной проверки умножаем время в минутах на часовую ставку и делим на 60. С сервисом к стоимости работы добавляются локальный расчёт и доля ежемесячной поддержки. Внедрение учитывается один раз за год.</p>
      <p>Годовой эффект равен стоимости высвобождённых за год часов за вычетом внедрения, поддержки и локальных расчётов. ROI — отношение этого эффекта к сумме указанных расходов на проект. При нулевых затратах ROI не определён.</p>
      <p>Срок окупаемости равен стоимости внедрения, делённой на положительный ежемесячный эффект. Порог объёма — наименьшее целое число договоров в месяц, при котором проект покрывает затраты за первый год.</p>
      <p>Предполагаем, что компания использует высвободившиеся часы для другой работы по полной ставке. Фактическое влияние на бюджет зависит от загрузки сотрудников.</p>
    </details>
  </section>
}

function Economics({values, setValues, seconds, current}) {
  const invalid = invalidFields(values)
  const choices = current?.complete ? current.methods.filter(method=>method.id!=="baseline") : []
  const [timing,setTiming] = useState("rules")
  const benchmark = choices.find(method=>method.id===timing)
  return <>
    <div className="as-grid as-economics">
      <section className="as-panel">
        <div className="as-row">
          <h2>Условия пилота</h2>
          <button type="button" className="as-action" onClick={() => setValues(defaults)}><RotateCcw size={16}/>Сбросить</button>
        </div>
        <p>Учебный сценарий с условными значениями. Укажите своё время проверки вместе с чтением и исправлением замечаний.</p>
        <div className="as-fields">
          {fields.map(field => {
            const error = invalid.includes(field)
            return <label key={field.id}>
              {field.label}
              <span className="as-field">
                <input type="number" aria-label={field.label} aria-invalid={error} value={values[field.id]}
                  min={field.min || 0} max={field.max} step={field.integer ? 1 : 'any'}
                  onChange={event => setValues({...values, [field.id]: event.target.value})}/>
                <span>{field.suffix}</span>
              </span>
              {error && <span className="as-invalid">
                {field.integer ? 'Целое число' : 'Число'} от {field.min || 0} до {number(field.max)}
              </span>}
            </label>
          })}
        </div>
      </section>
      {invalid.length === 0 ? <EconomicsResult values={values}/> :
        <section className="as-panel" role="status"><h2>Проверьте параметры</h2><p>Исправьте отмеченные поля для расчёта эффекта.</p></section>}
    </div>
    {invalid.length === 0 && <WaitCost values={values}
      seconds={benchmark ? benchmark.test.mean_ms/1000 : seconds}
      count={benchmark ? benchmark.test.count : 20}
      choices={choices} timing={timing} setTiming={setTiming}/>}
    {invalid.length === 0 && <ScenarioTable values={values}/>}
  </>
}

function Examples({onOpen}) {
  const [items, setItems] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    api('examples', 'GET', null, controller.signal).then(setItems).catch(e => {
      if (!controller.signal.aborted) setError(e.message)
    })
    return () => controller.abort()
  }, [])
  if (error) return <p role="alert">{error}</p>
  if (!items) return <p role="status">Загружаем договоры…</p>
  const labels = ['С отклонениями', 'Без замечаний', 'Неоднозначные сроки']
  return items.map((item, index) => <section key={item.title} className="as-panel as-row">
    <h2>{item.title}</h2>
    <button className="btn" onClick={() => onOpen(item)}>{labels[index] || 'Открыть договор'}</button>
  </section>)
}

export default function Assessment({onOpen}) {
  const [tab, setTab] = useState('quality')
  const [values, setValues] = useState(defaults)
  const [final, setFinal] = useState(null)
  const [current, setCurrent] = useState(null)
  const [study, setStudy] = useState(null)
  useEffect(() => {
    const controller = new AbortController()
    api('evaluation?set=independent-v23','GET',null,controller.signal).then(setFinal).catch(()=>{
      if (!controller.signal.aborted) setFinal({methods:[]})
    })
    api('evaluation?set=current','GET',null,controller.signal).then(setCurrent).catch(()=>{
      if (!controller.signal.aborted) setCurrent(null)
    })
    api('evaluation?set=study','GET',null,controller.signal).then(setStudy).catch(()=>{
      if (!controller.signal.aborted) setStudy(null)
    })
    return () => controller.abort()
  }, [])
  const hybrid = final?.methods?.find(m => m.id === 'hybrid')
  const seconds = hybrid?.test?.count ? hybrid.test.mean_ms / 1000 : null
  return <div className="assessment">
    <div className="as-row as-top">
      <h1>Оценка проекта</h1>
      <Switch label="Раздел оценки" items={[['quality', 'Качество'], ['economics', 'Экономика'], ['examples', 'Примеры']]}
        value={tab} onChange={setTab}/>
    </div>
    {tab === 'quality' && <>
      <CurrentQuality report={current}/>
      <Study data={study}/>
      <Quality onOpen={onOpen} final={final}/>
    </>}
    {tab === 'economics' && <Economics values={values} setValues={setValues} seconds={seconds} current={current}/>}
    {tab === 'examples' && <Examples onOpen={onOpen}/>}
  </div>
}
