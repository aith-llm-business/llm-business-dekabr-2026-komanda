export const kindLabels = {
  deviation:"Несоответствие", missing:"Отсутствует обязательное условие",
  conflict:"Противоречие", clarify:"Нужно уточнить", unknown:"Тип не указан",
};
export const riskLabels = {
  high:"Высокий риск", medium:"Средний риск", low:"Низкий риск", unknown:"Риск не указан",
};
export const stateLabels = {accepted:"Принято", dismissed:"Отклонено", pending:"Ожидает решения"};

// Старая пометка «Нужно уточнить» просит решения, но не определяет тип или риск.
export function findingKind({kind}) {
  return Object.hasOwn(kindLabels,kind) ? kind : "unknown";
}

export function findingRisk({severity, risk=severity}) {
  return Object.hasOwn(riskLabels,risk) ? risk : "unknown";
}

export function legacyRequest(item) {
  return findingKind(item)==="unknown" && item.severity==="clarify" ? kindLabels.clarify : "";
}

// Даже у отсутствующего условия предложением может быть запрос сотруднику.
export function proposalLabel(item) {
  return item.severity==="clarify" || item.kind==="clarify" || item.kind==="conflict"
    ? "Что уточнить" : "Предлагаемая правка";
}

export const allFindings = {kind:"all", risk:"all", pendingOnly:false};

export function matchesFinding(item, {kind,risk,pendingOnly}) {
  return (kind==="all" || kind===findingKind(item)) &&
    (risk==="all" || risk===findingRisk(item)) &&
    (!pendingOnly || item.status==="pending");
}

export function filterOptions(findings,filters,field) {
  const labels = field==="kind" ? kindLabels : riskLabels;
  const value = field==="kind" ? findingKind : findingRisk;
  const otherFilters = {...filters,[field]:"all"};
  const counts = new Map();
  for (const item of findings) {
    const key = value(item);
    // Оставляем доступными и пустые сочетания, чтобы можно было менять фильтры в любом порядке.
    counts.set(key,(counts.get(key) || 0) + Number(matchesFinding(item,otherFilters)));
  }
  return Object.entries(labels).filter(([key])=>counts.has(key))
    .map(([key,title])=>({key,title,count:counts.get(key)}));
}
