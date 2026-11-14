// Картинки для уроков: простые рисунки в SVG, без файлов и интернета. Имена — как в sputnik/lesson.py (PICTURES).
// Все рисунки в квадрате 400×400 на прозрачном фоне: экран урока ставит их в светящийся круг.

const svg = (body, defs = "") =>
  `<svg viewBox="0 0 400 400" xmlns="http://www.w3.org/2000/svg"><defs>${defs}</defs>${body}</svg>`;

const sparkles = (pts) => pts.map(([x, y, r, d]) =>
  `<circle cx="${x}" cy="${y}" r="${r}" fill="#F3E3C3"><animate attributeName="opacity" values="1;.25;1" dur="${d}s" repeatCount="indefinite"/></circle>`).join("");

function star(cx, cy, r, fill, dur) {
  const p = [];
  for (let i = 0; i < 10; i++) {
    const a = -Math.PI / 2 + (i * Math.PI) / 5, rr = i % 2 ? r * 0.45 : r;
    p.push(`${(cx + rr * Math.cos(a)).toFixed(1)},${(cy + rr * Math.sin(a)).toFixed(1)}`);
  }
  return `<polygon points="${p.join(" ")}" fill="${fill}" stroke="#FFF4D6" stroke-width="2" stroke-linejoin="round">
    <animate attributeName="opacity" values="1;.55;1" dur="${dur}s" repeatCount="indefinite"/></polygon>`;
}

