import React, {useState} from "react";
import {ChevronsUpDown, FileText, SlidersHorizontal, Trash2} from "lucide-react";
import {Dialog} from "./common";
import "./editor-options.css";

const checks = [
  ["contradictions","Противоречия"],
  ["completeness","Полнота условий"],
  ["risks","Финансовые риски"],
  ["legal","Правовые риски РФ"],
];

export function EditorOptions({options, onChange}) {
  const change=(key,value)=>onChange({...options,[key]:value});
  return <section className="editor-options" aria-label="Параметры проверки">
    <h3><SlidersHorizontal size={17} aria-hidden="true"/>Параметры проверки</h3>
    <label className="label">Ваша сторона
      <select value={options.side} onChange={e=>change("side",e.target.value)}>
        <option value="both">Обе стороны</option>
        <option value="customer">Заказчик</option>
        <option value="provider">Исполнитель</option>
      </select>
    </label>
    <label className="label">Тип договора
      <select value={options.kind} onChange={e=>change("kind",e.target.value)}>
        <option value="unknown">Не указан</option>
        <option value="services">Оказание услуг</option>
        <option value="other">Другой договор</option>
      </select>
    </label>
    <fieldset className="check-directions">
      <legend>Что проверить</legend>
      {checks.map(([key,label])=><label key={key}>
        <input type="checkbox" checked={options[key]} onChange={e=>change(key,e.target.checked)}/>
        {label}
      </label>)}
    </fieldset>
    {options.legal && <p className="subtle">
      {options.kind==="other" ? "Для других видов договоров нормы об оказании услуг могут не применяться." :
        "Проверка по отдельным нормам РФ. Выводы требуют оценки специалиста."}
    </p>}
  </section>;
}

export function AttachedDocuments({items, names, onRemove}) {
  const [selected,setSelected]=useState(null);
  if (!items.length) return null;
  return <div className="attached-documents">
    <p className="subtle">Тексты приложений добавлены в конец договора. Редактируйте их прямо в тексте.</p>
    {items.map(item=>{
      const title=names[item.index]?.name||"Вложение "+item.index;
      return <div key={item.start} className="attachment-row">
        <details>
          <summary><FileText size={16}/><span>{title}</span>
            <small>{item.content.length.toLocaleString("ru-RU")} зн.</small>
            <ChevronsUpDown size={16}/>
          </summary>
          <div className="attachment-body">{item.content}</div>
        </details>
        <button type="button" className="icon-btn remove" aria-label={"Удалить приложение "+title}
          onClick={()=>setSelected({...item,title})}><Trash2 size={16}/></button>
        {item.scanned && <p className="ocr-note" role="status">{names[item.index]?.notice ||
          "Текст распознан со скана. Сверьте текст, суммы и даты с оригиналом."}</p>}
      </div>;
    })}
    {selected && <Dialog title="Удалить приложение?" onClose={()=>setSelected(null)}>
      <div className="modal-body">
        <p>Из текста договора будет удалено вложение «{selected.title}» вместе с внесёнными в него изменениями.</p>
        <div className="attachment-body">{selected.content}</div>
      </div>
      <div className="dialog-foot flex end wrap">
        <button className="btn" type="button" onClick={()=>setSelected(null)}>Отмена</button>
        <button className="btn remove" type="button" onClick={()=>{
          onRemove(selected);
          setSelected(null);
        }}>Удалить приложение</button>
      </div>
    </Dialog>}
  </div>;
}
