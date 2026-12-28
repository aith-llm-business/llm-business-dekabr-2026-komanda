import React from "react";
import UnityPanorama from "./UnityPanorama.jsx";
import "./horizon.css";

// У каждой миниатюры своя композиция. Общие градиенты и детали определены один раз.
const colors = {
  red:["#ff9383","#ef4864","#bd2356"],
  gold:["#ffeaa3","#ffba37","#ec7623"],
  blue:["#8cdcff","#4589fc","#2743b4"],
  mint:["#90efc3","#29ba9e","#0c747c"],
  violet:["#dfbbff","#9766f8","#4f31ad"],
  pearl:["#ffffff","#e5f1ff","#89b2ec"],
  ink:["#535285","#343561","#211f43"]
};
const paint = color => "url(#hz-" + color + ")";

function Definitions() {
  return <defs>
    {Object.entries(colors).map(([id,[light,mid,dark]]) =>
      <linearGradient key={id} id={"hz-"+id} x2=".6" y2="1">
        <stop stopColor={light}/><stop offset=".54" stopColor={mid}/><stop offset="1" stopColor={dark}/>
      </linearGradient>)}
    <linearGradient id="hz-trail">
      <stop stopColor="currentColor" stopOpacity="0"/>
      <stop offset=".29" stopColor="currentColor"/>
      <stop offset=".71" stopColor="currentColor"/>
      <stop offset="1" stopColor="currentColor" stopOpacity="0"/>
    </linearGradient>
    <path id="hz-star" d="M0-12 Q1-1 9 0 Q1 1 0 12 Q-1 1-9 0 Q-1-1 0-12"/>
    <path id="hz-heart" d="M0 21 C-5 16-28 3-22-12 C-18-22-5-21 0-11 C5-21 18-22 22-12 C28 3 5 16 0 21Z"/>
    <g id="hz-leaf">
      <path d="M0 0 Q-10-29-49-32 Q-39 6 0 0" fill={paint("mint")}/>
      <path d="M0 0 Q-14-12-36-24" stroke="#adf4da" fill="none" strokeWidth="1.6"/>
    </g>
    <g id="hz-bough">
      <path d="M0 0 Q-52-5-82-32" stroke="#188a81" strokeWidth="3" fill="none"/>
      <use href="#hz-leaf" transform="translate(-19 -4) rotate(25) scale(.8)"/>
      <use href="#hz-leaf" transform="translate(-56 -15) scale(.77)"/>
      <use href="#hz-leaf" transform="translate(-40 -10) rotate(-43) scale(.72)"/>
      <use href="#hz-leaf" transform="translate(-21 -4) rotate(-58) scale(.65)"/>
    </g>
    <g id="hz-flower">
      <path fill={paint("gold")} d="M0-13C14-32 31-7 12 0C31 10 11 31 0 12C-10 30-30 12-12 0C-32-11-8-30 0-13"/>
      <circle r="6" fill="#fffae3"/>
    </g>
    <g id="hz-plane">
      <path d="M0 0-108-8-72 13-65 41-47 26-24 36Z" fill={paint("pearl")} stroke="#81aded" strokeWidth="1.25" strokeLinejoin="round"/>
      <path d="M0 0-72 13-65 41-56 20Z" fill="#6a9cfa"/>
      <path d="M0 0-56 20-24 36Z" fill={paint("blue")}/>
      <path d="M-65 41-56 20-47 26Z" fill="#2a469c"/>
      <path d="M-52 23-25 34-21 29" stroke="#e64b6c" strokeWidth="3" fill="none"/>
    </g>
    <g id="hz-book">
      <path d="M-69 0H63V22H-69Q-84 11-69 0Z" fill={paint("pearl")}/>
      <path d="M67 0H-69Q-85 11-69 22H67" stroke="currentColor" strokeWidth="5" strokeLinecap="round" fill="none"/>
      <path d="M-46 9H48M-32 15H59" stroke="#a9c4e5" strokeWidth="1.6"/>
      <path d="M16 8H31V30L23 24L16 30Z" fill={paint("red")}/>
    </g>
    <g id="hz-egg">
      <path d="M0-45 C-23-45-49 14-22 37 Q0 54 22 37 C49 14 23-45 0-45Z" fill="inherit"/>
      <path d="M-28-12 Q0 4 28-12 M-31 16 Q0 34 31 16" stroke="#fff4dd" strokeWidth="4" fill="none"/>
      <path d="M-30 1Q0 20 30 1" stroke="#fff4dd" strokeWidth="7" strokeLinecap="round" strokeDasharray=".1 14.8" fill="none"/>
      <ellipse cx="-18" cy="-23" rx="4" ry="9" transform="rotate(32 -18 -23)" fill="#fff" opacity=".54"/>
    </g>
  </defs>;
}

