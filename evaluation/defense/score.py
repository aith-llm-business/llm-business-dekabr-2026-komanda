"""Пересчёт по сохранённым прогнозам. Сетевых вызовов здесь нет."""
from decimal import Decimal
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from statistics import median
from unittest.mock import patch
from zipfile import ZipFile

from evaluation.metrics import CODES, summarize
from evaluation.run import read_cases, digest, fingerprint, save_json
from evaluation.stage9.current import ROOT, SOURCE, measure
from evaluation.defense import release
from evaluation.defense.remote import MODELS, charge, SET_HASH, CODE_HASH
from evaluation.defense.direct import Z_HASH
from evaluation.defense.numbering import ELIGIBLE, PEERS
from review import llm, scope
from review.retrieval import LABELS, clauses, select_lines

BASE = Path(__file__).parent
Z_CODE = "d628e17d229615965140b8e6a5cadedd8c41a6939ee68c80899fa6e7e5594b38"
NAMES = {
    "baseline":"Ключевые слова", "rules":"Правила",
    "qwen3-1.7b":"Qwen3 1.7B + правила", "qwen3.5-4b":"Qwen3.5 4B + правила",
    MODELS[0]:"Qwen4 35B", MODELS[1]:"DeepSeek V4.1 Flash",
}
FINANCIAL = {"price_change", "payment", "amount"}


def load(name):
    return json.loads((BASE / name).read_bytes())


def quantile(values, q):
    return sorted(values)[ceil(q * len(values)) - 1] if values else None


def anchors(item, gold):
    """Проверяем раздельно договор и выбранное требование. Ни одного нечёткого совпадения."""
    def exact(label, location, quote):
        g = gold.get(label)
        if not g:
            return False
        return (location == f'п. {g["point"]}' and
                quote == f'{g["point"]}. {g["quote"]}')
    loc = exact("contract", item["location"], item["quote"]) if gold["contract"] else (
        item["quote"] == "" and (item["location"] == "Весь договор" or item["location"].startswith("Раздел ")))
    source, _, name = item["source"].partition(" · ")
    if source == LABELS["deal"]:
        link = gold.get("deal")
        basis = bool(link and item["source_quote"] == str(link["value"]) and (
            name == link["field"] or name.startswith({"amount":"стоимость услуг", "payment_days":"срок оплаты",
                                                     "acceptance_days":"срок приёмки"}[link["field"]])))
    else:
        basis = any(source == LABELS[k] and exact(k, name, item["source_quote"]) for k in ("template", "policy"))
    return loc, basis


def score(cases, predictions, evidence, method):
    if [r["id"] for r in predictions] != [c["id"] for c in cases]:
        raise ValueError("Разные договоры или порядок")
    baseline = method == "baseline"
    m = summarize(predictions)
    typed = critical = empty_fp = empty_count = 0
    cited = found = quoted = missing = correct_missing = grounded = 0
    errors, flags = [], []
    for case, row in zip(cases, predictions, strict=True):
        expected = case["expected"]
        gold, chosen = set(expected), set(row["predicted"])
        if gold != set(row["expected"]) or not chosen <= set(CODES):
            raise ValueError("Нарушена разметка")
        if not gold:
            empty_count += 1
            empty_fp += bool(chosen)
        critical += len((gold - chosen) & FINANCIAL)
        diff = set(row["clarifications"]) ^ {c for c in gold if expected[c]["kind"] == "clarify"}
        typed += int(chosen == gold and not diff)
        refs = {item["code"]:item for item in row["evidence"]}
        if not baseline and set(refs) & set(CODES) != chosen:
            raise ValueError("Состав отчёта расходится с прогнозом")
        off_location, off_source = [], []
        for code in sorted(gold):
            mark = evidence[case["id"]][code]
            cited += bool(mark["contract"])
            missing += not mark["contract"]
            if code not in refs:
                continue
            loc, basis = anchors(refs[code], mark)
            if mark["contract"]:
                found += 1
                quoted += loc
            else:
                correct_missing += loc and basis
            grounded += loc and basis
            if not loc:
                off_location.append(code)
            if not basis:
                off_source.append(code)
        if chosen != gold or (not baseline and (diff or off_location or off_source)):
            errors.append(dict(id=case["id"], missed=sorted(gold-chosen), extra=sorted(chosen-gold),
                               kind=[] if baseline else sorted(diff & gold & chosen),
                               point=off_location, source=off_source))
        if row.get("failure"):
            flags.append(row["id"])
    durations = [r["ms"] for r in predictions]
    return dict(name=NAMES[method], count=len(cases), n_true=sum(len(c["expected"]) for c in cases),
                **{k:m[k] for k in ("tp","fp","fn","tn","precision","recall","f1","by_code")},
                exact=round(m["exact_match"]*len(cases)), typed=None if baseline else typed, financial_fn=critical,
                clean=empty_count, clean_fp=empty_fp, calls_fallback=flags, errors=errors,
                quoted=None if baseline else quoted, found=found, cited=cited, missing=missing,
                correct_missing=correct_missing, grounded=None if baseline else grounded,
                p50_ms=median(durations), p95_ms=quantile(durations,.95), first_ms=durations[0])


