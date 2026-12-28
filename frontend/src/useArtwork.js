import {useEffect, useRef} from "react";
import {holidays} from "./season.mjs";
import {bindHolidayMotion} from "./holidayMotion.mjs";


const illustrations = new Map();
async function readIllustration(id) {
  if (!illustrations.has(id)) {
    const response = await fetch("/assets/" + id + ".svg", {mode:"same-origin"});
    if (!response.ok) throw Error("Нет иллюстрации");
    illustrations.set(id, await response.text());
  }
  return illustrations.get(id);
}

export function useArtwork() {
  const panel = useRef(null);
  useEffect(() => bindHolidayMotion(panel.current, holidays, readIllustration), []);
  return panel;
}
