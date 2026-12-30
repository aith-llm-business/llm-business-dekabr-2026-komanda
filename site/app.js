'use strict';

const byId = id => document.getElementById(id);
const tabs = Array.from(document.querySelectorAll('[role=tab]'));
const fields = ['amount', 'payment_days', 'acceptance_days'].map(byId);
const picker = byId('document');
const result = byId('result');
const viewer = byId('viewer');
const modal = byId('modal');
const check = byId('check');
const decisions = {
  revise: 'Вернуть на доработку',
  clarify: 'Запросить уточнение',
  ready: 'Передать на согласование',
};
const kinds = {
  clarify: 'Нужно уточнить', conflict: 'Противоречие',
  deviation: 'Несоответствие', missing: 'Условие отсутствует',
};
const risks = { high: 'Высокий риск', medium: 'Средний риск', low: 'Низкий риск' };
const documents = new Map();
let activeRequest;

function element(tag, value = '', className = '') {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = value;
  return node;
}

function sourcePage(key, highlight) {
  const sheet = element('article', '', 'paper');
  const [title, ...lines] = documents.get(picker.value)[key].split('\n');
  sheet.append(element('h3', title));
  for (const text of lines.filter(Boolean)) {
    const tag = /^\d+\.\s/.test(text) ? 'h4' : 'p';
    const line = element(tag, text);
    if (highlight && text.includes(highlight)) line.className = 'marked';
    sheet.append(line);
  }
  return sheet;
}

function showTab(tab) {
  for (const item of tabs) {
    item.setAttribute('aria-selected', String(item === tab));
    item.tabIndex = item === tab ? 0 : -1;
  }
  viewer.setAttribute('aria-labelledby', tab.id);
  if (documents.has(picker.value)) viewer.replaceChildren(sourcePage(tab.id));
  viewer.scrollTop = 0;
}

tabs.forEach((tab, index) => {
  tab.addEventListener('click', () => showTab(tab));
  tab.addEventListener('keydown', event => {
    const positions = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: tabs.length - 1 };
    if (!Object.hasOwn(positions, event.key)) return;
    event.preventDefault();
    const next = tabs[(positions[event.key] + tabs.length) % tabs.length];
    showTab(next);
    next.focus();
  });
});

function openDialog(title, body) {
  byId('dialog-title').textContent = title;
  const panel = byId('dialog-body');
  panel.replaceChildren(body);
  modal.showModal();
  panel.scrollTop = 0;
  panel.querySelector('.marked')?.scrollIntoView({ block: 'center' });
}

byId('expand').addEventListener('click', () => {
  const key = viewer.getAttribute('aria-labelledby');
  openDialog(byId(key).textContent.trim(), sourcePage(key));
});
byId('help').addEventListener('click', () => {
  openDialog('Как пользоваться', byId('guide').content.cloneNode(true));
});

function evidence(title, quote, key) {
  const block = element('div', '', 'evidence');
  block.append(element('h4', title), element('p', quote || 'Текст условия не найден.'));
  if (key) {
    const link = element('button', 'Открыть источник', 'link');
    link.type = 'button';
    link.addEventListener('click', () => openDialog(title, sourcePage(key, quote)));
    block.append(link);
  }
  return block;
}

function findingCard(item, doc) {
  const card = element('article', '', 'pane finding');
  card.dataset.code = item.code;
  const tags = element('div', '', 'tags');
  tags.append(element('span', risks[item.risk], item.risk), element('span', kinds[item.kind]));
  const quotes = element('div', '', 'quotes');
  const source = item.source_quote && ['template', 'policy'].find(
    key => doc[key].split('\n').includes(item.source_quote)
  );
  quotes.append(
    evidence('Договор · ' + item.location, item.quote, 'contract'),
    evidence(item.source, item.source_quote || 'Значение не указано.', source)
  );
  const action = element('p', '', 'suggestion');
  action.append(element('strong', 'Предложение'), item.suggestion);
  card.append(tags, element('h3', item.title), element('p', item.reason), quotes, action);
  return card;
}

function download(report, decision) {
  if (!Object.hasOwn(decisions, decision) || (decision === 'ready' && report.status !== 'ready')) return;
  const text = report.protocol + '\n\nРешение сотрудника — ' + decisions[decision] + '\n';
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
  link.download = 'Сверка-протокол-' + report.document + '.txt';
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 15000);
}

function decisionPanel(report) {
  const panel = element('div', '', 'decision');
  const label = element('label', 'Ваше решение');
  label.htmlFor = 'decision';
  const choice = element('select');
  choice.id = 'decision';
  choice.add(new Option('Выберите решение', ''));
  for (const [value, text] of Object.entries(decisions)) {
    if (value !== 'ready' || report.status === 'ready') choice.add(new Option(text, value));
  }
  const wrap = element('div', '', 'select');
  wrap.append(choice);
  const save = element('button', 'Скачать протокол (.txt)', 'primary');
  save.id = 'export';
  save.type = 'button';
  save.disabled = true;
  choice.addEventListener('change', () => { save.disabled = !choice.value; });
  save.addEventListener('click', () => download(report, choice.value));
  panel.append(label, wrap, save);
  return panel;
}

