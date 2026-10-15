// Спокойный ролик для воспитателя: как пройдёт «Папин урок» со Спутником (1920×1080, 30 кадров/с).
// Сценарий и время реплик — promo/build/lesson/timeline.json (его пишет promo/lesson_video.py).
// Тот же интерфейс, что у promo.js: promo.start(timeline, lines), promo.frame() → JPEG; кадры забирает promo/render.py.
import { SputnikFace } from "../sputnik.js";
import { ART, SKIN_ART } from "../art.js";

const W = 1920, H = 1080;
const GOLD = "#C9973B", GOLD_LIGHT = "#E9C27A", CREAM = "#F3E3C3", MIST = "#C6CDE0", NAVY = "#0F1A33";
const ICE = "#BFE6FF";

const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const seg = (t, a, b) => clamp((t - a) / (b - a));
const easeOut = (x) => 1 - Math.pow(1 - x, 3);
const easeInOut = (x) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
// появление в [a, a+inT], исчезновение в [b-outT, b]
const life = (t, a, b, inT = 0.6, outT = 0.5) => Math.min(easeOut(seg(t, a, a + inT)), 1 - easeOut(seg(t, b - outT, b)));

const out = document.getElementById("out");
const ctx = out.getContext("2d");
let face, tl, lines, frameNo = 0;
const img = {};

async function loadFonts() {
  const list = [
    ["Manrope", "../fonts/manrope-cyrillic-400-normal.woff2", "400"],
    ["Manrope", "../fonts/manrope-latin-400-normal.woff2", "400"],
    ["Manrope", "../fonts/manrope-cyrillic-600-normal.woff2", "600"],
    ["Manrope", "../fonts/manrope-latin-600-normal.woff2", "600"],
    ["Cormorant Garamond", "../fonts/cormorant-garamond-cyrillic-500-normal.woff2", "500"],
    ["Cormorant Garamond", "../fonts/cormorant-garamond-latin-500-normal.woff2", "500"],
  ];
  for (const [family, url, weight] of list) document.fonts.add(await new FontFace(family, `url(${url})`, { weight }).load());
}

async function loadArt() {
  const all = { ...ART, ...Object.fromEntries(Object.entries(SKIN_ART).map(([k, v]) => [`skin:${k}`, v])) };
  await Promise.all(Object.entries(all).map(async ([name, svg]) => {
    const im = new Image(400, 400);
    im.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
    await im.decode();
    img[name] = im;
  }));
}

// --- рисование ---

function text(str, x, y, { size = 40, font = "Manrope", weight = 400, color = CREAM, align = "left", alpha = 1, spacing = 0, glow = 0 } = {}) {
  if (alpha <= 0.001 || !str) return;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.font = `${weight} ${size}px "${font}"`;
  ctx.textAlign = align;
  ctx.textBaseline = "middle";
  ctx.letterSpacing = `${spacing}px`;
  if (glow) { ctx.shadowColor = color; ctx.shadowBlur = glow; }
  ctx.fillStyle = color;
  ctx.fillText(str, x, y);
  ctx.restore();
}

function wrap(str, size, font, weight, maxW) {
  ctx.save();
  ctx.font = `${weight} ${size}px "${font}"`;
  const out = [];
  let cur = "";
  for (const word of str.split(" ")) {
    const next = cur ? `${cur} ${word}` : word;
    if (ctx.measureText(next).width > maxW && cur) { out.push(cur); cur = word; } else cur = next;
  }
  if (cur) out.push(cur);
  ctx.restore();
  return out;
}

function roundRect(x, y, w, h, r) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
}

// картинка урока в светящемся круге (как на экране урока)
function picture(name, cx, cy, r, alpha = 1, scale = 1) {
  if (alpha <= 0.001 || !img[name]) return;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.translate(cx, cy);
  ctx.scale(scale, scale);
  const g = ctx.createRadialGradient(0, 0, r * 0.2, 0, 0, r);
  g.addColorStop(0, "rgba(40, 66, 120, 0.85)");
  g.addColorStop(1, "rgba(12, 20, 40, 0.55)");
  ctx.fillStyle = g;
  ctx.beginPath(); ctx.arc(0, 0, r, 0, Math.PI * 2); ctx.fill();
  ctx.lineWidth = 2.5; ctx.strokeStyle = "rgba(201, 151, 59, 0.55)"; ctx.stroke();
  const s = r * 1.55;
  ctx.drawImage(img[name], -s / 2, -s / 2, s, s);
  ctx.restore();
}

