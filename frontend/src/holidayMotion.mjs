// Единственный источник разметки — векторные рисунки из комплекта приложения.
const svgNS = "http://www.w3.org/2000/svg";
const patterns = {
  march: "petals", valentine: "petals", easter: "petals",
  knowledge: "leaves", unity: "leaves", victory: null
};
const settleTime = 480;

function artwork(doc, markup, prefix) {
  // У неба и панорамы могут совпадать имена градиентов и фигур.
  const xml = markup.replace(/\bid="([^"]+)"/g, 'id="' + prefix + '$1"')
    .replace(/(href="#|url\(#)/g, "$1" + prefix);
  const svg = new DOMParser().parseFromString(xml, "image/svg+xml").documentElement;
  if (svg.localName !== "svg" || svg.namespaceURI !== svgNS) throw Error("Нет иллюстрации");
  return doc.importNode(svg, true);
}

function layer(panel, className) {
  const box = panel.ownerDocument.createElement("div");
  box.className = className;
  box.setAttribute("aria-hidden", "true");
  return box;
}

function extraSnow(svg) {
  const snow = svg.ownerDocument.createElementNS(svgNS, "g");
  snow.classList.add("winter-drift");
  for (let i = 0; i < 30; i++) {
    const flake = i % 7 === 0;
    const node = svg.ownerDocument.createElementNS(svgNS, flake ? "path" : "circle");
    if (flake) {
      node.setAttribute("d","M0-6V6M-5.2-3 5.2 3M5.2-3-5.2 3M-1.6-4 0-3 1.6-4M-1.6 4 0 3 1.6 4");
      node.setAttribute("stroke","currentColor");
      node.setAttribute("stroke-linecap","round");
      node.setAttribute("fill","none");
    } else node.setAttribute("r", String(1 + i % 5 * .44));
    node.setAttribute("transform", "translate(" + (11 + i*137 % 580) + " " + (i*227 % 670) + ")");
    node.setAttribute("opacity", String(.52 + i % 4 * .14));
    snow.append(node);
  }
  svg.append(snow);
}

// Фаза берётся из положения нарисованной частицы. В конце пути она уже за краем
// панели, так что повторение не возвращает снег или лепестки рывком на середину.
function drift(group, id, i, height, speed, width) {
  const box = group.getBBox();
  const y = box.y + box.height / 2 + (height - 480) * .06;
  const up = id === "valentine";
  const length = height + 48;
  const phase = ((up ? height - y : y) + 24) / length;
  const sway = t => width * Math.sin(Math.PI * 2 * t + i * 1.6);
  const duration = length * 1000 / (speed * (.83 + (i * 13 % 19) / 47));
  const frames = Array.from({length:25}, (_, j) => {
    const t = j / 24;
    const x = sway(t) - sway(phase) + (t - phase) * (i % 2 ? 18 : -18);
    const dy = (up ? -1 : 1) * (t - phase) * length;
    const angle = (t - phase) * (i % 2 ? 190 : -135) + .75 * (sway(t) - sway(phase));
    return {transform:"translate("+x+"px,"+dy+"px) rotate("+angle+"deg)"};
  });
  group.animate(frames, {duration, delay: -phase*duration, iterations:Infinity});
}

function animateSky(sky, id) {
  const svg = sky.firstElementChild;
  if (id === "winter") extraSnow(svg);
  const height = 600 * sky.clientHeight / sky.clientWidth;
  const nodes = [...svg.querySelectorAll("use,circle,.winter-drift path")];
  const groups = nodes.map(node => {
    const group = svg.ownerDocument.createElementNS(svgNS, "g");
    group.classList.add("sky-particle");
    node.replaceWith(group);
    group.append(node);
    return group;
  });
  const breeze = {
    march:[32,30], easter:[21,21], valentine:[26,16],
    knowledge:[38,42], unity:[28,32], winter:[66,15]
  }[id];
  groups.forEach((group,i) => {
    const shape = group.firstElementChild.localName;
    if (breeze && (id !== "winter" || shape !== "use")) {
      drift(group, id, i, height, ...breeze);
    } else {
      const travel = {halloween:-13,maslenitsa:-10,april:9,defender:-6,russia:-5}[id] || 0;
      const dx = (i%2 ? 1 : -1) * (id === "april" ? 9 : 3);
      group.animate([
        {opacity:1,transform:"none"},
        {opacity:.33,transform:"translate("+dx+"px,"+travel+"px) scale(.72)"},
        {opacity:1,transform:"none"}
      ], {duration:2700 + i*791%3200,delay:i*73,iterations:Infinity,easing:"ease-in-out"});
    }
  });
  if (id === "space") {
    for (const [left,top,delay] of [[85,10,250],[38,16,3700]]) {
      const star = sky.ownerDocument.createElement("i");
      star.style.cssText = "left:"+left+"%;top:"+top+"%;animation-delay:"+delay+"ms";
      sky.append(star);
    }
  }
}

// Возвращаем каждую деталь из её фактического положения. Простое выключение
// CSS-анимации мгновенно переместило бы её в начальный кадр.
function settle(live) {
  const poses = live.getAnimations({subtree:true}).map(animation => {
    const target = animation.effect.target;
    const style = target.ownerDocument.defaultView.getComputedStyle(target);
    return {animation, target, transform:style.transform, opacity:style.opacity};
  });
  for (const {animation} of poses) animation.cancel();
  for (const {target,transform,opacity} of poses) {
    target.animate([{transform,opacity},{}], {duration:settleTime,easing:"cubic-bezier(.25,.65,.3,1)"});
  }
}

export function bindHolidayMotion(panel, holidays, load) {
  const doc = panel.ownerDocument;
  const root = doc.documentElement;
  const win = doc.defaultView;
  const allow = win.matchMedia("screen and (min-width:761px) and (any-hover:hover) and (prefers-reduced-motion:no-preference) and (forced-colors:none)");
  const sample = panel.matches(".season-sample");
  const desk = panel.matches(".desk-art");
  const landscape = sample ? panel : panel.querySelector(".season-landscape, .season-scene");
  let active, timer, inside = false;

  function clear() {
    clearTimeout(timer);
    timer = null;
    active?.live.remove();
    active?.sky.remove();
    panel.classList.remove("motion-active");
    active = null;
  }

  async function refresh() {
    const id = root.dataset.season;
    if (!inside || !allow.matches || doc.hidden || !Object.hasOwn(holidays,id) || !panel.clientWidth) {
      clear();
      return;
    }
    if (active?.id === id) return;
    clear();
    const pattern = Object.hasOwn(patterns,id) ? patterns[id] : "stars";
    const live = layer(panel,"holiday-live");
    const sky = layer(panel,"holiday-sky");
    const scene = active = {id,live,sky};
    try {
      const [art, ornament] = await Promise.all([load(id), !sample && pattern && load(pattern)]);
      if (scene !== active) return;
      const picture = artwork(doc,art,"scene-");
      picture.setAttribute("preserveAspectRatio",desk ? "xMaxYMax meet" : "xMidYMax meet");
      live.dataset.holiday = id;
      live.append(picture);
      if (ornament) {
        sky.append(artwork(doc,ornament,"sky-"));
        panel.prepend(sky);
        animateSky(sky, id);
      }
      landscape.append(live);
      panel.classList.add("motion-active");
    } catch {
      // При недоступном файле остаётся статичная CSS-иллюстрация.
      if (active === scene) clear();
    }
  }

  function enter(event) {
    if (inside || event.pointerType === "touch") return;
    inside = true;
    if (!timer) refresh();
  }
  function leave() {
    inside = false;
    if (timer) return;
    if (!active?.live.isConnected) return clear();
    settle(active.live);
    active.sky.classList.add("sky-fade");
    panel.classList.remove("motion-active");
    timer = setTimeout(() => {
      clear();
      if (inside) refresh();
    },settleTime);
  }
  function stop() {
    inside = false;
    clear();
  }
  const observer = new MutationObserver(refresh);
  observer.observe(root, {attributes:true,attributeFilter:["data-season"]});
  const events = [
    [panel,"pointerenter",enter],[panel,"pointermove",enter],
    [panel,"pointerleave",leave],[panel,"pointercancel",stop],
    [win,"blur",stop],[doc,"visibilitychange",stop],[allow,"change",refresh]
  ];
  for (const [node,name,listener] of events) node.addEventListener(name,listener);
  return () => {
    observer.disconnect();
    for (const [node,name,listener] of events) node.removeEventListener(name,listener);
    stop();
  };
}