function Gift({x,y,scale,box,ribbon}) {
  return <g transform={`translate(${x} ${y}) scale(${scale})`}>
    <g className="lift">
      <rect x="-35" y="-62" width="70" height="62" rx="5" fill={paint(box)}/>
      <rect x="-35" y="-62" width="70" height="12" fill="#212054" opacity=".21"/>
      <rect x="-39" y="-73" width="78" height="17" rx="4" fill={paint(box)}/>
      <path d="M-8-73H8V0H-8Z" fill={paint(ribbon)}/>
      <path d="M0-73 C-2-111-53-89 0-73 C4-109 55-88 0-73Z" fill="none"
        stroke={paint(ribbon)} strokeWidth="7" strokeLinejoin="round"/>
      <rect x="-7" y="-82" width="14" height="11" rx="4" fill={paint(ribbon)}/>
      <use href="#hz-star" transform="translate(-21 -29) scale(.68)" fill="#fff" opacity=".7"/>
    </g>
  </g>;
}

function Winter() {
  return <>
    <use href="#hz-bough" transform="translate(-47 43) rotate(7)"/>
    <use href="#hz-bough" transform="translate(49 39) scale(-1 1)"/>
    <Gift x={3} y={49} scale={1.24} box="blue" ribbon="pearl"/>
    <Gift x={-60} y={55} scale={.88} box="red" ribbon="gold"/>
    <Gift x={59} y={56} scale={.75} box="mint" ribbon="gold"/>
    <path d="M-127 37 C-50 13-62 96 29 28 Q65 1 121 32" fill="none" stroke="#fdb357" strokeWidth="2"/>
    {[[-113,35],[-88,37],[-65,46],[-40,52],[-14,51],[9,41],[31,26],[54,18],[79,17],[103,24]].map(([x,y]) =>
      <circle key={x} className="twinkle" cx={x} cy={y+2} r="4" fill="#ffe689"/>)}
  </>;
}

function Letters() {
  return <>
    <use href="#hz-bough" transform="translate(-47 38) rotate(5)"/>
    <use href="#hz-bough" transform="translate(47 38) scale(-1 1)"/>
    <g transform="rotate(-6)">
      <path d="M-65-19-6-61Q0-65 6-61L65-19V49H-65Z" fill={paint("red")}/>
      <g className="lift">
        <rect x="-54" y="-44" width="108" height="84" rx="7" fill={paint("pearl")} stroke="#aec7e7"/>
        <use href="#hz-heart" fill={paint("red")} y="-14"/>
      </g>
      <path d="M-65-19 0 19 65-19V46Q65 52 59 52H-59Q-65 52-65 46Z" fill="#ff9fa4"/>
      <path d="M-64 49 -6 9Q0 5 6 9L64 49Q63 52 58 52H-58Q-63 52-64 49" fill={paint("red")}/>
    </g>
    <g className="lift"><use href="#hz-heart" transform="translate(86 -35) rotate(16) scale(.59)" fill={paint("red")}/></g>
  </>;
}

