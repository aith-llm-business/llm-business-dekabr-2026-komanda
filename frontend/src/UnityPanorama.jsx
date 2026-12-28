import React from "react";

// Силуэты разделяют одну линию берега. Освещённые окна повторяют геометрию тёмных.
function Landscape() {
  return <>
    <defs>
      <radialGradient id="unity-halo">
        <stop stopColor="#ffae68" stopOpacity=".72"/>
        <stop offset="1" stopColor="#fa8a68" stopOpacity="0"/>
      </radialGradient>
      <linearGradient id="unity-sun" x2="0" y2="1">
        <stop stopColor="#ffebae"/><stop offset="1" stopColor="#ff9371"/>
      </linearGradient>
      <linearGradient id="unity-lamp" x2="0" y2="1">
        <stop stopColor="#fffccc"/><stop offset=".62" stopColor="#fff39e"/><stop offset="1" stopColor="#ffc055"/>
      </linearGradient>
      <linearGradient id="unity-rock" x2=".2" y2="1">
        <stop stopColor="#8ca9df"/><stop offset="1" stopColor="#465b9a"/>
      </linearGradient>
      <linearGradient id="unity-tile" x2=".85" y2=".6">
        <stop stopColor="#73f0ed"/><stop offset=".48" stopColor="#1abbcc"/><stop offset="1" stopColor="#087197"/>
      </linearGradient>
      <linearGradient id="unity-shore">
        <stop stopColor="#2b6581" stopOpacity="0"/><stop offset=".14" stopColor="#1c5269"/>
        <stop offset=".5" stopColor="#24466a"/><stop offset=".86" stopColor="#205671"/>
        <stop offset="1" stopColor="#205671" stopOpacity="0"/>
      </linearGradient>
      <g id="unity-pine">
        <path d="M0-34L-7-17H-4L-10-7H-6L-13 2H13L6-7H10L4-17H7Z" fill="#146475"/>
        <path d="M0-34L7-17H4L10-7H6L13 2H0Z" fill="#21446a"/>
      </g>
      <g id="unity-birch">
        <path d="M0-5C-21-6-10-37 0-37C11-37 18-7 0-5" fill="url(#hz-gold)"/>
        <path d="M0 0V-26M0-12L6-20M0-17L-5-23" stroke="#984b42" strokeWidth="1.7" fill="none"/>
      </g>
    </defs>
    <ellipse cx="198" cy="79" rx="144" ry="78" fill="url(#unity-halo)"/>
    <circle cx="197" cy="73" r="37" fill="url(#unity-sun)"/>
    <path d="M157 61H188M176 66H212M390 52H427M414 57H449M57 77H92" stroke="var(--unity-cloud)" strokeWidth="3" strokeLinecap="round" opacity=".8"/>
    <g fill="var(--unity-star)">
      <use href="#hz-star" transform="translate(73 56) scale(.5)"/>
      <use href="#hz-star" transform="translate(302 33) scale(.58)"/>
      <use href="#hz-star" transform="translate(456 77) scale(.44)"/>
      <circle cx="319" cy="20" r="1.6"/><circle cx="431" cy="38" r="1.5"/><circle cx="58" cy="86" r="1.5"/>
    </g>
    <path d="M33 126L90 88L103 93L128 74L196 103L277 74L293 79L320 60L371 91L404 65L446 95L455 93L500 126Z" fill="var(--unity-far)"/>
    <path d="M232 124L295 70L308 67L335 39L344 40L357 51L370 45L378 48L402 72L411 75L455 123Z" fill="url(#unity-rock)"/>
    <path d="M335 39L313 84L336 69L334 86L355 63L365 84L372 60L408 98L390 63L378 48L370 45L357 51L344 40Z" fill="#5771b0"/>
    <path d="M295 70L308 67L335 39L344 40L357 51L370 45L378 48L402 72L375 60L378 67L368 58L351 72L355 57L343 63L337 50L331 62L326 60L315 74L316 67Z" fill="url(#hz-pearl)"/>
    <path d="M338 41L344 40L357 51L370 45L362 55L355 57L343 63Z" fill="#acc6ef"/>
    <path d="M37 129Q108 78 198 102T320 87Q337 81 373 104Q426 87 504 130Z" fill="var(--unity-hills)"/>
    <path d="M33 133Q69 105 115 118T184 112Q229 97 288 116Q321 96 367 112T448 115L505 133Z" fill="#267888"/>
  </>;
}

function Lamps({windows,place}) {
  return <>
    <use href={windows} fill="#293d64"/>
    <g className={"unity-light "+place}>
      <use href={windows} fill="url(#unity-lamp)"/>
    </g>
  </>;
}