def local_methods(series, cases):
    result = []
    sha, code = (SET_HASH, CODE_HASH) if series=="y" else (Z_HASH,Z_CODE)
    for path in (f"first-{series}.json",f"first-{series}-4b.json"):
        data = load(path)
        cfg = data["configuration"]
        if (cfg["file_sha256"] != sha or cfg["code_sha256"] != code
                or digest(cases) != cfg["dataset_sha256"]):
            raise ValueError(f"{path} — другая выборка или сборка")
        # После остановки сохранился полный блок 1.7B, 4B выполнен отдельным процессом.
        ids = [m["id"] for m in data["methods"]]
        second = path.endswith("-4b.json")
        if ids != ["baseline","rules","qwen3.5-4b" if second else "qwen3-1.7b"] or second and not data["complete"]:
            raise ValueError(f"{path} — неполный набор методов")
        for method in data["methods"]:
            if second and method["id"] in ("rules","baseline"):
                continue
            if method["id"] in ("baseline","rules"):
                if len(method["cases"]) != len(cases):
                    raise ValueError("Не все договоры проверены")
            else:
                if cfg["model_sha256"][method["id"]] != llm.MODELS[method["id"]]["sha256"]:
                    raise ValueError("Веса отличаются")
                if len(method["repeats"]) != 3:
                    raise ValueError("Неполные повторы локальной модели")
            result.append((method["id"], method["cases"], method["repeats"]))
    if tuple(x[0] for x in result) != tuple(NAMES)[:4]:
        raise ValueError("Неполный прогон локальных моделей")
    return result


def combined(series):
    """Два журнала с одинаковой сборкой и данными. Раздельные замеры времени сохранены."""
    data = load(f"first-{series}.json")
    other = load(f"first-{series}-4b.json")
    cases = read_cases(BASE.parent/f"series_{series}"/"first-pass.json")
    local_methods(series, cases)
    if any([r["evidence"] for r in one["cases"]] != [r["evidence"] for r in two["cases"]]
           for one,two in zip(data["methods"][:2],other["methods"][:2],strict=True)):
        raise ValueError("Разные контрольные предсказания")
    data["configuration"]["model_sha256"].update(other["configuration"]["model_sha256"])
    data["methods"].append(other["methods"][-1])
    from evaluation.stage9.current import compare
    data["paired"] = compare(data["methods"][1],data["methods"][2:])
    data.update(complete=True, finished_at=other["finished_at"],
                journals=[f"first-{series}.json",f"first-{series}-4b.json"])
    return data


