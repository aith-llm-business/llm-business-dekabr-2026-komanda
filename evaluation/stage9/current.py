"""Сравнение текущего конвейера проверки на заранее зафиксированных договорах."""
from argparse import ArgumentParser
from datetime import datetime, timezone
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
from time import perf_counter

from evaluation.metrics import CODES, baseline, summarize
from evaluation.run import digest, fingerprint, read_cases, save_json
from review import llm
from review.server import ROOT, _new_report

SOURCE = (
    "review/server.py", "review/engine.py", "review/amounts.py", "review/scope.py", "review/classification.py",
    "review/retrieval.py", "review/semantics.py", "review/validation.py",
    "review/llm.py", "review/worker.mjs", "review/numbering.py", "models.json", "review/roles.json",
    "review/policies.py", "evaluation/metrics.py", "evaluation/stage9/current.py",
)
LOCAL_MODELS = ("qwen3-1.7b", "qwen3.5-4b")


def checksum(path):
    # Python 3.10 поддерживается на учебном стенде.
    from hashlib import sha256
    result = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def measure(case, mode, model_id=None):
    data = case["data"]
    started = perf_counter()
    if mode == "baseline":
        predicted = set(baseline(data))
        findings, actual, warning, runtime, response = [], "baseline", "", {}, {}
    else:
        response = _new_report({"inputs": {**data, "deal": dict(data["deal"])}, "mode": mode})
        findings, actual, warning = response["findings"], response["mode"], response["warning"]
        runtime = response.get("local_model", {})
        predicted = {row["code"] for row in findings}
    elapsed = (perf_counter() - started) * 1000
    evidence = [
        {key: item[key] for key in ("code", "title", "kind", "risk", "severity", "location", "quote", "source", "source_quote")}
        for item in findings
    ]
    failed = mode == "llm" and (actual != "llm" or runtime.get("model_id") != model_id)
    return dict(
        id=case["id"], title=case["title"], split=case["split"], expected=sorted(case["expected"]),
        predicted=sorted(predicted.intersection(CODES)), unscored=sorted(predicted.difference(CODES)),
        clarifications=sorted(item["code"] for item in evidence
                              if item["severity"]=="clarify" and item["code"] in CODES),
        evidence=evidence, mode=actual, runtime=runtime, warning=warning, pointers=response.get("hints", {}),
        failure=warning or "Целевой режим не выполнился" if failed else None,
        ms=round(elapsed, 6),
    )


def statistics(rows, cases, mode):
    result = summarize(rows)
    result["p50_ms"] = round(median(row["ms"] for row in rows), 4)
    result["first_ms"] = rows[0]["ms"]
    labels = {case["id"]: {key:value["kind"] for key,value in case["expected"].items()} for case in cases}
    result["typed_exact"] = sum(
        {code: "clarify" if code in row["clarifications"] else "deviation" for code in row["predicted"]}
        == labels[row["id"]] for row in rows
    ) if mode != "baseline" else None
    result["unscored"] = sum(len(row["unscored"]) for row in rows)
    return result


def compare(rules, models):
    references = {row["id"]:row for row in rules["cases"]}
    delta = []
    for model in models:
        improved, worse, equal = [], [], []
        for row in model["cases"]:
            gold = set(row["expected"])
            errors = len(gold.symmetric_difference(row["predicted"]))
            reference_errors = len(gold.symmetric_difference(references[row["id"]]["predicted"]))
            group = improved if errors < reference_errors else worse if errors > reference_errors else equal
            group.append(row["id"])
        delta.append(dict(model=model["id"], fewer_errors=improved, more_errors=worse, equal_errors=equal))
    return delta


def run(dataset, frozen, output, models):
    if output.exists():
        raise FileExistsError("Укажите другой путь для нового прогона.")
    if checksum(dataset) != frozen.lower():
        raise ValueError("Контрольная сумма набора отличается от зафиксированной.")
    cases = read_cases(dataset)
    if not cases or any(case["split"] != "test" for case in cases):
        raise ValueError("Набор должен состоять из отложенных договоров.")
    source = fingerprint([ROOT / file for file in SOURCE])
    os.environ.pop("DISPUTA_API_KEY", None)
    os.environ["SVERKA_THREADS"] = "6"
    weights = {}
    for model_id in models:
        os.environ["SVERKA_MODEL"] = model_id
        if not llm.available():
            raise RuntimeError(f"Модель {model_id} недоступна на этом компьютере.")
        weights[model_id] = checksum(llm.model_path(model_id))
        if weights[model_id] != llm.MODELS[model_id]["sha256"]:
            raise ValueError(f"Контрольная сумма установленной модели {model_id} не совпадает.")
    repeat_ids = {cases[index]["id"] for index in {0, len(cases)//2, len(cases)-1}}
    config = dict(dataset_file=dataset.name, file_sha256=frozen.lower(), dataset_sha256=digest(cases),
                  code_sha256=source, source_files=list(SOURCE), model_sha256=weights,
                  python=platform.python_version(), system=platform.system(), machine=platform.machine(),
                  node=subprocess.check_output(["node", "--version"], text=True).strip(),
                  cpu=os.getenv("PROCESSOR_IDENTIFIER", "не определён"), threads=6)
    report = dict(generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  total=len(cases), splits={"test":len(cases)}, configuration=config, methods=[],
                  repeated_ids=sorted(repeat_ids), complete=False)
    options = [("baseline", "Поиск по ключевым словам", "baseline"), ("rules", "Только правила", "rules")]
    options.extend((model_id, llm.MODELS[model_id]["name"]+" с правилами", "llm") for model_id in models)

    try:
        for method_id, name, mode in options:
            llm.close()
            if mode=="llm":
                os.environ["SVERKA_MODEL"] = method_id
            rows = []
            for sequence, case in enumerate(cases,1):
                row = measure(case, mode, method_id)
                rows.append(row)
                print(f"{method_id} {sequence}/{len(cases)} {row['id']} {row['ms']:.0f} мс {row['mode']}", flush=True)
            test = statistics(rows, cases, mode)
            repeats = []
            if mode=="llm":
                for case, initial in zip(cases, rows, strict=True):
                    if case["id"] not in repeat_ids:
                        continue
                    replay = measure(case, mode, method_id)
                    repeats.append(dict(
                        id=initial["id"], failure=replay["failure"], first_failure=initial["failure"], ms=replay["ms"],
                        same_codes=initial["predicted"]==replay["predicted"],
                        same_types=initial["clarifications"]==replay["clarifications"],
                        same_evidence=initial["evidence"]==replay["evidence"],
                    ))
            report["methods"].append(dict(id=method_id,name=name,test=test,cases=rows,repeats=repeats))
            save_json(output,report)
        if source != fingerprint([ROOT / file for file in SOURCE]) or checksum(dataset) != frozen.lower():
            raise RuntimeError("Источник или контрольный набор изменились при измерении.")
        report["paired"] = compare(report["methods"][1],report["methods"][2:])
        report["complete"] = True
        report["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        save_json(output,report)
    finally:
        llm.close()


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--dataset",type=Path,required=True)
    parser.add_argument("--sha256",required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--models",nargs="*",choices=LOCAL_MODELS,default=list(LOCAL_MODELS))
    args = parser.parse_args()
    run(args.dataset,args.sha256,args.output,args.models)
