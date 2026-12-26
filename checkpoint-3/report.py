"""Пересчёт экономики из первичных журналов и сценарных параметров."""
import argparse
from collections import Counter
import csv
from html import escape
import json
from math import floor, ceil, log1p, expm1
from pathlib import Path

from benchmark import ROOT, cases, hash_file, read

OPEN = "openai/gpt-oss-20b"
FIELDS = {"seconds":"Время, с","input":"Входные токены","output":"Выходные токены","total":"Всего токенов"}


def percentile(values, p):
    if not values:
        return None
    data = sorted(values)
    i = (len(data)-1)*p
    return data[floor(i)]+(data[ceil(i)]-data[floor(i)])*(i-floor(i))


def total(values):
    values=list(values)
    return None if None in values else sum(values)


def summarize(path, expected):
    meta,*runs=[json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
    if meta["target"]!=len(expected) or [r["case"] for r in runs]!=expected:
        raise ValueError(f"{path.name} — журнал неполный или нарушен порядок запросов.")
    current={f.name:hash_file(f) for f in (ROOT/"data").glob("*.json")}
    if meta["sha256"]!=current:
        raise ValueError(f"{path.name} — изменились входы.")
    metrics={f:[] for f in FIELDS}
    costs=[]
    problems=[]
    for run in runs:
        attempts=run["attempts"]
        if len(attempts)!=run["calls"] or sum(a["seconds"] for a in attempts)>run["seconds"]+.00001:
            raise ValueError(f"{path.name} — несогласованное измерение.")
        metrics["seconds"].append(run["seconds"])
        for f in FIELDS.keys()-{"seconds"}:
            n=total(a[f] for a in attempts)
            if n is not None:
                metrics[f].append(n)
        cost=total(a["provider_cost_usd"] for a in attempts)
        costs.append(cost)
        if cost is None:
            problems.append(run["case"])
    solved=sum(r["solved"] for r in runs)
    calls=[a for r in runs for a in r["attempts"]]
    return dict(model=meta["model"],gateway=meta["provider"],metrics=metrics,n=len(runs),solved=solved,
                attempts=len(calls),states=Counter(r["outcome"] for r in runs),
                providers=Counter(a["provider"] for a in calls if a["provider"]),
                statuses=Counter(a["status"] for a in calls),unknown=problems,
                cost=sum(a["provider_cost_usd"] or 0 for a in calls),
                unit=sum(costs)/solved if solved and not problems else None,
                example=next(((r["case"],v,r["attempts"]) for r,v in zip(runs,costs) if v),None),
                qty=Counter(a["response_model"] for a in calls if a["response_model"]),
                unmatched=[r["case"] for r in runs if not r["solved"]])


def format_number(x,d=6):
    return "—" if x is None else f"{x:,.{d}f}".replace(","," ")


def model(cloud,cfg):
    g=next(r for r in cloud if r["model"]==OPEN)
    s=cfg["server"]
    time=s["days"]*s["hours"]
    pi=percentile(g["metrics"]["input"],.95)
    po=percentile(g["metrics"]["output"],.95)
    calls=g["attempts"]/g["n"]
    rate=g["solved"]/g["n"]
    if not rate or not calls or pi is None or po is None:
        raise ValueError("Недостаточно данных о запусках открытой модели.")
    sec=pi/s["prompt_tps"]+po/s["completion_tps"]+calls*s["overhead_seconds"]
    cap=floor(time*3600*s["target_utilization"]/s["peak_factor"]/sec*rate)
    idle=time*s["w_idle"]/1000*s["usd_kwh"]
    amort=(s["gpu"]+s["base_pc"])/s["months"]
    fixed=amort+idle+s["placement"]+s["maintenance"]
    residual=cfg["remaining_services"]
    variable=(s["w_active"]-s["w_idle"])/1000*s["usd_kwh"]*sec/3600/rate+residual
    fapi=cfg["api_fixed"]
    slopes=[r["unit"]+residual if r["unit"] is not None else None for r in cloud]
    crossing=[(fixed-fapi)/(u-variable) if u is not None and u>variable and fixed>fapi else None for u in slopes]
    return dict(N=cfg["contracts_per_month"]*cfg["requests_per_contract"],contracts=cfg["contracts_per_month"],
                cap=cap,amort=amort,idle=idle,
                fixed=fixed,variable=variable,fapi=fapi,slopes=slopes,crossing=crossing,calls=calls,pi=pi,po=po,sec=sec,rate=rate)


def plot(path, cloud, p):
    cap,fixed,var,slopes=p["cap"],p["fixed"],p["variable"],p["slopes"]
    X=1.13*max([cap,p["N"],1]+[x for x in p["crossing"] if x is not None])
    Y=1.20*max([fixed+cap*var,1]+[p["fapi"]+s*X for s in slopes if s is not None])
    x=lambda q:118+854*log1p(q/120)/log1p(X/120)
    y=lambda budget:410-317*log1p(budget/.002)/log1p(Y/.002)
    colors=["#305ccc","#ab3d71","#7556bb"]
    svg=['<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="580" viewBox="0 0 1040 580" role="img" aria-labelledby="title">',
         '<title id="title">Стоимость API и собственного сервера</title><rect width="100%" height="100%" fill="white"/>',
         '<g font-family="Segoe UI,Arial,sans-serif" fill="#172f49">']
    def line(x1,y1,x2,y2,c,w=1,dash=False):
        svg.append(f'<line x1="{x1:.2f}" x2="{x2:.2f}" y1="{y1:.2f}" y2="{y2:.2f}" stroke="{c}" stroke-width="{w}"'
                   + (' stroke-dasharray="4 5"' if dash else "")+'/>')
    def label(a,b,s,size=13,align="start"):
        svg.append(f'<text x="{a:.2f}" y="{b:.2f}" font-size="{size}" text-anchor="{align}">{escape(s)}</text>')
    label(50,42,"Полные месячные расходы",25)
    label(118,75,"USD в месяц · шкалы log(1 + значение / масштаб)")
    for w in [w for w in (0,.002,.01,.05,.25,1,5,25,100,500,2500) if w<=Y]:
        line(x(0),y(w),x(X),y(w),"#dfe8f3")
        label(108,y(w)+4,format_number(w,3 if 0<w<1 else 0),13,"end")
    for q in [q for q in (0,120,1000,10000,100000,1000000,10000000) if q<=X]:
        label(x(q),433,format_number(q,0),13,"middle")
    def curve(a,b,k,v,color,width,dash=False):
        scale=log1p(b/120)-log1p(a/120)
        grid=[120*expm1(log1p(a/120)+scale*i/100) for i in range(101)]
        # На логарифмических шкалах прямая в долларах превращается в кривую.
        points=" ".join(f"{x(q):.2f},{y(k+q*v):.2f}" for q in grid)
        style=' stroke-dasharray="4 5"' if dash else ""
        svg.append(f'<polyline points="{points}" stroke="{color}" stroke-width="{width}" fill="none"{style}/>')
    line(x(0),y(0),x(0),y(Y),"#8093a8")
    line(x(0),y(0),x(X),y(0),"#8093a8")
    label(550,456,"Решённых задач в месяц",14,"middle")
    for i,(r,s,c) in enumerate(zip(cloud,slopes,p["crossing"])):
        if s is None:
            continue
        color=colors[i]
        curve(0,X,p["fapi"],s,color,2.4)
        line(95,479+i*20,123,479+i*20,color,2.6)
        label(134,483+i*20,r["model"]+" · API")
        if c is not None:
            z=fixed+c*var
            if c>cap:
                curve(cap,c,fixed,var,"#657c88",1.6,True)
            svg.append(f'<circle cx="{x(c):.2f}" cy="{y(z):.2f}" r="5" fill="#fff" stroke="{color}" stroke-width="2"/>')
            label(x(c),y(z)-11,format_number(c,0),13,"middle")
    curve(0,cap,fixed,var,"#15796a",3)
    line(95,519,123,519,"#15796a",3)
    label(134,523,"Свой сервер · gpt-oss-20b")
    line(x(cap),y(0),x(cap),y(fixed+cap*var),"#15796a",1.2,True)
    label(max(174,x(cap)),y(fixed+cap*var)-23,"Предел "+format_number(cap,0),13,"middle")
    line(x(p["N"]),y(0),x(p["N"]),y(fixed+p["N"]*var),"#425d75",1.2,True)
    label(x(p["N"])+6,y(fixed+p["N"]*var)+20,f'Пилот · {p["N"]} задач')
    label(95,553,"Пунктир за пределом мощности — экстраполяция. Один сервер такую нагрузку не выдержит.")
    (path/"cost.svg").write_text("\n".join(svg)+"\n</g></svg>\n","utf-8")
    with (path/"cost.csv").open("w",encoding="utf-8",newline="") as stream:
        writer=csv.writer(stream)
        writer.writerow(["solved_per_month",*[r["model"] for r in cloud],"own_server_usd","extrapolation_only_usd"])
        points={0,p["N"],p["contracts"],5*p["contracts"],cap}
        points.update(round(120*expm1(log1p(X/120)*i/160)) for i in range(161))
        crossings=[c for c in p["crossing"] if c is not None]
        for c in crossings:
            points.update([floor(c),ceil(c)])
        for q in sorted(points):
            estimate=fixed+q*var
            writer.writerow([q,*[p["fapi"]+s*q if s is not None else "" for s in slopes],
                             estimate if q<=cap else "",estimate if cap<q<=ceil(max(crossings,default=0)) else ""])


def render(cloud,local,p):
    fmt=format_number
    status_labels={"answer":"записка","clarification":"запрос уточнения","error":"ошибка",
                   "ok":"успешный ответ","invalid_response":"неподходящий формат"}
    def counts(values):
        return ", ".join(f"{status_labels.get(key,key)} — {value}" for key,value in values.items()) or "нет данных"
    res=["# Экономика проверки договора № 24-У","",
         "Расходы на инфраструктуру приведены в USD. Время ручной проверки сотрудником не входит в эту калькуляцию.",
         "", "## Время и токены на полный запуск",""]
    for row in cloud+local:
        res += [f'### {row["model"]} · {row["gateway"]}',"",
          f'Запусков {row["n"]}, решённых {row["solved"]}, вызовов {row["attempts"]}. '
          f'Результаты — {counts(row["states"])}. Ошибок пайплайна {row["states"]["error"]}.',
          f'Статусы вызовов — {counts(row["statuses"])}. Провайдеры — {counts(row["providers"])}.',
          "","| Показатель | Измерений | Пропусков | p50 | p90 | p95 |","| --- | ---: | ---: | ---: | ---: | ---: |"]
        for k,title in FIELDS.items():
            vs=row["metrics"][k]
            res.append(f'| {title} | {len(vs)} | {row["n"]-len(vs)} | '
                       +" | ".join(fmt(percentile(vs,q),3 if k=="seconds" else 1) for q in (.5,.9,.95))+" |")
        res += ["","Нерешённые случаи — "+(", ".join(row["unmatched"]) or "нет")+".",""]
    res += ["Квантили рассчитаны линейной интерполяцией по позиции (n − 1) × p. При 42 запусках p95 лежит "
            "между 39-м и 40-м значениями, поэтому несколько медленных запусков могут заметно его сместить. "
            "При неизвестном числе токенов хотя бы одной попытки соответствующая метрика всего запуска исключается. "
            "Если поиск вернул уточнение без вызова, расход токенов равен нулю.","",
            f'## Бюджет при {p["N"]} решённых задачах в месяц',"",
            "| Модель API | Всего | Решено | По журналу, $ | Запусков без полной цены | На решённую, $ | Месяц, $ | Полная цена за задачу, $ |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row,s in zip(cloud,p["slopes"]):
        budget=p["fapi"]+s*p["N"] if s is not None else None
        res.append(f'| {row["model"]} | {row["n"]} | {row["solved"]} | {fmt(row["cost"],9)} | {len(row["unknown"])} | '
                   f'{fmt(row["unit"],9)} | {fmt(budget,9)} | {fmt(budget/p["N"] if budget is not None else None,9)} |')
    if all(not row["unknown"] for row in cloud):
        res += ["",f'Суммарные расходы на все API в этой серии — **{fmt(sum(row["cost"] for row in cloud),9)} USD**. '
                f'Всего запусков — {sum(row["n"] for row in cloud)}, вызовов API — {sum(row["attempts"] for row in cloud)}. '
                'Для пилота выбираем одну модель, поэтому бюджеты вариантов не складываем.']
    res += ["","### Как меняется бюджет при росте числа вопросов","",
            f'Для {p["contracts"]} договоров в месяц сравним один и пять вопросов на договор. '
            'Состав запросов и долю успешных решений считаем неизменными. Все суммы в USD.','',
            '| Вариант | Решённых задач в месяц | За месяц | За решённую задачу |',
            '| --- | ---: | ---: | ---: |']
    for n in (p["contracts"],5*p["contracts"]):
        for row,s in zip(cloud,p["slopes"]):
            budget=p["fapi"]+n*s if s is not None else None
            res.append(f'| {row["model"]} · API | {n} | {fmt(budget,9)} | {fmt(budget/n if budget is not None else None,9)} |')
        if n<=p["cap"]:
            budget=p["fixed"]+n*p["variable"]
            res.append(f'| {OPEN} · свой сервер | {n} | {fmt(budget,6)} | {fmt(budget/n,9)} |')
    res += ["","### Пример расчёта по журналу",""]
    for row in cloud:
        if row["unknown"]:
            res+=["Неполная цена для "+row["model"]+" — "+", ".join(row["unknown"])+".",""]
        if row["example"]:
            key,cost,attempts=row["example"]
            vals=[f'{fmt(a["provider_cost_usd"],9)} $ ({a["input"]} входных, {a["output"]} выходных, {a["cached_input"]} из кэша)' for a in attempts]
            res.append(f'- **{row["model"]} · {key}.** '+ " + ".join(vals)+f' = **{fmt(cost,9)} $**.')
    res += ["","В сумму входят все попытки с наблюдаемой ценой. Поле usage.cost включает кэш и выходные токены, "
            "поэтому эти статьи повторно не прибавляются. Поиск и сборка записки выполняются локально. "
            "Месячный объём умножаем на стоимость решённой задачи и прибавляем фиксированную часть.","",
            "## Собственный сервер","",
            f'Амортизация {fmt(p["amort"],2)} $/мес, электричество в ожидании {fmt(p["idle"],2)} $/мес. Вместе с размещением '
            f'и обслуживанием фиксированная часть составляет **{fmt(p["fixed"],2)} $/мес**, переменная — {fmt(p["variable"],8)} $/задачу.',"",
            f'Плановый запуск использует {fmt(p["pi"],1)} входных и {fmt(p["po"],1)} выходных токенов по p95, '
            f'в среднем {fmt(p["calls"],3)} вызова. Расчётное время с запасом — {fmt(p["sec"],3)} с. '
            f'При переносе принята доля успеха {fmt(p["rate"]*100,1)}% по облачному gpt-oss-20b. '
            f'Расчётный предел **{fmt(p["cap"],0)} задач/мес**.',"",
            f'Пилот на своём сервере стоит **{fmt(p["fixed"]+p["N"]*p["variable"],2)} $/мес** '
            f'или {fmt(p["fixed"]/p["N"]+p["variable"],4)} $ на решённую задачу.',"",
            "![Полные месячные расходы](cost.svg)","",
            "| Сравнение со своим сервером | Теоретическое пересечение, задач/мес | Диапазон экономии своего сервера |",
            "| --- | ---: | --- |"]
    for row,c in zip(cloud,p["crossing"]):
        window=f'{fmt(floor(c)+1,0)}–{fmt(p["cap"],0)}' if c is not None and floor(c)<p["cap"] else "В пределах мощности экономии нет"
        if row["unit"] is None: window="Недостаточно данных о цене"
        res.append(f'| {row["model"]} | {fmt(c,0)} | {window} |')
    best=min((r for r in cloud if r["unit"] is not None),key=lambda r:r["unit"],default=None)
    if best:
        c=p["crossing"][cloud.index(best)]
        res += ["","## Решение для пилота","",
                f'При {p["N"]} задачах в месяц выбрать **{best["model"]} по API**. '
                f'В эксперименте решено {best["solved"]}/{best["n"]}. '
                f'p50 {fmt(percentile(best["metrics"]["seconds"],.5),2)} с, '
                f'p95 {fmt(percentile(best["metrics"]["seconds"],.95),2)} с.',"",
                (f'Пересмотреть запуск при устойчивой нагрузке выше {fmt(c,0)} задач/мес после пилота на оборудовании.'
                 if c is not None and c<p["cap"] else
                 'Пересмотреть решение при росте цены API, изменении длины запросов или требовании локальной обработки. '
                 'Для текущего состава запросов и заданной мощности порога окупаемости относительно самого дешёвого API нет.')]
    return "\n".join(res)+"\n"


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--cloud",nargs="+",type=Path,required=True)
    parser.add_argument("--local",nargs="*",type=Path,default=[])
    parser.add_argument("--out",type=Path,default=ROOT/"report")
    args=parser.parse_args()
    expected=[e["id"] for e in cases()]
    cloud=[summarize(path,expected) for path in args.cloud]
    local=[summarize(path,expected) for path in args.local]
    p=model(cloud,read(ROOT/"assumptions.json"))
    args.out.mkdir(parents=True,exist_ok=True)
    plot(args.out,cloud,p)
    (args.out/"results.md").write_text(render(cloud,local,p),"utf-8")


if __name__=="__main__":
    main()
