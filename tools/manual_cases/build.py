"""Воспроизводимые синтетические материалы. python -m tools.manual_cases.build"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import re
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from review.documents import _register_fonts, extract_text
from review.server import _new_report
from .scenarios import cases

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "Тестовые документы"
CATEGORIES = ("Корректные договоры", "Явные нарушения", "Скрытые риски",
              "Противоречия", "Отсутствующие условия", "Сложные случаи")
TOPICS = dict(amount="Стоимость", payment="Оплата", acceptance="Срок приёмки",
              price_change="Изменение цены", act="Акт приёмки", confidentiality="Конфиденциальность")
TITLES = dict(contract="Договор оказания услуг", template="Типовой договор оказания услуг",
              policy="Регламент проверки договоров", deal="Карточка сделки", answers="Эталон проверки")
NAMES = dict(contract="01 Договор", template="02 Шаблон", policy="03 Регламент", deal="04 Сделка")
FIELDS = dict(amount="Общая стоимость услуг", payment_days="Срок оплаты", acceptance_days="Срок приёмки")
INK = "#16273E"
MUTED = "#4D6073"
REG, BOLD = "Sverka", "Sverka-Bold"
W,H = A4
M = 48
WIDTH = W-2*M
STYLES = ("#2059A5","#087768","#764994","#995621","#186079","#394D91")
DAY = "3 февраля 2027 г."


def money_or_time(k,n):
    if k=="amount":
        return f"{n:,} ₽".replace(",", " ")
    unit = "дней" if 11 <= n%100 <= 14 else {1:"день",2:"дня",3:"дня",4:"дня"}.get(n%10,"дней")
    return f"{n} календарный день" if unit=="день" else f"{n} календарных {unit}"


def book_entry(path, name, data):
    item = ZipInfo(name, date_time=(2026,12,29,0,0,0))
    item.create_system = 3
    item.external_attr = 0o100644 << 16
    path.writestr(item,data,compress_type=ZIP_DEFLATED,compresslevel=7)


def doc_number(c):
    return f"У-{c['id'][1:]}/27"


def meta(c,k):
    a=doc_number(c)
    return {
        "contract": (f"№ {a}   /   {c['city']}",DAY),
        "template": (c["customer"],"Редакция 3   /   01.01.2027"),
        "policy": (c["customer"],"Действует с 01.01.2027"),
        "deal": ("Согласованные параметры",f"№ {a}"),
        "answers": ("Контрольный лист",f"№ {a}"),
    }[k]


def header(c,k):
    return TITLES[k]+(" № "+doc_number(c) if k=="contract" else "")


def is_title(t):
    return bool(re.match(r"^\d+\.\s",t))


def paragraphs(c,k):
    return [t.strip() for t in c[k].splitlines() if t.strip()]


def shade(cell,color):
    mark=OxmlElement("w:shd")
    mark.set(qn('w:fill'),color.lstrip('#'))
    cell._tc.get_or_add_tcPr().append(mark)


def word(c,k,accent):
    doc=Document()
    sec=doc.sections[0]
    sec.page_width,sec.page_height=Cm(21),Cm(29.7)
    sec.left_margin=sec.right_margin=Cm(2)
    sec.top_margin,sec.bottom_margin=Cm(2.15),Cm(2.1)
    st=doc.styles['Normal']
    st.font.name="Calibri"
    st.font.size=Pt(11)
    st.font.color.rgb=RGBColor.from_string(INK[1:])
    st.paragraph_format.line_spacing=1.05
    st.paragraph_format.space_after=Pt(4)
    def set_text(p,t,sz=10,b=False,col=INK):
        r=p.add_run(t)
        r.bold=b
        r.font.name="Calibri"
        r.font.size=Pt(sz)
        r.font.color.rgb=RGBColor.from_string(col[1:])
    set_text(sec.header.paragraphs[0], f"{c['id']}     /     {c['subject'].upper()}",10,True,accent)
    set_text(sec.footer.paragraphs[0],"Вымышленные данные     •     Документ для проверки     •     "+c["id"],9,False,MUTED)
    p=doc.add_paragraph()
    set_text(p,header(c,k),19,True)
    p=doc.add_paragraph()
    set_text(p,"      ·      ".join(meta(c,k)),10,False,accent)
    p.paragraph_format.space_after=Pt(12)
    for t in paragraphs(c,k):
        p=doc.add_paragraph()
        if is_title(t):
            p.paragraph_format.space_before=Pt(6)
            p.paragraph_format.keep_with_next=True
            set_text(p,t,12,True,accent)
        else:
            set_text(p,t,10.5 if k=="contract" else 11)
    if k=="contract":
        table=doc.add_table(rows=2, cols=2)
        for i,label in enumerate(("Заказчик","Исполнитель")):
            cell=table.cell(0,i)
            shade(cell,'EFF3F8')
            set_text(cell.paragraphs[0],label+"   /   "+c[("customer","supplier")[i]],9,True)
            set_text(table.cell(1,i).paragraphs[0],"Подпись __________________",9,False,MUTED)
    props=doc.core_properties
    props.author="Сверка"
    props.last_modified_by="Сверка"
    props.title=header(c,k)
    props.subject=c["subject"]
    props.comments="Синтетические материалы"
    out=io.BytesIO()
    doc.save(out)
    dst=io.BytesIO()
    with ZipFile(out) as src, ZipFile(dst,'w') as archive:
        for name in sorted(src.namelist()):
            book_entry(archive,name,src.read(name))
    return dst.getvalue()


def wrap(t,width,font,size):
    acc=""
    for token in t.split():
        trial=f"{acc} {token}".strip()
        if acc and stringWidth(trial,font,size)>width:
            yield acc
            acc=token
        else:
            acc=trial
    if acc: yield acc


def pdf(c,k,accent):
    out=io.BytesIO()
    p=Canvas(out,pagesize=A4,invariant=True,pageCompression=1)
    p.setAuthor("Сверка")
    p.setTitle(header(c,k)+" · "+c["id"])
    def text(x,y,t,size=10,bold=False,col=INK,limit=WIDTH):
        f=BOLD if bold else REG
        size=min(size,size*limit/max(stringWidth(t,f,size),1))
        if size<7.4: raise ValueError((c['id'],k,t,size))
        p.setFillColor(HexColor(col));p.setFont(f,size);p.drawString(x,y,t)
    def rect(x,y,w,h,fill):
        p.setFillColor(HexColor(fill));p.rect(x,y,w,h,stroke=0,fill=1)
    def page():
        rect(M,H-50,39,19,accent)
        text(M+9,H-44,c['id'],9,True,"#FFFFFF")
        text(M+51,H-44,c['subject'].upper(),9,True,accent,WIDTH-51)
        text(M,H-87,header(c,k),21,True)
        a,b=meta(c,k)
        text(M,H-109,a,10,False,MUTED,WIDTH-200)
        text(W-M-stringWidth(b,REG,10),H-109,b,10,False,MUTED)
        rect(M,H-126,WIDTH,1,accent)
        return H-150
    def foot():
        rect(M,51,WIDTH,0.65,"#BBC8D6")
        text(M,33,"Вымышленные данные     /     Материалы для проверки",8.7,False,MUTED)
        text(W-M-56,33,f"{c['id']}     /     {p.getPageNumber():02d}",9,True,accent)
        p.showPage()
    y=page()
    if k=="deal":
        for idx,(title,v) in enumerate([("Заказчик",c['customer']),("Исполнитель",c['supplier']),
                                        ("Предмет",c['subject']),("Дата проекта",DAY)]):
            text(M,y-6,title,10,False,MUTED)
            text(M+152,y-6,v,11,True,INK,WIDTH-152); y-=35
        y-=23
        rect(M,y-7,WIDTH,31,accent)
        text(M+13,y+4,"Параметры для ввода",10,True,"#FFFFFF")
        text(M+288,y+4,"Значение",10,True,"#FFFFFF")
        for field,title in FIELDS.items():
            y-=55
            rect(M,y-6,WIDTH,53,"#F1F5F9")
            text(M+13,y+14,title,11,False)
            text(M+288,y+13,money_or_time(field,c['deal'][field]),14,True,accent)
        y-=55
        text(M,y,"Основания для сверки",12,True)
        for line in ["Срок оплаты отсчитывается от подписания акта обеими сторонами.",
                     "Срок приёмки отсчитывается от получения результата заказчиком.",
                     "Применяются шаблон и регламент из того же комплекта."]:
            y-=21;text(M,y,line,10.5)
        y-=49
        text(M,y,"Идентификаторы сторон",12,True)
        y-=22
        text(M,y,f"Заказчик   ЗК-{c['id']}-27        /        Исполнитель   ИС-{c['id']}-27",10.5)
        y-=22
        text(M,y,f"Координатор   deal-{c['id'].lower()}@example.test",10.5,False,MUTED)
    elif k=="answers":
        count=len(c["expected"])
        text(M,y,"Замечаний по эталону    "+str(count),14,True,accent)
        y-=26
        for ix,e in enumerate(c["expected"],1):
            label="Уточнение" if e["kind"]=="clarify" else "Расхождение"
            location="п. "+e["point"] if e["point"] else "в договоре отсутствует"
            field=e["ref"]
            if e['source']=="deal":
                basis="Карточка сделки · "+FIELDS[field]+" · "+money_or_time(field,c["deal"][field])
            else:
                basis=TITLES[e["source"]]+" · п. "+field
            ls=[(e["reason"],INK),("Рекомендация. "+e["action"],MUTED)]
            lines=[(r,col) for t,col in ls for r in wrap(t,WIDTH-13,REG,10.3)]
            if y-77-len(lines)*14<63:
                foot();y=page()
            text(M,y,f"{ix:02d}     {TOPICS[e['code']]}   /   {label}",12,True)
            y-=18;text(M,y,"Проект · "+location,9.5,False,accent)
            y-=15;text(M,y,basis,9.5,False,accent)
            y-=18
            for line,col in lines:
                text(M+12,y,line,10.3,False,col);y-=14
            y-=15
        if not count:
            text(M,y,"Все шесть условий соответствуют требованиям комплекта.",11)
            y-=31
            for field,title in TOPICS.items():
                text(M+12,y,title,11)
                text(M+295,y,"Соответствует",10.5,True,accent)
                y-=30
        if y>115:
            text(M,78,"Оцените отдельно код, вид замечания, цитату и источник требования.",9.5,False,MUTED)
    else:
        def layout(size):
            groups=[]
            for t in paragraphs(c,k):
                big=is_title(t)
                f=BOLD if big else REG
                preferred=size+1.3 if big else size
                fontsz=preferred
                lines=list(wrap(t,WIDTH,f,fontsz))
                # Оставляем рядом короткие последние слова и не отрываем их от смысла.
                if len(lines)>1 and len(lines[-1])<18:
                    words=lines[-2].split()
                    while len(words)>5 and len(lines[-1])<24:
                        lines[-1]=words.pop()+" "+lines[-1]
                    lines[-2]=" ".join(words)
                h=len(lines)*size*1.32+(11 if big else 4)
                groups.append((big,lines,fontsz,h))
            return groups
        bottom=137 if k=="contract" else 75
        for size in (11.4,11.1,10.8,10.5,10.2,9.9,9.6,9.3):
            groups=layout(size)
            if sum(g[-1] for g in groups)<=y-bottom:break
        for big,lines,fs,h in groups:
            if y-h<bottom:
                foot();y=page()
            if big:y-=7
            for t in lines:
                text(M,y,t,fs,big,accent if big else INK)
                y-=size*1.32
            y-=4
        if k=="contract":
            for j,label in enumerate(("Заказчик","Исполнитель")):
                x=M+j*WIDTH/2
                rect(x,103,WIDTH/2-3,24,"#EFF3F8")
                text(x+8,111,label+"   /   "+c[("customer","supplier")[j]],9.3,True,INK,WIDTH/2-22)
                text(x+8,81,"Подпись __________________",9,False,MUTED)
    foot()
    p.save()
    return out.getvalue()


def validate(c):
    required=set(FIELDS)
    if set(c['deal'])!=required or not all(type(v)==int and v>0 for v in c['deal'].values()):
        raise ValueError(c['id']+" · карточка")
    codes=set()
    for e in c["expected"]:
        code=e["code"]
        if code not in TOPICS or code in codes or e["kind"] not in ("clarify","deviation"):
            raise ValueError((c['id'],e))
        codes.add(code)
        if not e["reason"] or not e["action"]: raise ValueError(e)
        if e["source"]=="deal":
            if e['ref'] not in required:raise ValueError(e)
        elif e['source'] not in ('template','policy') or not e['ref']:raise ValueError(e)
        for key,num in [('contract',e['point']),(e['source'],e['ref'])]:
            if key=='deal' or not num:continue
            if len(re.findall(r"^"+re.escape(num)+r"\.?\s",c[key],re.M))!=1:
                raise ValueError((c["id"],key,num))


def table(rows):
    stream=io.StringIO(newline="")
    csv.writer(stream,delimiter=";",lineterminator="\n").writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def build(dest,verify=False):
    _register_fonts()
    items=list(cases())
    if [c["id"] for c in items]!=[f"M{i:02}" for i in range(1,31)]:
        raise ValueError("Нарушена нумерация")
    if len({c['contract'] for c in items})!=len(items):raise ValueError("Дубли договоров")
    index=["# Договоры для ручного тестирования","",
           "30 вымышленных сделок, шесть групп по пять комплектов. Настоящие документы и ключи не понадобятся.",
           "", "## Как пройти один пример", "",
           "1. Откройте новую проверку. Выберите папку с кодом M01–M30.",
           "2. Загрузите «01 Договор», «02 Шаблон» и «03 Регламент» из одной папки. Для каждого поля выберите PDF или DOCX. Тексты в этих вариантах одинаковые, вёрстка различается.",
           "3. Из «04 Сделка» перенесите в форму три числа без единиц измерения. Карточку загружать как регламент не нужно. Дайте проверке название с кодом примера.",
           "4. Запустите проверку, запишите фактический способ обработки, время до решения и замечания в [журнал](Журнал.csv). Проверьте каждую цитату. Для сравнения повторите в другом формате или режиме.",
           "5. После фиксации результата откройте лист с тем же кодом в папке «Эталонные ответы». Отдельно отметьте пропуски, лишние сигналы, другой вид замечания и неверное основание.",
           "", "## Как оценивать", "",
           "Расхождение — явное нарушение условия. Уточнение — данных недостаточно, возможны разные трактовки или условие пропущено. В продукте пропуск может получить иной приоритет. Запишите это различие отдельно от пропуска самого замечания. Эталон отражает правила вымышленной сделки и требует экспертной проверки перед использованием для оценки реальных договоров.",
           "", "Для слепой проверки передайте участнику только папки Mxx без названий групп и ответов. Меняйте порядок и не показывайте эталоны до конца испытания. Для защиты отделяйте этот тренировочный набор от зафиксированных измерений Y и Z.",
           "", "## Состав", "", "| Код | Услуга | Группа |", "|---|---|---|"]
    blank=[["Код","Формат","Режим","Время до решения, с","Замечания","Решение","Пропущено","Лишних","Ошибок вида","Ошибок цитирования","Комментарий"]]
    result=[]
    files={}
    for i,c in enumerate(items):
        key=c["id"]
        validate(c)
        category=CATEGORIES[i//5]
        folder=Path(f"{i//5+1:02}. {category}",key)
        index.append(f"| [{key}]({folder.as_posix().replace(' ','%20')}/) | {c['subject']} | {category} |")
        if (len(c['expected'])==0)!=(i<5):raise ValueError(key)
        accent=STYLES[i//5]
        for k,stem in NAMES.items():
            files[folder/(stem+'.pdf')]=pdf(c,k,accent)
            if k!='deal':
                files[folder/(stem+'.docx')]=word(c,k,accent)
        card="\n".join([key+" · "+c["subject"],c["customer"],c["supplier"],""]+
                       [FIELDS[k]+(" (руб.)" if k=="amount" else " (календарные дни)")+" — "+str(c["deal"][k]) for k in FIELDS])
        files[folder/'04 Сделка.txt']=(card+"\n").encode("utf-8-sig")
        files[Path("Эталонные ответы",key+".pdf")]=pdf(c,'answers',accent)
        blank.extend([[key,fmt]+['']*9 for fmt in ("DOCX","PDF")])
        rows={}
        for fmt in ("docx","pdf"):
            data=dict(title=header(c,"contract"),deal=dict(c["deal"]))
            for k,stem in NAMES.items():
                if k=='deal': continue
                path=folder/(stem+'.'+fmt)
                raw=(dest/path).read_bytes() if verify else files[path]
                value=extract_text(path.name,raw)
                for t in paragraphs(c,k):
                    if "".join(t.split()) not in "".join(value.split()):
                        raise ValueError((key,fmt,k,t))
                data[k]=value
            report=_new_report({"inputs":data,"mode":"rules"})
            if report["decision"]!="pending":raise ValueError(key)
            rows[fmt]=sorted(x["code"] for x in report['findings'])
        result.append((key,sorted(e['code'] for e in c["expected"]),rows["docx"],rows["pdf"]))
    files[Path("Журнал.csv")]=table(blank)
    files[Path("README.md")]=("\n".join(index)+"\n").encode()
    answers=[{k:c[k] for k in ("id","subject","deal","expected")} for c in items]
    files[Path("Эталонные ответы/Ответы.json")]=(json.dumps(answers,ensure_ascii=False,indent=2)+"\n").encode()
    if not verify:
        for path,raw in files.items():
            out=dest/path
            out.parent.mkdir(parents=True,exist_ok=True)
            out.write_bytes(raw)
        (dest/"SHA256SUMS").write_text("".join(
            hashlib.sha256(files[f]).hexdigest()+"  "+f.as_posix()+"\n" for f in sorted(files)),
            encoding="utf-8",newline="\n")
    else:
        expected={}
        for line in (dest/"SHA256SUMS").read_text('utf8').splitlines():
            sig,f=line.split("  ",1)
            expected[Path(f)]=sig
        actual={p.relative_to(dest) for p in dest.rglob("*") if p.is_file()}
        if set(files)!=set(expected) or actual!=set(expected)|{Path("SHA256SUMS")}:
            raise ValueError("Неверный состав набора")
        for f,digest in expected.items():
            if hashlib.sha256((dest/f).read_bytes()).hexdigest()!=digest:raise ValueError(f)
            if f.suffix in (".json",".csv",".txt",".md") and (dest/f).read_bytes()!=files[f]:
                raise ValueError(f)
        for f in files:
            if f.suffix==".pdf":
                extract_text(f.name,(dest/f).read_bytes())
    print("Комплектов",len(items),"файлов",len(files)+1,"парных прогонов",len(result))
    for k,g,d,p in result:
        if d!=g or p!=g:print(k,"эталон",g,"DOCX",d,"PDF",p)
    print("Совпадение кодов из 30. DOCX, PDF, между форматами:",
          *(sum(row[i]==row[j] for row in result) for i,j in [(1,2),(1,3),(2,3)]))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--zip",type=Path)
    opt=cli.parse_args()
    build(BASE,opt.verify)
    if opt.zip:
        with ZipFile(opt.zip,"w") as archive:
            for path in sorted(BASE.rglob("*")):
                if path.is_file():
                    book_entry(archive,path.relative_to(ROOT).as_posix(),path.read_bytes())
        with ZipFile(opt.zip) as archive:
            if archive.testzip() is not None: raise ValueError("Повреждён ZIP")
        print(opt.zip, opt.zip.stat().st_size, hashlib.sha256(opt.zip.read_bytes()).hexdigest())