def api_methods(series, cases):
    log = load("paired-y.json" if series=="y" else "direct-z.json")
    if log["dataset"] != (SET_HASH if series=="y" else Z_HASH):
        raise ValueError("Другая выборка")
    for model in MODELS:
        events = [e for e in log["events"] if e["model"] == model and e.get("phase")!="probe"]
        if [e["step"] for e in events] != list(range(len(cases)+3)) or any(e["pending"] for e in events):
            raise ValueError("Не все обращения завершены")
        rows = [e["row"] for e in events[:len(cases)]]
        original = {r["id"]:r for r in rows}
        repeats = []
        for event in events[len(cases):]:
            r = event["row"]
            first = original[r["id"]]
            repeats.append(dict(id=r["id"], failure=r["failure"], first_failure=first["failure"],
                                same_evidence=r["evidence"]==first["evidence"],
                                same_types=r["clarifications"]==first["clarifications"],
                                same_codes=r["predicted"]==first["predicted"]))
        yield model, rows, repeats, events[:len(cases)]


def details(cases, evidence, model, rows, repeats, events=()):
    result = score(cases, rows, evidence, model)
    if repeats:
        # Отдельная метрика локализации по всем условиям, в том числе без замечаний.
        eligible = [(r, evidence[c["id"]]) for c,r in zip(cases,rows,strict=True) if r.get("pointers")]
        if eligible:
            tp = fp = fn = 0
            for row, marks in eligible:
                for code in CODES:
                    mark = marks[code]["contract"]
                    target = f'{mark["point"]}. {mark["quote"]}' if mark else None
                    proposed = row["pointers"].get(code)
                    tp += int(bool(target and proposed == target))
                    fp += int(bool(proposed and proposed != target))
                    fn += int(bool(target and proposed != target))
            result["pointers"] = dict(contracts=len(eligible), correct=tp, predicted=tp+fp, expected=tp+fn,
                                      f1=2*tp/(2*tp+fp+fn) if tp else 0)
        valid = [r for r in repeats if not r["failure"] and not r["first_failure"]]
        result.update(repeats=len(repeats), valid=len(valid),
                      stable=sum(r["same_evidence"] and r["same_types"] and r["same_codes"] for r in valid))
        successful = [(c,r) for c,r in zip(cases,rows,strict=True) if not r["failure"]]
        result["completed"] = len(successful)
        result["success_f1"] = summarize([r for _,r in successful])["f1"] if successful else None
    if events:
        result["usd"] = str(charge(events))
        result["requests"] = sum(e["sent"] for e in events)
        result["api_errors"] = [e["id"] for e in events if e.get("error")]
    if repeats:
        measured = [e for e in events if e["sent"]] if events else [
            {"prompt_tokens":r["runtime"].get("tokens"), "completion_tokens":r["runtime"].get("generated")}
            for r in rows if not r["failure"]]
        result["tokens"] = {}
        for key in ("prompt_tokens","completion_tokens"):
            values = [e[key] for e in measured if e.get(key) is not None]
            result["tokens"][key] = [median(values), quantile(values,.95)] if values else None
    return result


def replay(cases, rows, name):
    """Повторяем только логику сервиса. При изменении входных строк повтор запрещён."""
    runs = []
    for case, row in zip(cases, rows, strict=True):
        data = case["data"]
        if name == "rules" or scope.warning_for(data) or row["failure"]:
            runs.append(measure(case, "rules"))
            continue
        lines = select_lines(data)
        if (lines != [r.text for r in clauses(data["contract"], "contract")]
                or row["runtime"].get("selected_lines", len(lines)) != len(lines)
                or len("\n".join(lines)) > 5200
                or any(q not in lines for q in row["pointers"].values())):
            raise ValueError("Невозможно воспроизвести контекст")
        hint = llm.Pointers(row["pointers"], row["runtime"]["semantic"])
        with patch.object(llm, "extract", return_value=hint), patch.object(llm, "diagnostics", return_value={"model_id":name}):
            runs.append(measure(case, "llm", name))
    return runs


def billing():
    summary = {}
    for name in ("remote-y.json","paired-y.json","direct-z.json","numbering-api.json"):
        events = load(name)["events"]
        if any(e["pending"] or e["sent"] and e.get("usd") is None for e in events):
            raise ValueError("Расход не подтверждён")
        summary[name] = dict(requests=sum(e["sent"] for e in events), usd=str(charge(events)),
                             rejected=sum(bool(e.get("error")) for e in events))
    total = sum(Decimal(x["usd"]) for x in summary.values())
    if total > Decimal("0.50"):
        raise ValueError("Расход превысил лимит")
    return dict(total_usd=str(total), limit="0.50", journals=summary)


