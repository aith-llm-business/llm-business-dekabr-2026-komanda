// Границы полей совпадают с проверкой на сервере в review/validation.py.
export const dealLimits = {amount: 9_999_999_999_999, payment_days: 3650, acceptance_days: 3650};

export function validTerm(key, raw) {
  return (typeof raw === "number" || (typeof raw === "string" && /^\d+$/.test(raw))) &&
    Number.isInteger(Number(raw)) && Number(raw) >= 1 && Number(raw) <= dealLimits[key];
}

// Это только подсказка для интерфейса. Сервер самостоятельно сверяет отпечаток
// всего комплекта, даже когда в запросе уже есть подтверждение сотрудника.
export function allowedExample(values, examples) {
  if (!Array.isArray(examples) || !values?.deal) return false;
  return examples.some(example => example?.deal &&
    ["title", "contract", "template", "policy"].every(key =>
      typeof values[key] === "string" && values[key] === example[key]) &&
    Object.keys(dealLimits).every(key =>
      validTerm(key, values.deal[key]) && Number(values.deal[key]) === example.deal[key]));
}