function kicker(t) {
  const k = 1 - seg(t, tl.duration - 2.5, tl.duration - 1.2);
  text("ПАПИНЫ УРОКИ  ·  СПУТНИК", 96, 76, { size: 24, weight: 600, color: GOLD, spacing: 6, alpha: Math.min(seg(t, 1, 2.5), k) });
}

// субтитры: текущая реплика внизу, на тёмной плашке
function captions(t) {
  for (const s of tl.scenes) for (const l of s.lines) {
    const a = life(t, l.t - 0.15, l.t + l.duration + 0.7, 0.25, 0.35);
    if (a <= 0) continue;
    const rows = wrap(l.text, 40, "Manrope", 400, 1500);
    const h = rows.length * 54 + 36;
    const y0 = H - 70 - h;
    ctx.save();
    ctx.globalAlpha = a * 0.78;
    ctx.fillStyle = "#050A16";
    let w = 0;
    ctx.font = `400 40px "Manrope"`;
    for (const r of rows) w = Math.max(w, ctx.measureText(r).width);
    roundRect(W / 2 - w / 2 - 36, y0, w + 72, h, 18);
    ctx.fill();
    ctx.restore();
    rows.forEach((r, i) => text(r, W / 2, y0 + 18 + 27 + i * 54, { size: 40, align: "center", color: CREAM, alpha: a }));
  }
}

// --- сцены ---

const PANEL_X = 1000; // левая граница правой части кадра: лицо Спутника слева

function heading(s, t, step) {
  const a = life(t, s.start + 0.2, s.end);
  if (step) text(`ЭТАП ${step} ИЗ 6`, PANEL_X, 210, { size: 26, weight: 600, color: GOLD, spacing: 6, alpha: a });
  text(s.title, PANEL_X, step ? 280 : 250, { size: 76, font: "Cormorant Garamond", weight: 500, color: CREAM, alpha: a });
  return a;
}

