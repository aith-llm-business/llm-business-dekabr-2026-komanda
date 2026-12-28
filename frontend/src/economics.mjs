// Сценарий пилота. Время с сервисом включает чтение и правку замечаний.
export const defaults = Object.freeze({
  volume: 120,
  manual: 25,
  assisted: 10,
  hourly: 900,
  compute: 1.5,
  support: 4000,
  setup: 150000,
})

export const fields = [
  { id: 'volume', label: 'Договоров в месяц', suffix: 'шт.', max: 100000, integer: true, min: 1 },
  { id: 'hourly', label: 'Стоимость часа работы', suffix: '₽/ч', max: 100000 },
  { id: 'manual', label: 'Ручная проверка', suffix: 'мин', max: 1440 },
  { id: 'assisted', label: 'Проверка с сервисом', suffix: 'мин', max: 1440 },
  { id: 'compute', label: 'Локальный расчёт за договор', suffix: '₽', max: 100000 },
  { id: 'support', label: 'Поддержка в месяц', suffix: '₽', max: 10000000 },
  { id: 'setup', label: 'Внедрение, разово', suffix: '₽', max: 100000000 },
]

export function invalidFields(values) {
  return fields.filter(({id, max, min = 0, integer}) => {
    const raw = values[id]
    const value = Number(raw)
    return (typeof raw !== 'number' && typeof raw !== 'string')
      || String(raw).trim() === '' || !Number.isFinite(value)
      || value < min || value > max || (integer && !Number.isInteger(value))
  })
}

export function estimate(values) {
  if (invalidFields(values).length) throw new RangeError('Проверьте параметры расчёта.')
  const {volume, manual, assisted, hourly, compute, support, setup} =
    Object.fromEntries(fields.map(({id}) => [id, Number(values[id])]))
  const manualCost = manual * hourly / 60
  const reviewCost = assisted * hourly / 60
  const assistedCost = reviewCost + compute + support / volume
  const savedHours = (manual - assisted) * volume / 60
  const unitBenefit = (manual - assisted) * hourly / 60 - compute
  const monthlyBenefit = unitBenefit * volume - support
  const yearCost = setup + 12 * (support + volume * compute)
  const yearBenefit = monthlyBenefit * 12 - setup
  const payback = monthlyBenefit > 0 ? setup / monthlyBenefit : null
  const roi = yearCost > 0 ? yearBenefit / yearCost : null
  // Порог учитывает все расходы за первый год, включая внедрение.
  let threshold = null
  if (unitBenefit > 0) {
    const documents = (setup / 12 + support) / unitBenefit
    // Исключаем округление строго целого результата вверх из-за машинной погрешности.
    threshold = Math.max(1, Math.ceil(documents - Number.EPSILON * documents))
  }
  return {
    manualCost, reviewCost, assistedCost, savedHours, monthlyBenefit, yearCost,
    yearBenefit, payback, roi, threshold, unitBenefit,
  }
}

export function sensitivity(values) {
  const volume = Number(values.volume)
  const assisted = Number(values.assisted)
  // Одна переменная за раз, чтобы было видно, что даёт каждое изменение.
  const cases = [
    ['Объём −25 %', {volume: Math.max(1, Math.round(volume * 0.75))}],
    ['Время с сервисом +5 мин', {assisted: Math.min(1440, assisted + 5)}],
    ['Текущий расчёт', {}],
    ['Время с сервисом −5 мин', {assisted: Math.max(0, assisted - 5)}],
    ['Объём +25 %', {volume: Math.min(100000, Math.round(volume * 1.25))}],
  ]
  return cases.map(([name, changes]) => {
    const scenario = {...values, ...changes}
    return {name, volume: Number(scenario.volume), assisted: Number(scenario.assisted),
      ...estimate(scenario)}
  })
}

// Одно ожидание уже входит в assisted. Меняем только добавочное время
// на каждый договор, сохраняя ставку, цену вычислений и качество проверки.
export function waitScenario(values, seconds, extraSeconds = 0) {
  const base = estimate(values)
  const assisted = Number(values.assisted)
  if (!Number.isFinite(seconds) || seconds < 0 || seconds > assisted * 60) {
    throw new RangeError('Среднее ожидание должно укладываться во время проверки.')
  }
  if (!Number.isFinite(extraSeconds) || extraSeconds < 0) {
    throw new RangeError('Укажите дополнительное ожидание в секундах.')
  }
  const assistedMinutes = assisted + extraSeconds / 60
  const result = estimate({...values, assisted: assistedMinutes})
  const waitSeconds = seconds + extraSeconds
  const costPerSecond = Number(values.volume) * 12 * Number(values.hourly) / 3600
  return {
    ...result,
    assistedMinutes,
    waitSeconds,
    annualWaitCost: costPerSecond * waitSeconds,
    annualLoss: costPerSecond * extraSeconds,
    breakEvenSeconds: costPerSecond > 0 ? seconds + base.yearBenefit / costPerSecond : null,
  }
}
