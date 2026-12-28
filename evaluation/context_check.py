"""Проверка отбора контекста на длинных вариантах договоров S01–S16."""
from .compare import expected_rows
from .run import HERE, read_cases, save_json, digest

DISTRACTORS = (
    "Копия электронного задания передаётся по защищённому каналу с указанием номера заявки и ответственного отдела.",
    "При утрате ключей стороны подписывают акт передачи новых ключей и отмечают инвентарные номера в журнале.",
    "Стороны сверяют оборудование по описи. Акт инвентаризации оригиналов хранится у ответственного работника.",
    "Разногласия о содержании отчёта обсуждаются на встрече представителей сторон, о времени сообщают заранее.",
    "Если меняется контактный адрес, сторона направляет письменное уведомление в течение 3 рабочих дней.",
    "Приложения действуют с даты подписания и хранятся вместе с основной частью документа в архиве отдела.",
    "Координатор фиксирует замечания к организации встречи и передаёт их ответственному по окончании обсуждения.",
    "При выдаче доступа в помещение регистрируются факт прохода, наименование объекта и имя представителя.",
)


def long_case(case):
    data = case["data"].copy()
    content = data["contract"].splitlines()
    extra = [f"8.{i+1}. {DISTRACTORS[i%len(DISTRACTORS)]}" for i in range(160)]
    for i, line in enumerate(content):
        extra.insert((i+1)*20, line)
    data["contract"] = "\n".join(extra)
    data["template"] = "Архивная редакция № 1\n1.1. Допускается изменение цены без согласия заказчика.\nДействующая редакция № 2\n" + data["template"]
    return data


def run(*, archive=False):
    if archive:
        from .v231.source.retrieval import Retriever, QUERIES, select_lines
        from .v231.archive import engine_hash
    else:
        from review.retrieval import Retriever, QUERIES, select_lines
        from .run import active_engine_hash as engine_hash
    results = []
    sizes = []
    for case in read_cases(HERE / "challenge.json"):
        data = long_case(case)
        idx = Retriever(data)
        selected = select_lines(data)
        text = data["contract"]
        assert len(text) <= 30000 and len("\n".join(selected)) <= 5200
        assert all(line in text for line in selected)
        assert not any(hit.version.startswith("Архив") for hit in idx.search("Изменение цены", 12))
        sizes.append({"length": len(text),"selected":len("\n".join(selected))})
        for key, prefix in expected_rows(case).items():
            if prefix is None:
                continue
            gold = next(line for line in text.splitlines() if line.startswith(prefix))
            hits = [h.text for h in idx.search(QUERIES[key], 5, "contract")]
            results.append(dict(id=case["id"], code=key, expected=prefix,
                                rank=hits.index(gold)+1 if gold in hits else None,
                                selected=gold in selected, truncated=gold in text[:5200]))
    return dict(total=len(results), top1=sum(r["rank"] == 1 for r in results),
                top5=sum(bool(r["rank"]) for r in results),
                context=sum(r["selected"] for r in results), first=sum(r["truncated"] for r in results),
                min_length=min(d["length"] for d in sizes), max_length=max(d["length"] for d in sizes),
                max_selected=max(d["selected"] for d in sizes), engine_sha256=engine_hash(),
                corpus_sha256=digest([long_case(c) for c in read_cases(HERE / "challenge.json")]),
                results=results)


if __name__ == "__main__":
    report = run()
    print({k:v for k,v in report.items() if k != "results"})
    save_json(HERE / ".runs" / "context.json",report)