function KulSharif() {
  return <g transform="translate(144 132)">
    <defs>
      <g id="unity-minaret">
        <path d="M-5 0L-3-69H3L5 0" fill="url(#hz-pearl)"/>
        <path d="M-5-72H5L3-67H-3Z M-5-53H5L3-49H-3Z" fill="#3c74ad"/>
        <path d="M-3-72V-79H3V-72Z" fill="#f3f5ff"/>
        <path d="M-5-79L0-100L5-79Z" fill="url(#unity-tile)"/>
        <circle cy="-101" r="1.8" fill="#ffc459"/>
      </g>
      <path id="unity-arch" d="M-3 0V-8Q-3-11 0-13Q3-11 3-8V0Z"/>
      <g id="unity-mosque-windows">
        {[-28,-19,19,28].map(x=><use key={x} href="#unity-arch" x={x} y="-10"/>)}
        <use href="#unity-arch" transform="translate(0 -5) scale(2.15 1.95)"/>
        {[-12,0,12].map(x=><use key={x} href="#unity-arch" x={x} y="-44"/>)}
      </g>
    </defs>
    <use href="#unity-minaret" transform="translate(-23 0) scale(.84)"/>
    <use href="#unity-minaret" transform="translate(23 0) scale(.84)"/>
    <path d="M-35 0V-27L-20-42V-60H20V-42L35-27V0Z" fill="url(#hz-pearl)"/>
    <path d="M-24-60Q-21-81 0-81Q21-81 24-60Z" fill="url(#unity-tile)"/>
    <path d="M-12-60Q-11-77 0-81Q11-77 12-60M0-81V-60" stroke="#96f3fe" opacity=".66" fill="none" strokeWidth="1.5"/>
    <path d="M-24-60H24M0-81V-86" stroke="#e6983d" strokeWidth="2"/>
    <path d="M1-94A5 5 0 1 0 5-88A4 4 0 0 1 1-94" fill="#ffbd41"/>
    <path d="M-35-29L-20-42H20L35-29Z" fill="url(#unity-tile)"/>
    <path d="M-14 0V-23Q-14-33 0-40Q14-33 14-23V0" fill="#f1fbff"/>
    <path d="M-10-5V-21Q-10-29 0-34Q10-29 10-21V-5Z" fill="#398db4"/>
    <use href="#unity-minaret" x="-37"/><use href="#unity-minaret" x="37"/>
    <Lamps windows="#unity-mosque-windows" place="kazan"/>
  </g>;
}

// Цветные главы Покровского собора.
function Moscow() {
  return <g transform="translate(246 132)">
    <defs>
      <path id="unity-cross" d="M0 0V-12M-4-8H4" fill="none" stroke="#f8ae39" strokeWidth="2" strokeLinecap="round"/>
      <path id="unity-dome" d="M-11 0C-27-16-5-21 0-33C5-21 27-16 11 0Z"/>
      <g id="unity-tower">
        <path d="M-14 0V-41H14V0Z" fill="#ca4141"/>
        <path d="M-10-40V-55H10V-40Z" fill="#fff5e3"/>
        <path d="M-13-40L0-47L13-40M-15-39H15M-14-23H14M-12-52H12" fill="none" stroke="#ffdaa8" strokeWidth="3"/>
        <path d="M-11-36V0M11-36V0" stroke="#ff9870" strokeWidth="3"/>
        <use href="#unity-cross" y="-86"/>
      </g>
      <g id="unity-moscow-windows">
        {[-30,30].map(x=><g key={x}>
          <use href="#unity-arch" x={x} y="-25"/>
          <use href="#unity-arch" transform={`translate(${x} -6) scale(1.7 1.1)`}/>
        </g>)}
        <use href="#unity-arch" transform="translate(0 -5) scale(2.65 1.8)"/>
        <use href="#unity-arch" x="-7" y="-52"/>
        <use href="#unity-arch" x="7" y="-52"/>
      </g>
    </defs>
    <path d="M-23 0V-47L-13-70H13L23-47V0" fill="#dc5442"/>
    <path d="M-18-48L-11-75H11L18-48Z" fill="#ffebbc"/>
    <path d="M-20-45L0-76L20-45M-15-70H15M-21-46H21" stroke="#b53b44" strokeWidth="3" fill="none"/>
    <use href="#unity-cross" y="-107"/>
    <g transform="translate(0 -73) scale(1.15 1.08)">
      <use href="#unity-dome" fill="url(#hz-gold)"/>
      <path d="M0-32C-2-21-15-12-6 0M0-32C1-20 11-11 5 0" fill="none" stroke="#fff1a7" strokeWidth="3"/>
    </g>
    <use href="#unity-tower" x="-30"/>
    <use href="#unity-tower" x="30"/>
    <g transform="translate(-30 -54)">
      <use href="#unity-dome" fill="url(#hz-mint)"/>
      <path d="M-15-8L-5-17L2-10L10-16L16-11M-10-1L-5-6L2-1L11-7" fill="none" stroke="#ffe096" strokeWidth="3"/>
    </g>
    <g transform="translate(30 -54)">
      <use href="#unity-dome" fill="url(#hz-red)"/>
      <path d="M-15-10Q-3-13 1-29M-9-1Q9-6 10-19M4 0Q12-2 16-11" fill="none" stroke="#fff0d9" strokeWidth="4"/>
    </g>
    <path d="M-17 0V-22Q-16-34 0-42Q16-34 17-22V0" fill="#ffedcf"/>
    <path d="M-12 0V-20Q-11-29 0-34Q11-29 12-20V0" fill="#bf4242"/>
    <path d="M-20-24Q-17-37 0-44Q17-37 20-24" stroke="#179383" strokeWidth="4" fill="none"/>
    <Lamps windows="#unity-moscow-windows" place="moscow"/>
  </g>;
}