def numbering():
    cases = read_cases(BASE.parent / "series_y/first-pass.json")
    gold = load("../series_y/evidence.json")
    methods = local_methods("y",cases) + list(api_methods("y",cases))
    result = {}
    for name,rows,*_ in methods:
        if name not in PEERS:
            continue
        path = "numbering-api.json" if name in MODELS else "numbering-local.json"
        events = [e for e in load(path)["events"] if e["model"]==name]
        if tuple(e["id"] for e in events)!=ELIGIBLE or any(e["pending"] for e in events):
            raise ValueError("Неполная проверка индексов")
        prior = [r for r in rows if r["id"] in ELIGIBLE]
        result[name] = {}
        for key, group in (("original",prior), ("single",events)):
            correct = predicted = intended = offset = errors = 0
            for record in group:
                pointers = record.get("pointers",{})
                errors += not pointers
                data = next(c["data"] for c in cases if c["id"]==record["id"])
                lines = select_lines(data)
                for code, mark in gold[record["id"]].items():
                    target = mark["contract"]
                    text = pointers.get(code)
                    intended += bool(target)
                    predicted += bool(text)
                    if text and target:
                        matched = text == f'{target["point"]}. {target["quote"]}'
                        correct += matched
                        offset += not matched and lines.index(text)+1==target["point"]
            result[name][key] = dict(correct=correct, predicted=predicted, expected=intended,
                                     f1=2*correct/(predicted+intended), index_matches_number=offset, failed=errors)
    return result


def check_snapshots():
    for name, cfg in [("previous-code.zip",load("../stage9/current-results.json")["configuration"]),
                      ("trial-code.zip",load("first-y.json")["configuration"]),
                      ("z-code.zip",load("first-z.json")["configuration"])]:
        with ZipFile(BASE / name) as archive:
            if sha256(b"".join(archive.read(f) for f in cfg["source_files"])).hexdigest() != cfg["code_sha256"]:
                raise ValueError("Архив не совпадает с версией замера")


def calculate():
    """Исторические метрики с повторной проверкой исходниками выпуска 1.1.0."""
    check_snapshots()
    return release.reproduce()


def _calculate():
    result = {"billing":billing(), "series":{}, "numbering":numbering(),
              "release_sha256":fingerprint([ROOT/file for file in SOURCE])}
    for series, signature in (("y", SET_HASH), ("z", Z_HASH)):
        folder = BASE.parent / ("series_" + series)
        filename = folder / "first-pass.json"
        if sha256(filename.read_bytes()).hexdigest() != signature:
            raise ValueError("Изменены контрольные данные")
        cases = read_cases(filename)
        evidence = json.loads((folder/"evidence.json").read_bytes())
        methods, corrected = {}, {}
        experiments = local_methods(series, cases) + list(api_methods(series, cases))
        for name, rows, repeats, *api in experiments:
            metrics = details(cases, evidence, name, rows, repeats, *api)
            methods[name] = metrics
            if name in MODELS:
                metrics["name"] += " + правила" if series=="y" else " · четыре входа"
            if name!="baseline" and not (series=="z" and name in MODELS):
                rechecked = score(cases, replay(cases,rows,name), evidence, name)
                corrected[name] = {key:rechecked[key] for key in (
                    "tp","fp","fn","f1","typed","exact","grounded","quoted","correct_missing","errors")}
        result["series"][series] = dict(methods=methods, rechecked=corrected)
    return result


if __name__ == "__main__":
    report = calculate()
    print("Исторический расчёт для выпуска 1.1.0, SHA-256", report["release_sha256"])
    save_json(BASE/"metrics.json",report)
    save_json(BASE/"combined-z.json",combined("z"))
    print(report["billing"])
    for series,r in report["series"].items():
        for method,m in r["methods"].items():
            print(series, method, m["tp"],m["fp"],m["fn"],m["typed"],m["quoted"],m["grounded"],m["calls_fallback"])