const SCENES = {
  title(s, t) {
    const a = life(t, s.start + 0.6, s.end, 1.2, 0.8);
    text("Папины уроки", W / 2, 760, { size: 132, font: "Cormorant Garamond", weight: 500, color: GOLD_LIGHT, align: "center", alpha: a, glow: 24 });
    text("Космос и как устроен робот — урок со Спутником", W / 2, 860, { size: 40, color: MIST, align: "center", alpha: life(t, s.start + 1.4, s.end, 1.2, 0.8) });
  },
  idea(s, t) {
    const a = life(t, s.start + 0.2, s.end);
    picture("спутник", 1180, 470, 180, a, 0.9 + 0.1 * easeOut(seg(t, s.start, s.start + 1)));
    picture("робот", 1560, 470, 180, life(t, s.start + 0.9, s.end), 0.9 + 0.1 * easeOut(seg(t, s.start + 0.9, s.start + 1.9)));
    text("Космос", 1180, 700, { size: 44, font: "Cormorant Garamond", weight: 500, align: "center", color: CREAM, alpha: a });
    text("Как устроен робот", 1560, 700, { size: 44, font: "Cormorant Garamond", weight: 500, align: "center", color: CREAM, alpha: life(t, s.start + 0.9, s.end) });
  },
  facts(s, t) {
    heading(s, t);
    s.items.forEach(([big, small], i) => {
      const a = life(t, s.start + 0.8 + i * 1.6, s.end);
      const y = 430 + i * 150;
      ctx.save(); ctx.globalAlpha = a; ctx.fillStyle = GOLD; ctx.fillRect(PANEL_X, y - 40, 4, 96); ctx.restore();
      text(big, PANEL_X + 36, y, { size: 52, weight: 600, color: CREAM, alpha: a });
      text(small, PANEL_X + 36, y + 50, { size: 32, color: MIST, alpha: a });
    });
  },
  chapter(s, t) {
    const a = life(t, s.start + 0.2, s.end);
    text(s.title, PANEL_X, 470, { size: 104, font: "Cormorant Garamond", weight: 500, color: GOLD_LIGHT, alpha: a, glow: 18 });
    const steps = ["Как устроен робот", "Игра «Папа-робот»", "Загадки про космос", "Запуск ракеты", "Зарядка и «Замри»", "Выбор лица и вопросы"];
    steps.forEach((name, i) => {
      const k = life(t, s.start + 0.6 + i * 0.35, s.end);
      text(`${i + 1}`, PANEL_X + 8, 590 + i * 52, { size: 30, weight: 600, color: GOLD, alpha: k });
      text(name, PANEL_X + 56, 590 + i * 52, { size: 32, color: MIST, alpha: k });
    });
  },
  pictures(s, t) {
    heading(s, t, s.step);
    const n = s.pictures.length;
    const r = n === 1 ? 210 : 140;
    const gap = n === 1 ? 0 : 290;
    const x0 = n === 1 ? 1380 : PANEL_X + 140;
    const span = Math.max(1, s.lines[0].duration);
    s.pictures.forEach(([name, cap], i) => {
      // картинки появляются по ходу реплики — когда Спутник о них говорит
      const at = s.lines[0].t + (span * i) / n - 0.3;
      const a = life(t, at, s.end);
      const pop = 0.85 + 0.15 * easeOut(seg(t, at, at + 0.6));
      picture(name, x0 + i * gap, 540, r, a, pop);
      text(cap, x0 + i * gap, 540 + r + 46, { size: 36, font: "Cormorant Garamond", weight: 500, align: "center", color: CREAM, alpha: a });
    });
  },
  launch(s, t) {
    heading(s, t, s.step);
    const l = s.lines[0];
    const a = life(t, s.start + 0.2, s.end);
    // крик нарастает к середине реплики, к концу ракета улетает
    const shout = l.t + l.duration * 0.45;
    const level = easeOut(seg(t, shout - 0.6, shout + 1.4)) * (0.85 + 0.15 * Math.sin(t * 9));
    const fly = easeInOut(seg(t, l.t + l.duration + 0.2, l.t + l.duration + 2.4));
    const x = 1260, base = 800;
    // шкала громкости
    ctx.save();
    ctx.globalAlpha = a;
    roundRect(1780, 380, 30, 440, 15); ctx.fillStyle = "rgba(143,154,187,0.18)"; ctx.fill();
    ctx.lineWidth = 2; ctx.strokeStyle = "rgba(201,151,59,0.5)"; ctx.stroke();
    const fillH = 440 * Math.max(level, fly);
    const g = ctx.createLinearGradient(0, 820, 0, 380);
    g.addColorStop(0, "#5DB7FF"); g.addColorStop(0.6, "#FFD45C"); g.addColorStop(1, "#FF6B3D");
    roundRect(1783, 820 - fillH + 3, 24, Math.max(0, fillH - 6), 12); ctx.fillStyle = g; ctx.fill();
    ctx.restore();
    // ракета: рисунок наклонён на 35°, ставим вертикально
    ctx.save();
    ctx.globalAlpha = a;
    const y = base - 230 * level - 1400 * fly;
    const shake = level > 0.3 && fly === 0 ? Math.sin(t * 60) * 3 * level : 0;
    ctx.translate(x + shake, y - 130);
    ctx.rotate((-35 * Math.PI) / 180);
    ctx.drawImage(img["ракета"], -140, -140, 280, 280);
    ctx.restore();
    text("Поехали!", 1560, 520, { size: 76, weight: 600, align: "center", color: "#FFB13B", glow: 30,
      alpha: life(t, shout - 0.3, l.t + l.duration + 1.0, 0.3, 0.5) * a });
  },
  freeze(s, t) {
    heading(s, t, s.step);
    const a = life(t, s.start + 0.6, s.end);
    const phase = Math.floor((t - s.start) / 2.4) % 2; // «Танцуем!» и «Замри!» по очереди
    const p = ((t - s.start) % 2.4) / 2.4;
    if (phase === 0) {
      ctx.save();
      ctx.translate(1380, 560);
      ctx.rotate(Math.sin(t * 6.5) * 0.06);
      ctx.translate(-1380, -560);
      text("Танцуем!", 1380, 560, { size: 120, weight: 600, align: "center", color: "#FFD45C", glow: 30, alpha: a * life(p, 0, 1, 0.1, 0.1) });
      ctx.restore();
    } else {
      text("Замри!", 1380, 560, { size: 130, weight: 600, align: "center", color: ICE, glow: 40, spacing: 6, alpha: a * life(p, 0, 1, 0.05, 0.1) });
    }
    text("зарядка «Спутник говорит» · «Замри» под музыку", 1380, 720, { size: 32, align: "center", color: MIST, alpha: a });
  },
  skins(s, t) {
    heading(s, t, s.step);
    const names = ["sputnik", "classic", "mask", "orb"];
    const cur = Math.floor(Math.max(0, t - s.start - 1) / 1.2) % 4;
    names.forEach((n, i) => {
      const a = life(t, s.start + 0.6 + i * 0.25, s.end);
      const x = PANEL_X + i * 205, y = 420, w = 180;
      const on = i === cur;
      ctx.save();
      ctx.globalAlpha = a;
      ctx.translate(x + w / 2, y + w / 2);
      const sc = on ? 1.08 : 1;
      ctx.scale(sc, sc);
      roundRect(-w / 2, -w / 2, w, w, 22);
      ctx.fillStyle = "rgba(12, 20, 40, 0.85)"; ctx.fill();
      ctx.lineWidth = on ? 3 : 1.5; ctx.strokeStyle = on ? GOLD_LIGHT : "rgba(143,154,187,0.3)"; ctx.stroke();
      ctx.drawImage(img[`skin:${n}`], -w / 2 + 8, -w / 2 + 8, w - 16, w - 16);
      ctx.fillStyle = GOLD_LIGHT;
      ctx.beginPath(); ctx.arc(-w / 2 + 6, -w / 2 + 6, 22, 0, Math.PI * 2); ctx.fill();
      ctx.restore();
      text(`${i + 1}`, x + 6, y + 6, { size: 26, weight: 600, align: "center", color: "#1A1305", alpha: a });
    });
    text("и вопросы Спутнику — он ответит коротко и по-доброму", PANEL_X, 720, { size: 32, color: MIST, alpha: life(t, s.start + 1.5, s.end) });
  },
  list(s, t) {
    heading(s, t);
    const n = s.items.length;
    const ls = s.lines;
    s.items.forEach((item, i) => {
      // пункт появляется вместе со своей репликой; если реплик меньше — равномерно по ним
      const at = ls.length === n ? ls[i].t - 0.2
        : ls[0].t + ((ls[ls.length - 1].t + ls[ls.length - 1].duration - ls[0].t) * i) / n;
      const a = life(t, at, s.end, 0.5);
      const rows = wrap(item, 38, "Manrope", 400, 760);
      const y = 400 + i * 120;
      ctx.save(); ctx.globalAlpha = a; ctx.fillStyle = GOLD;
      ctx.beginPath(); ctx.arc(PANEL_X + 10, y, 8, 0, Math.PI * 2); ctx.fill(); ctx.restore();
      rows.forEach((r, j) => text(r, PANEL_X + 40, y + j * 48, { size: 38, color: j ? MIST : CREAM, alpha: a }));
    });
  },
  outro(s, t) {
    const a = life(t, s.start + 0.4, tl.duration - 0.3, 1.0, 1.2);
    text("До встречи на уроке!", W / 2, 760, { size: 110, font: "Cormorant Garamond", weight: 500, align: "center", color: GOLD_LIGHT, glow: 24, alpha: a });
    text("Папины уроки · Космос и как устроен робот", W / 2, 855, { size: 36, align: "center", color: MIST, alpha: life(t, s.start + 1.2, tl.duration - 0.3, 1.0, 1.2) });
  },
};