function Pancakes() {
  return <>
    <g className="lift">
      <path d="M63-24H88C125-24 102 21 79 15" fill="none" stroke="#72acee" strokeWidth="9"/>
      <path d="M11-31H88Q92 32 49 32Q8 32 11-31" fill={paint("blue")}/>
      <ellipse cx="49" cy="-31" rx="39" ry="8" fill="#abaeff" stroke="#eaf7ff" strokeWidth="4"/>
      <ellipse cx="49" cy="-30" rx="37" ry="5" fill="#ad5734"/>
      <path d="M34-44Q24-52 33-61M54-44Q43-53 53-66" stroke="currentColor" strokeWidth="4" strokeLinecap="round" fill="none"/>
    </g>
    <ellipse cx="-26" cy="42" rx="94" ry="15" fill={paint("pearl")}/>
    {Array.from({length:5},(_,i)=><g key={i} transform={`translate(-28 ${34-11*i})`}>
      <ellipse cy="4" rx="71" ry="13" fill="#c46921"/>
      <ellipse rx="71" ry="13" fill={paint("gold")} stroke="#ffdf91" strokeWidth="3"/>
    </g>)}
    <path d="M-77-7 Q-72 18-70 5C-68-8-51-4-52 11S-38 28-40 9Q-41-8-21-5C4-5 11-25-57-18Z" fill="#db5650"/>
    <g className="lift">
      <circle cx="-24" cy="-26" r="13" fill={paint("red")}/><circle cx="-4" cy="-22" r="10" fill={paint("violet")}/>
      <use href="#hz-leaf" transform="translate(-27 -35) scale(.6)"/>
    </g>
    <circle cx="70" cy="39" r="11" fill={paint("red")}/><circle cx="86" cy="43" r="8" fill={paint("violet")}/>
  </>;
}

function Planes() {
  return <>
    <path d="M-154 31 Q-18 25 64-35M-90 49Q12 50 86 13" fill="none" stroke="currentColor" opacity=".54" strokeWidth="2" strokeDasharray="9 6"/>
    <g className="fly"><use href="#hz-plane" transform="translate(42 -54) rotate(-24) scale(1.38)"/></g>
    <g className="fly"><use href="#hz-plane" transform="translate(115 -11) rotate(-16) scale(.82)"/></g>
    <g className="fly"><use href="#hz-plane" transform="translate(-34 13) rotate(-4) scale(.66)"/></g>
  </>;
}

function Bouquet({memorial=false}) {
  return <>
    {[-43,-22,19,46,0].map((angle,i)=><g key={i} transform={`translate(0 40) rotate(${angle})`}>
      <g className="sway">
        <path d="M0 14 Q-6-31 0-62" stroke="#159789" fill="none" strokeWidth="5"/>
        <use href="#hz-leaf" transform="translate(-3 -14) scale(.85)"/>
        <g transform={`translate(0 ${i===4 ? -85 : -69})`} fill={paint(memorial||i%2===0 ? "red" : "gold")}>
          {memorial ? <path d="M-20-10L-13-8-12-15-6-11 0-18 5-12 14-16 13-7 22-12Q0 44-20-10Z"/> :
            <><ellipse ry="20" rx="14"/><path d="M-18-19Q-20 20 0 22Q20 20 18-19Q3-14 0-2Q-4-14-18-19"/>
              <path d="M-18-19Q3-11 4 21Q-17 26-18-19" fill="#fff" opacity=".24"/></>}
        </g>
      </g>
    </g>)}
    <path d="M-15 58-62-7 0 8 62-7 15 58Z" fill={paint(memorial?"ink":"pearl")}/>
    <path d="M-15 58-62-7 28 35 15 58Z" fill={paint(memorial?"red":"violet")}/>
    <path d="M-25 42H25" stroke="#ffbd5b" strokeWidth="7" strokeLinecap="round"/>
  </>;
}