export const ART = {
  "спутник": svg(`
    ${sparkles([[60, 70, 3, 2.1], [340, 320, 2.5, 1.7], [320, 60, 2, 2.6], [90, 200, 2, 1.9]])}
    <g stroke="#C6CDE0" stroke-width="4" stroke-linecap="round">
      <line x1="196" y1="196" x2="40" y2="300"/><line x1="200" y1="206" x2="70" y2="352"/>
      <line x1="208" y1="212" x2="128" y2="368"/><line x1="190" y1="186" x2="28" y2="236"/>
    </g>
    <circle cx="240" cy="160" r="78" fill="url(#sp-body)"/>
    <ellipse cx="214" cy="128" rx="30" ry="20" fill="#fff" opacity=".55" transform="rotate(-30 214 128)"/>
    <path d="M168 196 q72 40 146 -10" fill="none" stroke="#7E879F" stroke-width="3" opacity=".6"/>
    <g fill="none" stroke="#E9C27A" stroke-width="5" stroke-linecap="round">
      <path d="M322 92 a40 40 0 0 1 24 30"><animate attributeName="opacity" values="0;1;0" dur="1.2s" repeatCount="indefinite"/></path>
      <path d="M332 68 a70 70 0 0 1 40 54"><animate attributeName="opacity" values="0;1;0" dur="1.2s" begin=".3s" repeatCount="indefinite"/></path>
    </g>`,
    `<radialGradient id="sp-body" cx="38%" cy="32%" r="75%"><stop offset="0" stop-color="#FFFFFF"/>
      <stop offset=".45" stop-color="#C9CFDD"/><stop offset="1" stop-color="#59617A"/></radialGradient>`),

  "ракета": svg(`
    ${sparkles([[70, 80, 3, 1.8], [330, 70, 2.5, 2.4], [60, 260, 2, 2.2], [350, 230, 2, 1.6]])}
    <g transform="rotate(35 200 200)">
      <path d="M176 292 q24 90 24 90 q0 0 24 -90 z" fill="url(#rk-fire)">
        <animate attributeName="d" values="M176 292 q24 90 24 90 q0 0 24 -90 z;M176 292 q24 70 24 70 q0 0 24 -70 z;M176 292 q24 90 24 90 q0 0 24 -90 z" dur=".35s" repeatCount="indefinite"/></path>
      <path d="M160 250 l-34 52 l42 -10 z" fill="#D9573F"/><path d="M240 250 l34 52 l-42 -10 z" fill="#D9573F"/>
      <path d="M200 40 c44 38 52 120 40 252 h-80 c-12 -132 -4 -214 40 -252 z" fill="url(#rk-body)"/>
      <path d="M200 40 c22 19 34 44 40 74 h-80 c6 -30 18 -55 40 -74 z" fill="#D9573F"/>
      <circle cx="200" cy="160" r="26" fill="#C9973B"/><circle cx="200" cy="160" r="19" fill="url(#rk-win)"/>
      <ellipse cx="193" cy="153" rx="7" ry="5" fill="#fff" opacity=".7"/>
      <rect x="160" y="282" width="80" height="12" rx="4" fill="#8F9ABB"/>
      <path d="M200 250 v32" stroke="#D9573F" stroke-width="6"/>
    </g>`,
    `<linearGradient id="rk-body" x1="0" x2="1"><stop offset="0" stop-color="#C6CDE0"/><stop offset=".45" stop-color="#FFFFFF"/>
      <stop offset="1" stop-color="#A3ACC4"/></linearGradient>
     <radialGradient id="rk-win" cx="40%" cy="35%"><stop offset="0" stop-color="#8FD3FF"/><stop offset="1" stop-color="#1E4FA0"/></radialGradient>
     <linearGradient id="rk-fire" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFF2B0"/>
      <stop offset=".45" stop-color="#FFB13B"/><stop offset="1" stop-color="#E5482F" stop-opacity="0"/></linearGradient>`),

  "луна": svg(`
    <circle cx="200" cy="200" r="150" fill="#F3E3C3" opacity=".12"/>
    <circle cx="200" cy="200" r="128" fill="url(#mn-body)"/>
    <g fill="#B9AE95" opacity=".8">
      <circle cx="150" cy="150" r="24"/><circle cx="240" cy="122" r="14"/><circle cx="250" cy="236" r="32"/>
      <circle cx="160" cy="262" r="16"/><circle cx="200" cy="190" r="9"/><circle cx="296" cy="180" r="11"/>
    </g>
    <g fill="#E8DCC0"><circle cx="146" cy="146" r="18"/><circle cx="244" cy="230" r="25"/><circle cx="157" cy="258" r="11"/></g>
    ${sparkles([[50, 60, 3, 2], [350, 330, 2.5, 1.7], [340, 70, 2, 2.4], [60, 340, 2, 1.9]])}`,
    `<radialGradient id="mn-body" cx="40%" cy="35%" r="70%"><stop offset="0" stop-color="#FFF9E6"/>
      <stop offset=".7" stop-color="#DCCFAE"/><stop offset="1" stop-color="#A89C80"/></radialGradient>`),

  "солнце": svg(`
    <g transform="translate(200 200)">
      <g><animateTransform attributeName="transform" type="rotate" from="0" to="360" dur="40s" repeatCount="indefinite"/>
        ${Array.from({ length: 12 }, (_, i) => `<path d="M-14 -118 L0 -176 L14 -118 Z" fill="#FFC23D" transform="rotate(${i * 30})"/>`).join("")}
        ${Array.from({ length: 12 }, (_, i) => `<path d="M-8 -116 L0 -150 L8 -116 Z" fill="#FFE07A" transform="rotate(${i * 30 + 15})"/>`).join("")}
      </g>
      <circle r="124" fill="#FFC23D"/>
      <circle r="114" fill="url(#sn-body)"/>
      <ellipse cx="-34" cy="-38" rx="34" ry="22" fill="#FFF6C8" opacity=".55" transform="rotate(-35 -34 -38)"/>
    </g>`,
    `<radialGradient id="sn-body" cx="42%" cy="38%" r="70%"><stop offset="0" stop-color="#FFF3A6"/>
      <stop offset=".55" stop-color="#FFC23D"/><stop offset="1" stop-color="#F08A1C"/></radialGradient>`),

  "звёзды": svg(`
    ${star(200, 190, 92, "#FFD45C", 2.4)}${star(82, 96, 38, "#FFE48F", 1.8)}${star(320, 92, 30, "#FFE48F", 2.9)}
    ${star(318, 300, 44, "#FFD45C", 2.1)}${star(86, 300, 26, "#FFE48F", 1.6)}
    ${sparkles([[150, 60, 3, 1.5], [250, 350, 3, 2.2], [370, 200, 2.5, 1.9], [30, 200, 2.5, 2.6], [200, 330, 2, 1.7]])}`),

  "земля": svg(`
    <circle cx="200" cy="200" r="150" fill="#5DB7FF" opacity=".16"/>
    <circle cx="200" cy="200" r="132" fill="url(#ea-sea)"/>
    <g fill="#5FB35A">
      <path d="M118 120 c26 -24 70 -22 82 4 c10 22 -16 30 -10 52 c6 22 -26 34 -44 20 c-16 -12 -40 -6 -44 -30 c-4 -20 4 -34 16 -46 z"/>
      <path d="M236 152 c24 -10 52 4 58 28 c6 24 -10 34 -6 58 c4 24 -22 46 -42 36 c-18 -8 -10 -34 -22 -50 c-14 -18 -14 -62 12 -72 z"/>
      <path d="M126 252 c18 -6 40 4 42 22 c2 16 -16 26 -32 22 c-16 -4 -26 -38 -10 -44 z"/>
    </g>
    <g fill="#fff" opacity=".75">
      <path d="M100 196 q30 -14 60 0 q-30 10 -60 0 z"/><path d="M220 110 q34 -14 70 2 q-36 10 -70 -2 z"/>
      <path d="M190 300 q30 -12 64 0 q-32 10 -64 0 z"/>
    </g>
    <circle cx="200" cy="200" r="132" fill="url(#ea-shade)"/>
    ${sparkles([[50, 60, 3, 2], [350, 330, 2.5, 1.7], [340, 70, 2, 2.4], [60, 340, 2, 1.9]])}`,
    `<radialGradient id="ea-sea" cx="40%" cy="35%" r="70%"><stop offset="0" stop-color="#7FD0FF"/>
      <stop offset=".7" stop-color="#2F7FD8"/><stop offset="1" stop-color="#1A4E9A"/></radialGradient>
     <radialGradient id="ea-shade" cx="35%" cy="30%" r="80%"><stop offset=".55" stop-color="#000" stop-opacity="0"/>
      <stop offset="1" stop-color="#061026" stop-opacity=".55"/></radialGradient>`),

  "космонавт": svg(`
    ${sparkles([[50, 70, 3, 2], [350, 320, 2.5, 1.7], [340, 60, 2, 2.4], [60, 330, 2, 1.9]])}
    <g><animateTransform attributeName="transform" type="translate" values="0 0;0 -10;0 0" dur="4s" repeatCount="indefinite"/>
      <rect x="128" y="196" width="144" height="120" rx="40" fill="#C6CDE0"/>
      <rect x="140" y="190" width="120" height="132" rx="44" fill="url(#cs-suit)"/>
      <path d="M144 220 q-50 10 -56 -40" stroke="url(#cs-suit)" stroke-width="34" stroke-linecap="round" fill="none"/>
      <path d="M256 220 q46 18 58 70" stroke="url(#cs-suit)" stroke-width="34" stroke-linecap="round" fill="none"/>
      <circle cx="88" cy="176" r="19" fill="#E9C27A"/><circle cx="316" cy="294" r="19" fill="#E9C27A"/>
      <rect x="160" y="300" width="34" height="62" rx="16" fill="url(#cs-suit)"/>
      <rect x="206" y="300" width="34" height="62" rx="16" fill="url(#cs-suit)"/>
      <rect x="156" y="350" width="42" height="22" rx="10" fill="#8F9ABB"/><rect x="202" y="350" width="42" height="22" rx="10" fill="#8F9ABB"/>
      <rect x="178" y="236" width="44" height="30" rx="6" fill="#8F9ABB"/>
      <circle cx="190" cy="251" r="5" fill="#D9573F"/><circle cx="210" cy="251" r="5" fill="#5DB7FF"/>
      <circle cx="200" cy="132" r="76" fill="url(#cs-suit)"/>
      <rect x="138" y="96" width="124" height="82" rx="40" fill="url(#cs-visor)"/>
      <path d="M156 116 q16 -14 40 -12" stroke="#fff" stroke-width="8" stroke-linecap="round" fill="none" opacity=".7"/>
    </g>`,
    `<linearGradient id="cs-suit" x1="0" x2="1" y1="0" y2="1"><stop offset="0" stop-color="#FFFFFF"/><stop offset="1" stop-color="#C6CDE0"/></linearGradient>
     <linearGradient id="cs-visor" x1="0" x2="1" y1="0" y2="1"><stop offset="0" stop-color="#3A6CC8"/><stop offset=".6" stop-color="#16295A"/>
      <stop offset="1" stop-color="#C9973B"/></linearGradient>`),

  "планеты": svg(`
    <circle cx="-150" cy="200" r="200" fill="url(#pl-sun)"/>
    <g fill="none" stroke="#8F9ABB" stroke-width="1.5" opacity=".35">
      ${[95, 125, 160, 195, 245, 300, 345, 385].map((x) => `<circle cx="-150" cy="200" r="${x + 150}"/>`).join("")}
    </g>
    <circle cx="95" cy="200" r="7" fill="#B9A58A"/>
    <circle cx="125" cy="200" r="12" fill="#E8C37A"/>
    <circle cx="160" cy="200" r="13" fill="#3F8FE0"/><path d="M152 196 q6 -6 12 0 q-4 6 -12 0z" fill="#5FB35A"/>
    <circle cx="195" cy="200" r="10" fill="#D9603F"/>
    <circle cx="245" cy="200" r="30" fill="url(#pl-jup)"/>
    <ellipse cx="300" cy="200" rx="40" ry="9" fill="none" stroke="#E9C27A" stroke-width="5" transform="rotate(-18 300 200)"/>
    <circle cx="300" cy="200" r="22" fill="#E8C98A"/>
    <path d="M262 212 a40 9 -18 0 0 76 -24" fill="none" stroke="#E9C27A" stroke-width="5"/>
    <circle cx="345" cy="200" r="15" fill="#8FDCE6"/>
    <circle cx="385" cy="200" r="14" fill="#4D6FE8"/>`,
    `<radialGradient id="pl-sun" cx="80%" cy="50%" r="60%"><stop offset="0" stop-color="#FFF3A6"/><stop offset=".6" stop-color="#FFC23D"/>
      <stop offset="1" stop-color="#F08A1C"/></radialGradient>
     <linearGradient id="pl-jup" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#E8C9A0"/><stop offset=".25" stop-color="#C98E5A"/>
      <stop offset=".4" stop-color="#F0DDBF"/><stop offset=".6" stop-color="#B9774A"/><stop offset=".8" stop-color="#EBD3AE"/>
      <stop offset="1" stop-color="#C98E5A"/></linearGradient>`),

  "сатурн": svg(`
    <g transform="rotate(-18 200 200)">
      <ellipse cx="200" cy="200" rx="168" ry="44" fill="none" stroke="url(#st-ring)" stroke-width="22"/>
      <circle cx="200" cy="200" r="98" fill="url(#st-body)"/>
      <path d="M32 200 a168 44 0 0 0 336 0" fill="none" stroke="url(#st-ring)" stroke-width="22"/>
      <path d="M32 200 a168 44 0 0 0 336 0" fill="none" stroke="#5A4A33" stroke-width="2" opacity=".5"/>
    </g>
    ${sparkles([[50, 60, 3, 2], [350, 330, 2.5, 1.7], [340, 70, 2, 2.4], [60, 340, 2, 1.9]])}`,
    `<linearGradient id="st-body" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#F5E3B8"/><stop offset=".3" stop-color="#E0B978"/>
      <stop offset=".45" stop-color="#F3DDB0"/><stop offset=".7" stop-color="#D1A260"/><stop offset="1" stop-color="#A97C40"/></linearGradient>
     <linearGradient id="st-ring" x1="0" x2="1"><stop offset="0" stop-color="#C9973B"/><stop offset=".5" stop-color="#F3E3C3"/>
      <stop offset="1" stop-color="#C9973B"/></linearGradient>`),

  "комета": svg(`
    <path d="M300 110 L40 330 L80 350 Z" fill="url(#cm-tail)"/>
    <path d="M300 110 L60 300 L110 360 Z" fill="url(#cm-tail2)"/>
    <circle cx="300" cy="110" r="46" fill="#BFE6FF" opacity=".25"/>
    <circle cx="300" cy="110" r="26" fill="url(#cm-head)"/>
    ${sparkles([[80, 80, 3, 2], [350, 330, 2.5, 1.7], [200, 50, 2, 2.4], [360, 220, 2, 1.9]])}`,
    `<linearGradient id="cm-tail" x1="1" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#BFE6FF" stop-opacity=".9"/>
      <stop offset="1" stop-color="#5DB7FF" stop-opacity="0"/></linearGradient>
     <linearGradient id="cm-tail2" x1="1" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFF4D6" stop-opacity=".7"/>
      <stop offset="1" stop-color="#E9C27A" stop-opacity="0"/></linearGradient>
     <radialGradient id="cm-head" cx="40%" cy="40%"><stop offset="0" stop-color="#fff"/><stop offset="1" stop-color="#8FD3FF"/></radialGradient>`),

  "микрофон": svg(`
    <g fill="none" stroke="#E9C27A" stroke-width="7" stroke-linecap="round">
      <path d="M96 150 a110 110 0 0 0 0 120"><animate attributeName="opacity" values=".2;1;.2" dur="1.4s" repeatCount="indefinite"/></path>
      <path d="M66 120 a150 150 0 0 0 0 180"><animate attributeName="opacity" values=".2;1;.2" dur="1.4s" begin=".35s" repeatCount="indefinite"/></path>
      <path d="M304 150 a110 110 0 0 1 0 120"><animate attributeName="opacity" values=".2;1;.2" dur="1.4s" repeatCount="indefinite"/></path>
      <path d="M334 120 a150 150 0 0 1 0 180"><animate attributeName="opacity" values=".2;1;.2" dur="1.4s" begin=".35s" repeatCount="indefinite"/></path>
    </g>
    <rect x="150" y="60" width="100" height="170" rx="50" fill="url(#mc-head)"/>
    <g stroke="#59617A" stroke-width="3" opacity=".6">
      <line x1="160" y1="110" x2="240" y2="110"/><line x1="156" y1="140" x2="244" y2="140"/><line x1="156" y1="170" x2="244" y2="170"/>
      <line x1="160" y1="200" x2="240" y2="200"/>
    </g>
    <path d="M120 190 v20 a80 80 0 0 0 160 0 v-20" fill="none" stroke="#C6CDE0" stroke-width="12" stroke-linecap="round"/>
    <rect x="192" y="288" width="16" height="50" fill="#C6CDE0"/>
    <rect x="140" y="334" width="120" height="18" rx="9" fill="#8F9ABB"/>`,
    `<linearGradient id="mc-head" x1="0" x2="1"><stop offset="0" stop-color="#8F9ABB"/><stop offset=".45" stop-color="#F3F5FA"/>
      <stop offset="1" stop-color="#7E879F"/></linearGradient>`),

  "компьютер": svg(`
    <rect x="70" y="70" width="260" height="180" rx="16" fill="#C6CDE0"/>
    <rect x="86" y="86" width="228" height="148" rx="8" fill="url(#pc-screen)"/>
    <g font-family="monospace" font-size="22" font-weight="bold" fill="#8FD3FF">
      <text x="104" y="124">1 0 1 1 0</text><text x="150" y="160" fill="#E9C27A">0 1 1 0 1</text><text x="110" y="196">1 1 0 0 1</text>
      <text x="196" y="222" fill="#E9C27A">0 1 0</text>
      <animate attributeName="opacity" values="1;.5;1" dur="1.6s" repeatCount="indefinite"/>
    </g>
    <path d="M40 270 h320 l-26 44 h-268 z" fill="url(#pc-base)"/>
    <rect x="168" y="282" width="64" height="12" rx="6" fill="#59617A"/>
    <rect x="40" y="262" width="320" height="10" rx="4" fill="#8F9ABB"/>`,
    `<linearGradient id="pc-screen" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#16295A"/><stop offset="1" stop-color="#0A1430"/></linearGradient>
     <linearGradient id="pc-base" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#E6E9F2"/><stop offset="1" stop-color="#8F9ABB"/></linearGradient>`),

  "колонка": svg(`<g transform="translate(-28 0)">
    <g fill="none" stroke="#E9C27A" stroke-width="7" stroke-linecap="round">
      <path d="M300 150 a90 90 0 0 1 0 100"><animate attributeName="opacity" values=".2;1;.2" dur="1.1s" repeatCount="indefinite"/></path>
      <path d="M330 120 a130 130 0 0 1 0 160"><animate attributeName="opacity" values=".2;1;.2" dur="1.1s" begin=".25s" repeatCount="indefinite"/></path>
      <path d="M360 90 a170 170 0 0 1 0 220"><animate attributeName="opacity" values=".2;1;.2" dur="1.1s" begin=".5s" repeatCount="indefinite"/></path>
    </g>
    <rect x="100" y="50" width="170" height="300" rx="26" fill="url(#sk-box)"/>
    <circle cx="185" cy="122" r="34" fill="#16295A"/><circle cx="185" cy="122" r="14" fill="#59617A"/>
    <circle cx="185" cy="252" r="66" fill="#16295A"/><circle cx="185" cy="252" r="44" fill="url(#sk-cone)">
      <animate attributeName="r" values="44;48;44" dur=".35s" repeatCount="indefinite"/></circle>
    <circle cx="185" cy="252" r="14" fill="#8F9ABB"/></g>`,
    `<linearGradient id="sk-box" x1="0" x2="1"><stop offset="0" stop-color="#2A3A66"/><stop offset=".5" stop-color="#3D5288"/>
      <stop offset="1" stop-color="#22305A"/></linearGradient>
     <radialGradient id="sk-cone" cx="50%" cy="50%"><stop offset="0" stop-color="#8F9ABB"/><stop offset="1" stop-color="#2A3A66"/></radialGradient>`),

  "робот": svg(`
    <line x1="200" y1="56" x2="200" y2="96" stroke="#C6CDE0" stroke-width="8"/>
    <circle cx="200" cy="50" r="14" fill="#D9573F"><animate attributeName="fill" values="#D9573F;#FFB13B;#D9573F" dur="1.2s" repeatCount="indefinite"/></circle>
    <rect x="120" y="94" width="160" height="116" rx="26" fill="url(#rb-metal)"/>
    <rect x="140" y="118" width="120" height="56" rx="18" fill="#16295A"/>
    <circle cx="172" cy="146" r="13" fill="#8FD3FF"><animate attributeName="r" values="13;13;2;13" keyTimes="0;.9;.95;1" dur="4s" repeatCount="indefinite"/></circle>
    <circle cx="228" cy="146" r="13" fill="#8FD3FF"><animate attributeName="r" values="13;13;2;13" keyTimes="0;.9;.95;1" dur="4s" repeatCount="indefinite"/></circle>
    <rect x="176" y="186" width="48" height="8" rx="4" fill="#59617A"/>
    <rect x="132" y="222" width="136" height="106" rx="22" fill="url(#rb-metal)"/>
    <circle cx="200" cy="262" r="16" fill="#E9C27A"/><rect x="160" y="296" width="80" height="10" rx="5" fill="#8F9ABB"/>
    <path d="M132 240 q-46 10 -50 60" stroke="#C6CDE0" stroke-width="22" stroke-linecap="round" fill="none"/>
    <path d="M268 240 q46 -10 56 -60" stroke="#C6CDE0" stroke-width="22" stroke-linecap="round" fill="none"/>
    <rect x="152" y="326" width="30" height="40" rx="10" fill="#8F9ABB"/><rect x="218" y="326" width="30" height="40" rx="10" fill="#8F9ABB"/>`,
    `<linearGradient id="rb-metal" x1="0" x2="1" y1="0" y2="1"><stop offset="0" stop-color="#F3F5FA"/><stop offset="1" stop-color="#8F9ABB"/></linearGradient>`),

  "марс": svg(`
    <circle cx="200" cy="200" r="148" fill="#E0603F" opacity=".14"/>
    <circle cx="200" cy="200" r="128" fill="url(#ms-body)"/>
    <g fill="#9E3A22" opacity=".55">
      <path d="M120 170 c20 -16 54 -10 60 8 c6 18 -20 26 -42 22 c-20 -4 -32 -18 -18 -30 z"/>
      <path d="M220 230 c26 -10 64 0 68 20 c4 18 -30 26 -52 20 c-22 -6 -34 -32 -16 -40 z"/>
      <path d="M150 270 c14 -4 30 2 30 12 c0 10 -16 14 -28 10 c-12 -4 -14 -18 -2 -22 z"/>
    </g>
    <ellipse cx="200" cy="84" rx="40" ry="12" fill="#FFF4EC" opacity=".9"/>
    <circle cx="200" cy="200" r="128" fill="url(#ms-shade)"/>
    ${sparkles([[50, 60, 3, 2], [350, 330, 2.5, 1.7], [340, 70, 2, 2.4], [60, 340, 2, 1.9]])}`,
    `<radialGradient id="ms-body" cx="40%" cy="35%" r="70%"><stop offset="0" stop-color="#FF9A6B"/>
      <stop offset=".7" stop-color="#D9573F"/><stop offset="1" stop-color="#8E2F1C"/></radialGradient>
     <radialGradient id="ms-shade" cx="35%" cy="30%" r="80%"><stop offset=".55" stop-color="#000" stop-opacity="0"/>
      <stop offset="1" stop-color="#061026" stop-opacity=".5"/></radialGradient>`),

  "астероид": svg(`
    <path d="M110 150 C120 96 190 70 246 92 C300 110 330 160 312 214 C296 268 246 316 182 306 C122 298 84 250 92 204 C96 184 104 168 110 150 Z" fill="url(#as-body)"/>
    <g fill="#5E5A66" opacity=".75"><circle cx="170" cy="150" r="22"/><circle cx="246" cy="198" r="30"/><circle cx="176" cy="250" r="16"/><circle cx="262" cy="130" r="10"/></g>
    <g fill="#B4AEB9" opacity=".6"><circle cx="165" cy="145" r="15"/><circle cx="240" cy="191" r="21"/><circle cx="173" cy="247" r="10"/></g>`,
    `<radialGradient id="as-body" cx="38%" cy="32%" r="75%"><stop offset="0" stop-color="#B9B3BE"/>
      <stop offset=".6" stop-color="#7C7684"/><stop offset="1" stop-color="#45414D"/></radialGradient>`),
};

