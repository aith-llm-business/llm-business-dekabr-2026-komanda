import assert from 'node:assert/strict'
import test from 'node:test'
import {holidays, seasonFor, setSeasonEnabled, startSeason} from '../src/season.mjs'

test('Новый год начинается 15 декабря и заканчивается после 8 января', () => {
  for (const year of [2026, 2027, 2028]) {
    assert.equal(seasonFor(new Date(year, 11, 14, 23, 59, 59)), '')
    assert.equal(seasonFor(new Date(year, 11, 15)), 'winter')
    assert.equal(seasonFor(new Date(year, 11, 31)), 'winter')
    assert.equal(seasonFor(new Date(year + 1, 0, 1)), 'winter')
    assert.equal(seasonFor(new Date(year + 1, 0, 8, 23, 59, 59)), 'winter')
    assert.equal(seasonFor(new Date(year + 1, 0, 9)), '')
  }
})

test('Хеллоуин длится с 25 по 31 октября по местному времени', () => {
  assert.equal(seasonFor(new Date(2026, 9, 24, 23, 59, 59)), '')
  assert.equal(seasonFor(new Date(2026, 9, 25)), 'halloween')
  assert.equal(seasonFor(new Date(2026, 9, 31, 23, 59, 59)), 'halloween')
  assert.equal(seasonFor(new Date(2026, 10, 1)), '')
  assert.equal(seasonFor(new Date(2028, 1, 29)), '')
})

function openPage(t, now, storage) {
  t.mock.timers.enable({apis: ['Date', 'setTimeout'], now: now.getTime()})
  const dataset = {theme: 'dark'}
  globalThis.document = Object.assign(new EventTarget(), {documentElement: {dataset}})
  globalThis.window = Object.assign(new EventTarget(), {localStorage: storage})
  const stop = startSeason()
  t.after(() => {
    stop()
    delete globalThis.window
    delete globalThis.document
  })
  return dataset
}

test('Смена дня и возврат из спящего режима сохраняют тёмную тему', t => {
  const root = openPage(t, new Date(2026, 11, 14, 23, 59, 59), {getItem: () => null})
  assert.deepEqual(root, {theme: 'dark'})
  t.mock.timers.tick(1000)
  assert.deepEqual(root, {theme: 'dark', season: 'winter'})
  t.mock.timers.setTime(new Date(2027, 0, 9).getTime())
  document.dispatchEvent(new Event('visibilitychange'))
  assert.deepEqual(root, {theme: 'dark'})
})

test('Старое значение браузера не отключает календарь другой учётной записи', t => {
  const root = openPage(t, new Date(2026, 9, 31), {getItem: () => 'off'})
  assert.equal(root.season, 'halloween')
  setSeasonEnabled(false)
  window.dispatchEvent(new Event('pageshow'))
  assert.equal(root.season, undefined)
  setSeasonEnabled(true)
  assert.equal(root.season, 'halloween')
})

test('При запрете записи выбор сохраняется в открытой вкладке', t => {
  const root = openPage(t, new Date(2026, 11, 18), {
    getItem: () => 'auto',
    setItem() { throw new Error('Запись запрещена') }
  })
  setSeasonEnabled(false)
  window.dispatchEvent(new Event('focus'))
  assert.equal(root.season, undefined)
  setSeasonEnabled(true)
  assert.equal(root.season, 'winter')
})


test('Каждый из девяти однодневных праздников начинается в местную полночь', () => {
  for (const [month, day, id] of [
    [2,14,'valentine'], [2,23,'defender'], [3,8,'march'], [4,1,'april'], [4,12,'space'],
    [5,9,'victory'], [6,12,'russia'], [9,1,'knowledge'], [11,4,'unity']
  ]) {
    assert.equal(seasonFor(new Date(2027, month-1, day, 0, 0, 0, -1)), '')
    assert.equal(seasonFor(new Date(2027, month-1, day)), id)
    assert.equal(seasonFor(new Date(2027, month-1, day, 23, 59, 59, 999)), id)
    assert.notEqual(seasonFor(new Date(2027, month-1, day+1)), id)
  }
})

test('Православная Пасха вычисляется ежегодно с учётом разницы календарей', () => {
  for (const [year,month,day] of [
    [2024,5,5],[2025,4,20],[2026,4,12],[2027,5,2],[2028,4,16],[2029,4,8],[2030,4,28],[2100,5,2]
  ]) {
    assert.equal(seasonFor(new Date(year,month-1,day)), 'easter')
    assert.notEqual(seasonFor(new Date(year,month-1,day-1)), 'easter')
    assert.notEqual(seasonFor(new Date(year,month-1,day+1)), 'easter')
  }
})

test('Масленица длится с понедельника по воскресенье и может пересекать границу месяца', () => {
  assert.equal(seasonFor(new Date(2025,1,23)), 'defender')
  for(let i=0; i<7; i++) assert.equal(seasonFor(new Date(2025,1,24+i)), 'maslenitsa')
  assert.equal(seasonFor(new Date(2025,2,3)), '')
  assert.equal(seasonFor(new Date(2026,1,15)), '')
  assert.equal(seasonFor(new Date(2026,1,16)), 'maslenitsa')
  assert.equal(seasonFor(new Date(2026,1,22)), 'maslenitsa')
})

test('Оформления не накладываются друг на друга при совпадении дат', () => {
  assert.equal(seasonFor(new Date(2026,3,11)), 'space')
  assert.equal(seasonFor(new Date(2026,3,12)), 'easter')
  assert.equal(seasonFor(new Date(2027,3,11)), '')
  for (const [year,month,day,id] of [[2027,3,8,'march'],[2028,2,23,'defender'],[2029,2,14,'valentine']]) {
    assert.equal(seasonFor(new Date(year,month-1,day)), id)
    assert.equal(seasonFor(new Date(year,month-1,day+1)), 'maslenitsa')
  }
})

test('В каждом году с 2024 по 2100 отображаются все 13 праздников', () => {
  const keys = Object.keys(holidays).sort()
  assert.equal(keys.length,13)
  for (let year=2024; year<=2100; year++) {
    const found = new Set()
    for (let day=new Date(year,0,1); day.getFullYear()===year; day.setDate(day.getDate()+1)) {
      const current = seasonFor(day)
      if (current) found.add(current)
    }
    assert.deepEqual([...found].sort(),keys,String(year))
  }
})

test('Старая ручная тема игнорируется, календарь меняется в полночь', t => {
  const root = openPage(t, new Date(2027,2,7,23,59,59), {getItem: () => 'space'})
  assert.equal(root.season, undefined)
  t.mock.timers.tick(1000)
  assert.equal(root.season, 'march')
  assert.equal(root.theme, 'dark')
})