// --- камера и лицо по сценам ---

function sceneAt(t) {
  return tl.scenes.findLast((s) => t >= s.start) || tl.scenes[0];
}

// облик в кадре: в заставке и прощании — крупно по центру, в остальных сценах — слева, справа — картинки
function faceTarget(s) {
  return s.kind === "title" || s.kind === "outro" ? { x: 0, y: -10, z: 1.75 } : { x: -15, y: -1, z: 1.45 };
}

const EMOTION = { title: "радость", idea: "радость", launch: "удивление", freeze: "радость", skins: "радость", outro: "радость",
  list: "нейтрально", facts: "нейтрально", chapter: "нейтрально", pictures: "нейтрально" };

function updateFace(t, dt) {
  const s = sceneAt(t);
  const speaking = tl.scenes.some((x) => x.lines.some((l) => t >= l.t && t < l.t + l.duration));
  face.setState(t < 1.2 ? "loading" : speaking ? "speaking" : "dialog");
  if (s !== face.__scene) {
    face.__scene = s;
    face.setEmotion(EMOTION[s.kind] || "нейтрально", (s.end - s.start) + 1);
  }
  // «глаза улыбаются или удивляются» — лицо показывает это прямо на словах
  const show = s.lines.find((l) => l.id === "who2" && t >= l.t && t < l.t + l.duration);
  if (show) {
    const name = ["радость", "удивление", "радость", "ирония"][Math.floor((t - show.t) / 1.3) % 4];
    if (face.emotion !== name) face.setEmotion(name, 1.5);
  }
  const target = faceTarget(s);
  const k = 1 - Math.exp(-2.2 * dt); // плавно, без рывков между сценами
  face.cam = face.cam || { ...target };
  face.cam.x += (target.x - face.cam.x) * k;
  face.cam.y += (target.y - face.cam.y) * k;
  face.cam.z += (target.z - face.cam.z) * k;
  face.offsetX = face.cam.x;
}