function Jester() {
  return <g transform="rotate(-7)">
    <path d="M-65 41Q-122-19-78-47L0 33 73-36Q117 30 55 39" stroke="#f99e37" strokeWidth="7" strokeDasharray="9 10" fill="none"/>
    <g className="lift">
      <path d="M0-12Q-19-45-83-33Q-68 60-10 21Q0 5 10 21Q68 60 83-33Q19-45 0-12Z" fill={paint("violet")} stroke="#ffbf52" strokeWidth="4"/>
      <path d="M-58-10Q-53 17-17 1Q-29-15-58-10M58-10Q53 17 17 1Q29-15 58-10" fill={paint("ink")}/>
      <use href="#hz-star" transform="translate(0 -11) scale(1.7)" fill={paint("gold")}/>
      <circle cx="-82" cy="-34" r="10" fill={paint("red")}/>
      <circle cx="82" cy="-34" r="10" fill={paint("mint")}/>
    </g>
  </g>;
}

function Space() {
  return <>
    <g transform="translate(-19 0) rotate(-17)">
      <ellipse rx="112" ry="22" stroke={paint("violet")} strokeWidth="11" fill="none"/>
      <circle r="55" fill={paint("gold")}/>
      <path d="M-37-40Q0-24 37-40M-52-16Q0-1 52-16M-43 31Q0 44 43 31" fill="none" stroke="#fff1cd" strokeWidth="8" opacity=".51"/>
      <path d="M-112 0A112 22 0 0 0 112 0" fill="none" stroke={paint("violet")} strokeWidth="11"/>
      <path d="M-125 2A125 29 0 0 0 125 2" fill="none" stroke="#ae96ff" strokeWidth="2"/>
    </g>
    <g className="fly">
      <g transform="translate(80 14) rotate(37)">
        <path d="M0 49Q-26 8 0 8Q26 8 0 49" fill={paint("gold")}/>
        <path d="M-25 34Q-28-14 0-9Q28-14 25 34L0 16Z" fill={paint("red")}/>
        <path d="M-11 20Q-24-19 0-42Q24-19 11 20Z" fill={paint("pearl")}/>
        <circle cy="-10" r="9" stroke="#fff" strokeWidth="2" fill={paint("blue")}/>
      </g>
    </g>
    <g className="lift"><circle cx="-119" cy="-35" r="12" fill={paint("blue")}/></g>
  </>;
}

function Easter() {
  return <>
    <use href="#hz-bough" transform="translate(-49 36) rotate(9)"/>
    <use href="#hz-bough" transform="translate(49 36) scale(-1 1)"/>
    {["red","violet","mint"].map((item,i)=><g key={item} transform={`translate(${(i-1)*60} ${i===1 ? 0 : 13}) rotate(${(i-1)*18})`}>
      <g className="lift"><use href="#hz-egg" fill={paint(item)}/></g>
    </g>)}
    {[-87,-36,33,90].map(x=><use key={x} href="#hz-flower" transform={`translate(${x} 39) scale(.8)`}/>)}
  </>;
}

function Fleet() {
  return <>
    {["pearl","blue","red"].map((item,i)=><g key={item} transform={`translate(${(i-1)*80} 37) scale(${i===1 ? 1 : .65})`}>
      <g className="sway">
        <path d="M-47-10L-12-90V-10Z" fill={paint("pearl")} stroke="#aec7e7" strokeWidth="1.5"/>
        <path d="M-6-101Q25-88 41-10H-6Z" fill={paint(item)} stroke={i===0?"#aec7e7":"none"} strokeWidth="1.5"/>
        <path d="M-71-3H59L43 14H-51Z" fill={paint("blue")}/>
        <path d="M-8-101L-36-95L-8-88Z" fill={paint("red")}/>
      </g>
    </g>)}
    <path d="M-155 43Q-114 54-77 44T-3 44T71 44T155 44M-116 56Q-75 64-37 56T37 56T116 56" fill="none" stroke="#56a8fa" strokeWidth="4" strokeLinecap="round"/>
  </>;
}

