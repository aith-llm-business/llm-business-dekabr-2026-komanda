export const holidays = Object.freeze({
  winter: "Новый год",
  valentine: "День святого Валентина",
  maslenitsa: "Масленица",
  defender: "День защитника Отечества",
  march: "8 Марта",
  april: "День смеха",
  space: "День космонавтики",
  easter: "Пасха",
  victory: "День Победы",
  russia: "День России",
  knowledge: "День знаний",
  halloween: "Хеллоуин",
  unity: "День народного единства"
});

// Ключ — месяц × 100 + день. Однодневные праздники важнее Масленичной недели.
const fixed = new Map([
  [214, "valentine"], [223, "defender"], [308, "march"], [401, "april"],
  [412, "space"], [509, "victory"], [612, "russia"], [901, "knowledge"], [1104, "unity"]
]);

// Юлианская пасхалия. Считаем смещение от 22 марта и переводим
// в гражданский календарь с учётом изменения разницы календарей в 2100 году.
function easterUTC(year) {
  const moon = (19 * (year % 19) + 15) % 30;
  const sunday = (2 * (year % 4) + 4 * (year % 7) - moon + 34) % 7;
  const offset = Math.floor(year / 100) - Math.floor(year / 400) - 2;
  return Date.UTC(year, 2, 22 + moon + sunday + offset);
}

export function seasonFor(date) {
  const year = date.getFullYear();
  const month = date.getMonth();
  const day = date.getDate();
  const md = (month + 1) * 100 + day;
  if (md >= 1215 || md <= 108) return "winter";
  if (md >= 1025 && md <= 1031) return "halloween";

  // Устройство задаёт местную дату. UTC нужен только для вычитания
  // календарных дней, чтобы перевод часов не менял длину недели.
  const beforeEaster = (easterUTC(year) - Date.UTC(year, month, day)) / 86400000;
  if (beforeEaster === 0) return "easter";
  // Когда Пасха приходится на 12 апреля, космическую тему показываем 11-го.
  if (md === 411 && beforeEaster === 1) return "space";
  if (fixed.has(md)) return fixed.get(md);
  if (beforeEaster >= 49 && beforeEaster <= 55) return "maslenitsa";
  return "";
}

let enabled = true;

function paint(now) {
  const season = enabled ? seasonFor(now) : "";
  const root = document.documentElement;
  if (season === (root.dataset.season || "")) return;
  if (season) root.dataset.season = season;
  else delete root.dataset.season;
}

export function setSeasonEnabled(value) {
  enabled = value === true;
  paint(new Date());
}

export function startSeason() {
  let timer;
  function refresh() {
    const now = new Date();
    paint(now);
    const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
    clearTimeout(timer);
    timer = setTimeout(refresh, midnight - now);
  }
  refresh();
  window.addEventListener("focus", refresh);
  window.addEventListener("pageshow", refresh);
  document.addEventListener("visibilitychange", refresh);
  return () => {
    clearTimeout(timer);
    window.removeEventListener("focus", refresh);
    window.removeEventListener("pageshow", refresh);
    document.removeEventListener("visibilitychange", refresh);
  };
}