function render() {
  const dt = 1 / tl.fps;
  const t = frameNo * dt;
  updateFace(t, dt);
  face.frame(dt);
  ctx.globalAlpha = 1;
  ctx.drawImage(face.renderer.domElement, 0, 0, W, H);
  const s = sceneAt(t);
  SCENES[s.kind]?.(s, t);
  kicker(t);
  captions(t);
  // начало из темноты, конец в темноту
  const fade = Math.max(1 - seg(t, 0, 1.0), easeInOut(seg(t, tl.duration - 1.6, tl.duration)));
  if (fade > 0) { ctx.fillStyle = `rgba(0,0,0,${fade})`; ctx.fillRect(0, 0, W, H); }
  frameNo += 1;
  return t;
}

window.promo = {
  async start(timeline, voiceLines) {
    tl = timeline;
    lines = voiceLines;
    await loadFonts();
    await loadArt();
    const canvas = document.createElement("canvas");
    canvas.style.cssText = "position:absolute;left:0;top:0;width:96px;height:54px;visibility:hidden";
    document.body.append(canvas);
    face = new SputnikFace(canvas, null, { manual: true, width: W, height: H });
    face.assembleAt = (t) => easeOut(seg(t, 0.4, 2.6));
    face.sky.shown = 0;
    face.onBeforeRender = () => {
      face.camera.position.z = 62 * face.cam.z;
      face.camera.position.y = face.cam.y;
    };
    for (const s of tl.scenes) for (const l of s.lines) {
      const v = lines[l.id];
      face.speak(v.frames, v.fps, l.t * 1000);
    }
    frameNo = 0;
    return Math.round(tl.duration * tl.fps);
  },
  frame(quality = 0.92) {
    render();
    return out.toDataURL("image/jpeg", quality);
  },
  skip(n) { for (let i = 0; i < n; i++) render(); return frameNo; },
};