function display(report) {
  const doc = documents.get(report.document);
  const box = element('div', '', 'pane summary');
  box.dataset.status = report.status;
  const intro = element('div');
  intro.append(
    element('p', doc.title, 'caption'),
    element('h2', 'Результат проверки'),
    element('p', 'Рекомендация — ' + report.summary),
    element('strong', 'Замечаний — ' + report.findings.length, 'count')
  );
  box.append(intro, decisionPanel(report));
  const cards = report.findings.map(item => findingCard(item, doc));
  const back = element('button', 'Вернуться к договору ↑', 'link');
  back.type = 'button';
  back.addEventListener('click', () => {
    picker.focus({ preventScroll: true });
    byId('setup').scrollIntoView({ block: 'start' });
  });
  result.replaceChildren(box, ...cards, back);
  result.hidden = false;
  byId('notice').textContent = report.summary;
  result.focus({ preventScroll: true });
  result.scrollIntoView({ block: 'start' });
}

function setBusy(busy) {
  check.disabled = busy;
  check.querySelector('span').textContent = busy ? 'Сверяем условия…' : 'Проверить договор';
  result.setAttribute('aria-busy', String(busy));
}

function showError(message) {
  const error = byId('error');
  error.textContent = message;
  error.hidden = !message;
}

function resetResult() {
  activeRequest?.abort();
  activeRequest = null;
  setBusy(false);
  result.hidden = true;
  result.replaceChildren();
  byId('notice').textContent = '';
  showError('');
  fields.forEach(field => field.removeAttribute('aria-invalid'));
}

function selectDocument() {
  resetResult();
  const doc = documents.get(picker.value);
  for (const field of fields) field.value = doc.deal[field.id] ?? '';
  showTab(byId('contract'));
}
picker.addEventListener('change', selectDocument);
fields.forEach(field => field.addEventListener('input', resetResult));

async function request(options) {
  const response = await fetch('/api/review', {
    cache: 'no-store', ...options,
    signal: AbortSignal.any([options.signal, AbortSignal.timeout(30000)]),
  });
  if (response.status === 400) {
    const { error } = await response.json();
    throw new RangeError(error || 'Проверьте параметры сделки.');
  }
  if (!response.ok) throw new Error('HTTP ' + response.status);
  return response.json();
}

byId('setup').addEventListener('submit', async event => {
  event.preventDefault();
  if (check.disabled || !documents.has(picker.value)) return;
  resetResult();
  const deal = {};
  for (const field of fields) {
    if (!field.validity.valid) {
      field.setAttribute('aria-invalid', 'true');
      showError(field.id === 'amount'
        ? 'Укажите сумму в целых рублях от 1 до 999 999 999 или оставьте поле пустым.'
        : 'Укажите срок в целых днях от 1 до 365 или оставьте поле пустым.');
      field.focus();
      return;
    }
    deal[field.id] = field.value === '' ? null : field.valueAsNumber;
  }
  const current = new AbortController();
  activeRequest = current;
  setBusy(true);
  try {
    const report = await request({
      method: 'POST', signal: current.signal,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ document: picker.value, deal }),
    });
    if (current === activeRequest) display(report);
  } catch (error) {
    if (current === activeRequest) {
      showError(error instanceof RangeError ? error.message :
        'Не удалось проверить договор. Параметры сохранены в форме. Повторите проверку.');
    }
  } finally {
    if (current === activeRequest) {
      activeRequest = null;
      setBusy(false);
    }
  }
});

async function loadDocuments() {
  byId('retry').hidden = true;
  showError('');
  const current = new AbortController();
  activeRequest = current;
  try {
    const payload = await request({ signal: current.signal });
    const options = payload.documents.map(doc => {
      documents.set(doc.id, doc);
      const number = doc.title.match(/№.*/)?.[0] || doc.title;
      return new Option(number + ' · ' + doc.label, doc.id);
    });
    picker.replaceChildren(...options);
    selectDocument();
    byId('fields').disabled = false;
    byId('expand').disabled = false;
  } catch {
    byId('retry').hidden = false;
    viewer.replaceChildren(element('p', 'Документы недоступны.'));
    picker.replaceChildren(new Option('Нет данных', ''));
    showError('Не удалось загрузить учебные договоры. Проверьте подключение и повторите попытку.');
  }
}
byId('retry').addEventListener('click', loadDocuments);
loadDocuments();