// Превью облика для карточек выбора на уроке
export const SKIN_ART = {
  sputnik: svg(`
    <g stroke="#C6CDE0" stroke-width="5" stroke-linecap="round">
      <line x1="150" y1="226" x2="30" y2="330"/><line x1="160" y1="240" x2="70" y2="378"/>
      <line x1="140" y1="200" x2="14" y2="262"/><line x1="176" y1="250" x2="130" y2="388"/>
    </g>
    <circle cx="225" cy="175" r="118" fill="url(#sk-sp)"/>
    <path d="M118 230 a118 118 0 0 0 170 50" fill="none" stroke="#8F9ABB" stroke-width="4" opacity=".7"/>
    <ellipse cx="180" cy="110" rx="40" ry="20" fill="#fff" opacity=".35" transform="rotate(-30 180 110)"/>
    <rect x="178" y="146" width="22" height="40" rx="11" fill="#FFE7A8"/><rect x="250" y="146" width="22" height="40" rx="11" fill="#FFE7A8"/>
    <path d="M196 226 q29 14 58 0" stroke="#FFE7A8" stroke-width="6" fill="none" stroke-linecap="round"/>`,
    `<radialGradient id="sk-sp" cx="38%" cy="30%" r="80%"><stop offset="0" stop-color="#5A6687"/>
      <stop offset=".55" stop-color="#1E2A4A"/><stop offset="1" stop-color="#0A1022"/></radialGradient>`),
  classic: svg(`<circle cx="200" cy="200" r="150" fill="none" stroke="#C9973B" stroke-width="3" opacity=".4"/>
    <ellipse cx="200" cy="200" rx="100" ry="130" fill="none" stroke="#E9C27A" stroke-width="4"/>
    <path d="M110 170 q90 -40 180 0 M106 230 q94 40 188 0 M200 70 v260 M140 100 q-20 100 0 200 M260 100 q20 100 0 200" fill="none" stroke="#C9973B" stroke-width="2.5" opacity=".7"/>
    <ellipse cx="160" cy="180" rx="18" ry="10" fill="#FFE7A8"/><ellipse cx="240" cy="180" rx="18" ry="10" fill="#FFE7A8"/>
    <path d="M168 262 q32 18 64 0" stroke="#FFE7A8" stroke-width="6" fill="none" stroke-linecap="round"/>`),
  mask: svg(`${Array.from({ length: 140 }, (_, i) => {
      const a = (i / 140) * Math.PI * 2 * 7, r = 40 + (i / 140) * 100;
      const x = 200 + Math.cos(a) * r * 0.78, y = 205 + Math.sin(a) * r;
      return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3" fill="#7FD0FF" opacity="${(0.4 + (i % 5) / 8).toFixed(2)}"/>`;
    }).join("")}
    <ellipse cx="160" cy="180" rx="22" ry="12" fill="#050A16" stroke="#8FD3FF" stroke-width="3"/>
    <ellipse cx="240" cy="180" rx="22" ry="12" fill="#050A16" stroke="#8FD3FF" stroke-width="3"/>
    <path d="M170 270 q30 14 60 0" stroke="#8FD3FF" stroke-width="5" fill="none" stroke-linecap="round"/>`),
  orb: svg(`<ellipse cx="200" cy="210" rx="170" ry="34" fill="none" stroke="#E9C27A" stroke-width="5" opacity=".8"/>
    <circle cx="200" cy="200" r="120" fill="url(#ob-body)"/>
    <path d="M30 210 a170 34 0 0 0 340 0" fill="none" stroke="#E9C27A" stroke-width="5"/>
    <rect x="148" y="172" width="34" height="14" rx="7" fill="#FFF4D6"/><rect x="218" y="172" width="34" height="14" rx="7" fill="#FFF4D6"/>
    <path d="M176 248 h48" stroke="#FFF4D6" stroke-width="6" stroke-linecap="round"/>`,
    `<radialGradient id="ob-body" cx="40%" cy="35%" r="75%"><stop offset="0" stop-color="#5D7BC8"/><stop offset="1" stop-color="#16295A"/></radialGradient>`),
  snowglobe: svg(`<path d="M118 300 L282 300 L304 352 L96 352 Z" fill="#7A4A26"/>
    <rect x="88" y="350" width="224" height="16" rx="6" fill="#5B3820"/>
    <rect x="114" y="294" width="172" height="9" rx="4" fill="#D9A548"/>
    <circle cx="200" cy="180" r="128" fill="url(#sg-glass)" stroke="#BFD8FF" stroke-width="3" opacity=".95"/>
    <ellipse cx="200" cy="268" rx="100" ry="30" fill="#C9D5EA"/>
    <path d="M128 262 l18 -46 l18 46 Z M134 236 l12 -30 l12 30 Z" fill="#2E6B47"/>
    <path d="M232 262 v-26 h40 v26 Z" fill="#7A4A2A"/><path d="M226 238 l26 -22 l26 22 Z" fill="#DCE5F4"/>
    <rect x="246" y="244" width="10" height="10" fill="#FFC070"/>
    <path d="M110 128 a100 100 0 0 1 60 -62" stroke="#fff" stroke-width="7" fill="none" stroke-linecap="round" opacity=".45"/>
    <rect x="160" y="140" width="22" height="40" rx="11" fill="#FFE7A8"/><rect x="218" y="140" width="22" height="40" rx="11" fill="#FFE7A8"/>
    <path d="M172 214 q28 14 56 0" stroke="#FFE7A8" stroke-width="5" fill="none" stroke-linecap="round"/>
    ${[[150, 110], [250, 96], [282, 170], [118, 190], [196, 92], [236, 196]].map(([x, y]) => `<circle cx="${x}" cy="${y}" r="4" fill="#fff" opacity=".85"/>`).join("")}`,
    `<radialGradient id="sg-glass" cx="45%" cy="40%" r="70%"><stop offset="0" stop-color="#22355F"/><stop offset="1" stop-color="#0E1A36"/></radialGradient>`),
  snowman: svg(`<circle cx="200" cy="200" r="190" fill="url(#sm-halo)"/>
    <circle cx="200" cy="335" r="80" fill="url(#sm-snow)"/>
    <circle cx="200" cy="236" r="62" fill="url(#sm-snow)"/>
    <circle cx="200" cy="128" r="74" fill="url(#sm-snow)"/>
    <path d="M168 66 L176 26 L236 30 L240 72 Z" fill="#3E74C4" transform="rotate(-12 204 50)"/>
    <rect x="160" y="62" width="88" height="10" rx="5" fill="#F4F6FB" transform="rotate(-12 204 50)"/>
    <path d="M142 236 L86 200 M258 236 L314 200" stroke="#6B4630" stroke-width="8" stroke-linecap="round"/>
    <ellipse cx="80" cy="192" rx="16" ry="19" fill="#C8323C"/><ellipse cx="320" cy="192" rx="16" ry="19" fill="#C8323C"/>
    <path d="M142 186 q58 26 116 0 l0 20 q-58 26 -116 0 Z" fill="#C8323C"/>
    <path d="M224 204 l14 54 l-22 6 l-10 -56 Z" fill="#C8323C"/><path d="M228 222 l9 -2 M232 240 l9 -2" stroke="#F6EEE4" stroke-width="5"/>
    <ellipse cx="176" cy="116" rx="11" ry="14" fill="#1B1A26"/><ellipse cx="224" cy="116" rx="11" ry="14" fill="#1B1A26"/>
    <circle cx="172" cy="110" r="4" fill="#fff"/><circle cx="220" cy="110" r="4" fill="#fff"/>
    <ellipse cx="160" cy="146" rx="13" ry="8" fill="#FF8296" opacity=".55"/><ellipse cx="240" cy="146" rx="13" ry="8" fill="#FF8296" opacity=".55"/>
    <path d="M198 128 L222 136 L198 140 Z" fill="#F08236"/>
    <path d="M182 152 q18 14 36 0 q-18 6 -36 0 Z" fill="#4A2433" stroke="#4A2433" stroke-width="3" stroke-linejoin="round"/>
    <circle cx="200" cy="246" r="6" fill="#1B1A26"/><circle cx="200" cy="272" r="6" fill="#1B1A26"/>`,
    `<radialGradient id="sm-snow" cx="38%" cy="32%" r="80%"><stop offset="0" stop-color="#FFFFFF"/><stop offset=".75" stop-color="#E2EAF8"/><stop offset="1" stop-color="#B8C6E2"/></radialGradient>
     <radialGradient id="sm-halo"><stop offset="0" stop-color="#BED7FF" stop-opacity=".35"/><stop offset="1" stop-color="#BED7FF" stop-opacity="0"/></radialGradient>`),
};
