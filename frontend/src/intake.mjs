// Границы полей совпадают с проверкой на сервере в review/validation.py.
export const dealLimits = {amount: 9_999_999_999_999, payment_days: 3650, acceptance_days: 3650};

// Черновик допускает незаполненные поля и ведущие нули. Перед самой
// проверкой действуют более строгие пределы validTerm.
export function invalidDraftTerm(deal) {
  return Object.keys(dealLimits).find(key => typeof deal[key] === "string"
    ? !/^[0-9]{0,16}$/.test(deal[key])
    : !validTerm(key, deal[key]));
}

export function validTerm(key, raw) {
  return (typeof raw === "number" || (typeof raw === "string" && /^\d+$/.test(raw))) &&
    Number.isInteger(Number(raw)) && Number(raw) >= 1 && Number(raw) <= dealLimits[key];
}

// Сравниваем с редакцией, которую сервер уже подтвердил. При вводе число
// становится строкой, но ведущие нули должны оставаться в черновике.
export function matchesDraft(row, values, parent) {
  return row.parent_id === (parent ?? null) &&
    ["title", "contract", "template", "policy"].every(key => values[key] === row.inputs[key]) &&
    Object.keys(dealLimits).every(key => String(values.deal[key]) === String(row.inputs.deal[key]));
}

export function currentDraftError(failed, values, related) {
  if (!failed) return null;
  const {error} = failed;
  // Исправленный ввод можно сохранить снова. Конфликт ревизий нельзя
  // сбрасывать набором текста, иначе исчезнет кнопка сохранения копии.
  if (error.status === 400 && values !== failed.values) return null;
  if ([404, 409].includes(error.status) && related !== failed.related) return null;
  return error;
}

// Ручное сохранение и отправка проверки ждут ответа на автосохранение.
// Отказ для уже исправленного значения не должен отменять новое действие.
export async function waitForDraft(pending, values, related) {
  try {
    await pending.promise;
  } catch (error) {
    if (currentDraftError({...pending, error}, values, related)) throw error;
  }
}

export function importedTitle(filename) {
  return Array.from(filename.replace(/\.[^.]+$/, "")).slice(0, 180).join("");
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