function Terem() {
  return <g transform="translate(377 132)">
    <defs>
      <path id="unity-wood-windows" d="M-18-26H-9V-10H-18Z M-4-26H5V-10H-4Z M10-26H19V-10H10Z M32-23H41V-10H32Z M32-47H41V-36H32Z M-4-48H5V-37H-4Z"/>
    </defs>
    <path d="M23 0V-52H49V0Z" fill="#a85a40"/>
    <path d="M37-87L41-68L55-51H19L32-68Z" fill="url(#unity-tile)"/>
    <path d="M19-52H55M27-32H50M37-87V-92" stroke="#f9c572" strokeWidth="3"/>
    <circle cx="37" cy="-93" r="2.6" fill="#ffa844"/>
    <path d="M-28 0V-33L0-60L28-33V0Z" fill="#d8793e"/>
    <path d="M-28-30H27M-28-22H27M-28-14H27M-28-6H27" stroke="#b65736" strokeWidth="2"/>
    <path d="M-33-30L-1-67H14L44-30Z" fill="#167d91"/>
    <path d="M-31-30L0-63L31-30Z" fill="#c85e34"/>
    <path d="M-35-29L6-70M35-29L-6-70" stroke="#ffdc8c" strokeWidth="4" strokeLinecap="round"/>
    <path d="M-26-30H26M-25-6H25M-24-30V-6M24-30V-6" fill="none" stroke="#ffd28b" strokeWidth="3"/>
    <use href="#unity-wood-windows" stroke="#ffe2a1" strokeWidth="4"/>
    <Lamps windows="#unity-wood-windows" place="terem"/>
    <path d="M-14-26V-10M0-26V-10M14-26V-10M-18-20H19" fill="none" stroke="#965136" strokeWidth="1.5"/>
  </g>;
}

export default function UnityPanorama() {
  return <>
    <Landscape/>
    <use href="#unity-pine" transform="translate(72 131) scale(1.16)"/>
    <use href="#unity-birch" transform="translate(92 132) scale(1.23)"/>
    <use href="#unity-birch" transform="translate(311 129) scale(1.17)"/>
    <use href="#unity-pine" transform="translate(330 132) scale(1.43)"/>
    <use href="#unity-pine" transform="translate(449 132) scale(1.21)"/>
    <KulSharif/>
    <Moscow/>
    <Terem/>
    <use href="#unity-pine" x="52" y="132"/>
    <use href="#unity-pine" transform="translate(102 133) scale(.68)"/>
    <use href="#unity-birch" x="193" y="134"/>
    <use href="#unity-pine" x="292" y="133"/>
    <use href="#unity-pine" transform="translate(344 132) scale(.83)"/>
    <use href="#unity-birch" x="435" y="134"/>
    <use href="#unity-pine" transform="translate(470 132) scale(.85)"/>
    <path d="M14 135Q52 127 78 129T144 130Q180 123 217 130T277 130Q310 122 345 128T415 130Q457 124 526 135Q271 142 14 135" fill="url(#unity-shore)"/>
    <g fill="none" strokeLinecap="round" strokeWidth="3">
      <path d="M70 141H160M107 147H142M202 143H290M268 149H301M329 141H449M390 148H416M171 152H222" stroke="var(--unity-wave)"/>
      <path className="unity-glint kazan" d="M153 145H180M123 152H150"/>
      <path className="unity-glint moscow" d="M222 141H259M234 147H249M241 155H252"/>
      <path className="unity-glint terem" d="M353 146H383M370 151H397"/>
    </g>
  </>;
}