function Books({cat=false}) {
  return <>
    <use href="#hz-book" transform="translate(8 28) scale(1.13)" color={cat ? "#8856d1" : "#488af9"}/>
    <use href="#hz-book" transform="translate(-11 2) scale(-1 1)" color={cat ? "#dd8834" : "#ffa434"}/>
    {cat ? <>
      <g className="sway">
        <path d="M32-7C129 8 95-77 66-59" fill="none" stroke="#625396" strokeWidth="12" strokeLinecap="round"/>
      </g>
      <g className="lift">
        <path d="M-53-57L-27-41Q-10-47 8-40L29-58Q25-32 31-28Q47 11-9 5Q-54 8-49-25Z" fill={paint("ink")} stroke="#8c75cb" strokeWidth="3" strokeLinejoin="round"/>
        <path d="M-41-21Q-31-6-22-21M0-21Q8-6 17-21" stroke="#ffe985" strokeWidth="4" fill="none" strokeLinecap="round"/>
        <path d="M-15-14H-7L-11-9Z" fill="#ffb5c5"/>
      </g>
      <ellipse cx="-34" cy="3" rx="12" ry="7" fill="#706198"/><ellipse cx="9" cy="3" rx="12" ry="7" fill="#706198"/>
    </> : <>
      <g className="lift">
        <path d="M-29-44Q-27-63-22-65" stroke="#955832" strokeWidth="4" fill="none"/>
        <use href="#hz-leaf" transform="translate(-27 -48) scale(-.58 .58)"/>
        <path d="M-28-43C-75-64-59 8-32 0C-6 12 13-65-28-43" fill={paint("red")}/>
        <ellipse cx="-44" cy="-34" rx="4" ry="7" fill="white" opacity=".5" transform="rotate(20 -44 -34)"/>
      </g>
      <g transform="translate(-6 -28)"><g className="sway">
        <path d="M35-3L17-28M43-6L47-37M50-2L67-20" stroke={paint("gold")} strokeWidth="8"/>
        <path d="M24-7H63L57 29H30Z" fill={paint("mint")}/>
        <rect x="22" y="-10" width="43" height="6" rx="2" fill="#8fead4"/>
      </g>
      </g>
    </>}
  </>;
}

function Horizon() {
  return <div className="workspace-horizon" aria-hidden="true">
    <svg className="vignette" viewBox="0 0 540 170" focusable="false">
      <Definitions/>
      <g transform="translate(270 87)">
        <path className="thread" d="M-264 6 C-179 97-130-69-178-36 S-131 38-41 19 M41 19 C131 38 216-53 164-37 S156 90 264 6"
          fill="none" stroke={paint("trail")} strokeWidth="1.6" strokeLinecap="round" strokeDasharray="2 7"/>
        {[-201,-151,-109,99,144,198].map((x,i)=><g key={x} className="horizon-spark" transform={`translate(${x} ${[2,42,-39,-43,27,-11][i]}) scale(${[.71,.56,.81,.72,.68,.49][i]})`}>
          <use className="twinkle" href="#hz-star" fill={i%2 ? "currentColor" : paint("gold")}/>
          <circle cx="24" cy="-17" r="3" fill="currentColor"/>
        </g>)}
        <g className="hz-winter"><Winter/></g>
        <g className="hz-valentine"><Letters/></g>
        <g className="hz-maslenitsa"><Pancakes/></g>
        <g className="hz-defender"><Planes/></g>
        <g className="hz-march"><Bouquet/></g>
        <g className="hz-april"><Jester/></g>
        <g className="hz-space"><Space/></g>
        <g className="hz-easter"><Easter/></g>
        <g className="hz-victory"><Bouquet memorial/></g>
        <g className="hz-russia"><Fleet/></g>
        <g className="hz-knowledge"><Books/></g>
        <g className="hz-halloween"><Books cat/></g>
      </g>
      <g className="hz-unity"><UnityPanorama/></g>
    </svg>
  </div>;
}

export default React.memo(Horizon);
