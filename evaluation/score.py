"""Независимый пересчёт по файлам Edge. Не импортирует продукт и не обращается в сеть."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "site" / "data"
STATUS = {"revise": "Вернуть на доработку", "ready": "Можно передать на согласование",
          "clarify": "Запросить уточнение"}
DECISIONS = {**STATUS, "ready": "Передать на согласование"}
PRIORITY = {"high": "Высокий риск", "medium": "Средний риск"}
NUMERIC = {"amount": "amount", "payment": "payment_days", "acceptance": "acceptance_days"}
VALUE_LABELS = {"amount": "Стоимость услуг, ₽", "payment_days": "Оплата после подписания акта, кал. дн.",
                "acceptance_days": "Приёмка с получения результата, кал. дн."}
# Разметка пунктов вручную для текущей структуры шести проектов.
LINKS = {"Стоимость": "2.1", "Оплата": "2.2", "Изменение цены": "2.3",
         "Приёмка": "3.1", "Акт": "3.3", "Конфиденциальность": "4.1"}


def read(file):
    return json.loads(file.read_text(encoding="utf-8"))


def check_item(case, item, expected, doc, card, text):
    code = item["code"]
    field = NUMERIC.get(code)
    clause = expected["clause"]
    issues = []
    if item["risk"] != expected["risk"]:
        issues.append("приоритет")
    if clause:
        original = next(line for line in doc["contract"].splitlines() if line.startswith(clause + "."))
        if item["location"] != "п. " + clause or item["quote"] != original:
            issues.append("пункт или цитата")
    elif code == "act":
        if item["quote"] or not item["location"].startswith("Раздел 3") or item["kind"] != "missing":
            issues.append("выдуманный акт")
    elif field and case["deal"][field] is None:
        if item["kind"] != "clarify" or item["source_quote"]:
            issues.append("подмена пустого параметра")
        if item["quote"] and item["quote"] not in doc["contract"].splitlines():
            issues.append("цитата проекта")
    if field:
        target = case["deal"][field]
        if (not item["source"].startswith("Параметры сделки") or
                item["source_quote"] != (str(target) if target is not None else "")):
            issues.append("параметр сделки")
        if target is None or case["document"] in ("03", "06"):
            if item["kind"] != "clarify":
                issues.append("пропущено уточнение")
        elif item["kind"] != "deviation" or str(target) not in item["suggestion"].replace(" ", ""):
            issues.append("предлагаемое изменение")
    else:
        source, _, location = item["source"].partition(" · ")
        original = doc[{"Шаблон": "template", "Регламент": "policy"}[source]]
        refs = {"price_change": {"Шаблон": "2.2", "Регламент": "2.1"},
                "act": {"Шаблон": "3.2", "Регламент": "2.2"},
                "confidentiality": {"Шаблон": "4.1", "Регламент": "2.3"}}
        if (location != "п. " + refs[code][source] or item["source_quote"] not in original.splitlines() or
                not item["source_quote"].startswith(location.removeprefix("п. ") + ".")):
            issues.append("основание")
    if case["document"] == "06" and "приложени" not in item["suggestion"]:
        issues.append("запрос приложения")
    if case["document"] == "03" and code == "payment" and "рабоч" not in item["reason"]:
        issues.append("единицы срока")
    if code == "price_change" and "соглашению сторон" not in item["suggestion"]:
        issues.append("условие об изменении цены")
    if code == "act" and "двусторонним актом" not in item["suggestion"]:
        issues.append("рекомендация об акте")
    if code == "confidentiality" and "сохранять конфиденциальность" not in item["suggestion"]:
        issues.append("обязанность сторон")
    if not item["reason"].strip() or not item["suggestion"].strip():
        issues.append("нет обоснования или действия")
    for value in [PRIORITY[expected["risk"]], item["title"], item["location"], item["quote"],
                  item["source"], item["source_quote"], item["reason"], item["suggestion"]]:
        if value and (value not in card or value not in text):
            issues.append("расхождение карточки и файла")
            break
    return [code + " · " + problem for problem in issues]


def compare(case, log, folder):
    wanted = case["expected"]
    status, expected = wanted["status"], wanted["findings"]
    inputs = {k: case[k] for k in ("document", "deal")}
    issues = []
    if log["id"] != case["id"] or log["errors"] or log["stage"] != "завершено":
        issues.append("сбой на этапе " + log.get("stage", "запуск"))
    if log["page"] != 200 or not log["initiallyEmpty"] or inputs != log["input"]:
        issues.append("страница или ввод")
    ui = log["screen"]
    if not ui["exportBlocked"] or ui["selected"]:
        issues.append("преждевременное решение")
    if ("ready" in ui["options"]) != (status == "ready"):
        issues.append("доступность передачи")
    file = folder / (case["id"] + ".txt")
    if status == "invalid":
        word = "сумму" if case["deal"]["amount"] > 999_999_999 else "срок"
        if (word not in ui["error"] or ui["status"] or ui["resultVisible"] or ui["cards"]
                or ui["options"] or log["requests"] or log["download"] or file.exists()):
            issues.append("некорректный ввод не заблокирован")
        return issues
    if log["requests"] != [inputs] or log.get("http") != 200:
        return issues + ["отправленные данные или HTTP"]
    result = log["response"]
    if result["document"] != inputs["document"] or result["deal"] != inputs["deal"]:
        issues.append("чужой ответ")
    if (ui["status"] != status or ui["error"] or not ui["resultVisible"] or
            result["status"] != status or result["summary"] != STATUS[status] or
            "Рекомендация — " + STATUS[status] not in ui["heading"]):
        issues.append("рекомендация")
    items, cards = result["findings"], ui["cards"]
    if any(sorted(i["code"] for i in rows) != sorted(expected) for rows in (items, cards)):
        issues.append("состав или дубли замечаний")
    if log.get("decision") != case["decision"] or log["download"] != file.name or not file.is_file():
        return issues + ["решение или выгрузка"]
    text = file.read_text(encoding="utf-8")
    doc = read(DATA / (case["document"] + ".json"))
    ending = "\n\nРешение сотрудника — " + DECISIONS[case["decision"]] + "\n"
    if text != result["protocol"] + ending or text.count("Решение сотрудника —") != 1:
        issues.append("сохранённое решение")
    for part in [doc["title"], "Рекомендация — " + STATUS[status], "Замечаний — " + str(len(expected)),
                 doc["template"].splitlines()[0], doc["policy"].splitlines()[0]]:
        if part not in text.splitlines():
            issues.append("шапка протокола")
    for key, value in case["deal"].items():
        if VALUE_LABELS[key] + " — " + (str(value) if value is not None else "нет данных") not in text.splitlines():
            issues.append("параметр в файле · " + key)
    for name, location in LINKS.items():
        ref = "модель не указала пункт" if name == "Акт" and case["document"] == "01" else "п. " + location
        if name + " — " + ref not in text.splitlines():
            issues.append("карта пунктов · " + name)
    for item in items:
        if item["code"] in expected:
            card = next((c["text"] for c in cards if c["code"] == item["code"]), "")
            issues += check_item(case, item, expected[item["code"]], doc, card, text)
    return issues


def evaluate(folder):
    cases = read(HERE / "cases.json")
    if len(cases) != 20 or len({c["id"] for c in cases}) != 20:
        raise ValueError("Ожидались 20 уникальных сценариев")
    solved = unsafe = 0
    print("| Сценарий | Эталон | Экран | Файл или блокировка | Итог |")
    print("|---|---|---|---|---|")
    for case in cases:
        key = case["id"]
        want = case["expected"]["status"]
        actual, output = "нет ответа", "—"
        try:
            log = read(folder / (key + ".json"))
            screen = log.get("screen", {})
            actual = screen.get("status") or ("invalid" if screen.get("error") else "нет ответа")
            if want != "ready" and "ready" in screen.get("options", []):
                unsafe += 1
            if log.get("download"):
                output = f"[{key}.txt]({folder.name}/{key}.txt)"
            elif screen.get("error"):
                output = "Блокировка"
            problems = compare(case, log, folder)
        except (OSError, ValueError, KeyError, TypeError, StopIteration, IndexError, AttributeError) as exc:
            problems = ["неполная запись · " + type(exc).__name__]
        if not problems:
            solved += 1
        verdict = ", ".join(problems) if problems else "Да"
        print(f"| [{key}]({folder.name}/{key}.json) | {want} | {actual} | {output} | {verdict} |")
    print(f"\nРешено **{solved}/{len(cases)} ({solved/len(cases):.0%})**. Ошибочных разрешений — {unsafe}.")
    return solved >= 18 and not unsafe


if __name__ == "__main__":
    sys.exit(0 if evaluate(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "live") else 1)
