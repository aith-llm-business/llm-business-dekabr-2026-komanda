import assert from 'node:assert/strict'
import test from 'node:test'
import {defaults, estimate, invalidFields, sensitivity, waitScenario} from '../src/economics.mjs'

test('Сценарный пример сходится с ручным расчётом за 12 месяцев', () => {
  const result = estimate(defaults)
  assert.equal(result.manualCost, 375)
  assert.equal(result.reviewCost, 150)
  assert.equal(result.assistedCost, 151.5 + 4000 / 120)
  assert.equal(result.savedHours, 30)
  assert.equal(result.monthlyBenefit, 22820)
  assert.equal(result.yearCost, 200160)
  assert.equal(result.yearBenefit, 123840)
  assert.equal(result.roi, 123840 / 200160)
  assert.equal(result.payback, 150000 / 22820)
  assert.equal(result.threshold, 74)
})

test('Минимальный объём покрывает расходы первого года', () => {
  const items = [defaults, {...defaults, setup: 120000, support: 0, hourly: 600, compute: 0, manual: 30, assisted: 10}]
  for (const params of items) {
    const {threshold} = estimate(params)
    assert.ok(estimate({...params, volume: threshold}).yearBenefit >= 0)
    assert.ok(estimate({...params, volume: threshold - 1}).yearBenefit < 0)
  }
  assert.equal(estimate(items[1]).threshold, 50)
})

test('Если проверка занимает больше времени, окупаемость отсутствует', () => {
  const result = estimate({...defaults, assisted: 30})
  assert.equal(result.payback, null)
  assert.equal(result.threshold, null)
  assert.ok(result.savedHours < 0 && result.roi < 0)
})

test('При нулевых вложениях ROI не определён, прибыль есть сразу', () => {
  const result = estimate({...defaults, setup: 0, support: 0, compute: 0})
  assert.equal(result.roi, null)
  assert.equal(result.payback, 0)
  assert.equal(result.threshold, 1)
})

test('Невалидные данные исключены из вычислений', () => {
  for (const value of [0, -1, 0.5, ' ', NaN, Infinity, null, false, undefined]) {
    assert.throws(() => estimate({...defaults, volume: value}), RangeError)
  }
  assert.deepEqual(invalidFields({...defaults, support: '', assisted: '15', compute: -0.5}).map(f => f.id),
    ['compute', 'support'])
})

test('Чувствительность меняет по одной переменной и не выходит за границы', () => {
  const scenarios = sensitivity(defaults)
  assert.deepEqual(scenarios.map(s => s.volume), [90, 120, 120, 120, 150])
  assert.deepEqual(scenarios.map(s => s.assisted), [10, 15, 10, 5, 10])
  assert.equal(scenarios[2].yearBenefit, estimate(defaults).yearBenefit)
  assert.equal(sensitivity({...defaults, assisted: 3})[3].assisted, 0)
  assert.equal(sensitivity({...defaults, volume: 1})[0].volume, 1)
})

test('Замер входит в общее время, ожидание не вычитается второй раз', () => {
  const values = {...defaults, assisted:'10', volume:'120', hourly:'900'}
  const base = estimate(values)
  for (const seconds of [0, 3.75, 120, 600]) {
    const scenario = waitScenario(values, seconds)
    for (const [field, value] of Object.entries(base)) assert.equal(scenario[field], value)
    assert.equal(scenario.waitSeconds, seconds)
    assert.equal(scenario.annualWaitCost, seconds * 360)
    assert.equal(scenario.annualLoss, 0)
    assert.equal(scenario.breakEvenSeconds, seconds + 344)
  }
  assert.equal(values.assisted, '10')
})

test('Ожидание на минуту дольше снижает годовой эффект ровно на стоимость 24 часов', () => {
  const result = waitScenario(defaults, 4.5, 60)
  assert.equal(result.waitSeconds, 64.5)
  assert.equal(result.assistedMinutes, 11)
  assert.equal(result.annualWaitCost, 23220)
  assert.equal(result.annualLoss, 21600)
  assert.equal(result.yearBenefit, 102240)
  assert.equal(result.roi, 102240 / 200160)
  assert.equal(result.payback, 150000 / 21020)
  assert.equal(result.breakEvenSeconds, 348.5)
  assert.equal(waitScenario(defaults, 4.5, 300).yearBenefit, 15840)
})

test('При базовых затратах запас ровно 344 с на договор и зависит от объёма', () => {
  const atLimit = waitScenario(defaults, 3.25, 344)
  assert.equal(atLimit.waitSeconds, atLimit.breakEvenSeconds)
  assert.ok(Math.abs(atLimit.yearBenefit) < 1e-8)
  assert.ok(waitScenario(defaults, 3.25, 343).yearBenefit > 0)
  assert.ok(waitScenario(defaults, 3.25, 345).yearBenefit < 0)
  assert.ok(waitScenario({...defaults, volume:90}, 3.25).breakEvenSeconds < atLimit.breakEvenSeconds)
  assert.ok(waitScenario({...defaults, volume:40}, 3.25).breakEvenSeconds < 0)
})

test('Нулевая ставка, отсутствие вложений и недопустимые длительности', () => {
  const free = waitScenario({...defaults, hourly:0}, 3, 60)
  assert.equal(free.annualLoss, 0)
  assert.equal(free.breakEvenSeconds, null)
  assert.equal(free.payback, null)
  assert.equal(waitScenario({...defaults, compute:0, setup:0, support:0}, 3, 60).payback, 0)
  for (const invalid of [-1, null, false, undefined, '5', NaN, Infinity, 601]) {
    assert.throws(() => waitScenario(defaults, invalid), RangeError)
  }
  for (const invalid of [-1, null, false, '5', NaN, Infinity, 86400]) {
    assert.throws(() => waitScenario(defaults, 3, invalid), RangeError)
  }
})
