// Рекламный ролик Спутника: настоящие облики из окна + титры, покадрово (1080×1920, 30 кадров/с).
// Кадры забирает promo/render.py: promo.start(timeline, lines), затем promo.frame() → JPEG (data URL).
// Все четыре облика (спутник, маска, золотая сетка, планета) живут одновременно и двигаются синхронно; в кадр
// идёт активный — так смена облика в сцене «Четыре облика» происходит без рывка.
import { Face } from "../face.js";
import { OrbFace } from "../orb.js";
import { SputnikFace } from "../sputnik.js";

const W = 1080, H = 1920;
const GOLD = "#C9973B", GOLD_LIGHT = "#E9C27A", CREAM = "#F3E3C3", MIST = "#C6CDE0";
const BLUE_LIGHT = "#8fd3ff", BLUE = "#3d8bff";
const SKIN_NAMES = { sputnik: "СПУТНИК", classic: "ЗОЛОТАЯ СЕТКА", orb: "ПЛАНЕТА", mask: "СИНЯЯ МАСКА" };

const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const seg = (t, a, b) => clamp((t - a) / (b - a)); // 0…1 на отрезке [a, b]
const easeOut = (x) => 1 - Math.pow(1 - x, 3);
const easeInOut = (x) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
const easeBack = (x) => 1 + 2.4 * Math.pow(x - 1, 3) + 1.4 * Math.pow(x - 1, 2);
// появление в [a, a+inT], исчезновение в [b-outT, b]
const life = (t, a, b, inT = 0.25, outT = 0.25) => Math.min(easeOut(seg(t, a, a + inT)), 1 - easeOut(seg(t, b - outT, b)));

const out = document.getElementById("out");
const ctx = out.getContext("2d");
let faces = {}, tl, S, lines, frameNo = 0;

async function loadFonts() {
  const list = [
    ["Manrope", "../fonts/manrope-cyrillic-400-normal.woff2", "400"],
    ["Manrope", "../fonts/manrope-cyrillic-600-normal.woff2", "600"],
    ["Manrope", "../fonts/manrope-latin-600-normal.woff2", "600"],
    ["Cormorant Garamond", "../fonts/cormorant-garamond-cyrillic-500-normal.woff2", "500"],
    ["Cormorant Garamond", "../fonts/cormorant-garamond-latin-500-normal.woff2", "500"],
  ];
  for (const [family, url, weight] of list) document.fonts.add(await new FontFace(family, `url(${url})`, { weight }).load());
}

// --- какой облик в кадре и каким цветом акценты ---

function skinAt(t) {
  let skin = tl.skin_main;
  for (const [name, at] of tl.skin_show) if (t >= at && t < S.privacy) skin = name;
  return skin;
}

// предыдущий облик и доля перехода (0…1) в первые 0,18 с после смены
function transitionAt(t) {
  const shows = tl.skin_show;
  for (let i = 0; i < shows.length; i++) {
    const [name, at] = shows[i];
    if (t >= at && t < at + 0.18) return { from: i ? shows[i - 1][0] : tl.skin_main, k: seg(t, at, at + 0.18), to: name };
  }
  return null;
}

const accentOf = (skin) => (skin === "mask" ? BLUE_LIGHT : GOLD_LIGHT);
const deepOf = (skin) => (skin === "mask" ? BLUE : GOLD);

// --- рисование ---

function text(str, x, y, { size = 60, font = "Manrope", weight = 600, color = "#fff", align = "center", spacing = 0, alpha = 1, glow = 0, scale = 1 } = {}) {
  if (alpha <= 0.001) return;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.translate(x, y);
  ctx.scale(scale, scale);
  ctx.font = `${weight} ${size}px "${font}"`;
  ctx.letterSpacing = `${spacing}px`;
  ctx.textAlign = align;
  ctx.textBaseline = "middle";
  if (glow) { ctx.shadowColor = color; ctx.shadowBlur = glow; }
  ctx.fillStyle = color;
  ctx.fillText(str, 0, 0);
  ctx.restore();
}

function roundRect(x, y, w, h, r) { ctx.beginPath(); ctx.roundRect(x, y, w, h, r); }

function wrap(str, maxWidth, font) {
  ctx.font = font;
  ctx.letterSpacing = "0px";
  const words = str.split(" "), rows = [];
  let row = "";
  for (const w of words) {
    const test = row ? row + " " + w : w;
    if (ctx.measureText(test).width > maxWidth && row) { rows.push(row); row = w; } else row = test;
  }
  if (row) rows.push(row);
  return rows;
}

// подогнать надпись по ширине кадра
function fitScale(str, size, font, weight, spacing, maxW = 960) {
  ctx.save();
  ctx.font = `${weight} ${size}px "${font}"`;
  ctx.letterSpacing = `${spacing}px`;
  const k = Math.min(1, maxW / ctx.measureText(str).width);
  ctx.restore();
  return k;
}

// Карточка интерфейса: плашка, подпись и текст; въезжает снизу с пружинкой.
function card(t, a, b, { label, body, big, kind = "panel", y = 1330, accent }) {
  const k = life(t, a, b, 0.35, 0.3);
  if (k <= 0) return;
  const rise = (1 - easeBack(seg(t, a, a + 0.45))) * 90;
  const w = 860, x = (W - w) / 2;
  const rows = wrap(body, w - 120, '500 44px "Manrope"');
  const h = 70 + (label ? 56 : 0) + (big ? 120 : 0) + rows.length * 60 + 40;
  ctx.save();
  ctx.globalAlpha = k;
  ctx.translate(0, y + rise);
  if (kind === "user") {
    roundRect(x + 80, 0, w - 80, h - 20, [44, 44, 12, 44]);
    ctx.fillStyle = CREAM; ctx.fill();
    rows.forEach((r, i) => text(r, x + 140, 70 + i * 60, { size: 44, weight: 600, color: "#5A3D0A", align: "left" }));
  } else {
    roundRect(x, 0, w, h, 36);
    ctx.fillStyle = "rgba(8, 18, 44, 0.88)"; ctx.fill();
    ctx.lineWidth = 3; ctx.strokeStyle = accent; ctx.globalAlpha = k * 0.8; ctx.stroke(); ctx.globalAlpha = k;
    let yy = 66;
    if (label) { text(label, x + 60, yy, { size: 30, weight: 600, color: accent, align: "left", spacing: 8 }); yy += 62; }
    if (big) { text(big, x + 56, yy + 44, { size: 110, weight: 600, color: CREAM, align: "left" }); yy += 130; }
    rows.forEach((r, i) => text(r, x + 60, yy + i * 60, { size: 44, weight: 600, color: "#E6E9F2", align: "left" }));
  }
  ctx.restore();
}

// Большое слово по центру: влетает с увеличением и свечением.
function bigWord(t, a, b, word, { y = 1190, size = 150, color = GOLD_LIGHT } = {}) {
  const k = life(t, a, b, 0.18, 0.2);
  if (k <= 0) return;
  const s = 1.35 - 0.35 * easeOut(seg(t, a, a + 0.35));
  text(word, W / 2, y, { size, font: "Cormorant Garamond", weight: 500, color, spacing: 18, alpha: k, glow: 40, scale: s });
}

// Субтитры по словам: сказанное — цветом облика, остальное — бледным; слова делят длительность по буквам.
function caption(t, start, line, { y = 1560, color = GOLD_LIGHT } = {}) {
  const dur = line.duration;
  const k = life(t, start - 0.1, start + dur + 0.6, 0.15, 0.3);
  if (k <= 0) return;
  const phrase = line.text.replace(/ — /g, " — "); // «Я — Спутник» не разрываем
  const words = phrase.split(" ");
  const total = words.reduce((n, w) => n + w.length, 0);
  const font = '600 62px "Manrope"';
  const rows = wrap(phrase, 920, font);
  let idx = 0, acc = 0;
  const bounds = words.map((w) => { const s = acc / total; acc += w.length; return s; });
  rows.forEach((row, r) => {
    ctx.font = font;
    ctx.letterSpacing = "0px";
    let x = W / 2 - ctx.measureText(row).width / 2;
    for (const w of row.split(" ")) {
      const on = (t - start) / dur >= bounds[idx++];
      ctx.font = font;
      ctx.letterSpacing = "0px";
      const ww = ctx.measureText(w + " ").width;
      text(w, x, y + r * 80, { size: 62, weight: 600, color: on ? color : "rgba(230,233,242,0.55)", align: "left", alpha: k, glow: on ? 18 : 0 });
      x += ww;
    }
  });
}

function vignette(strength) {
  const g = ctx.createRadialGradient(W / 2, H * 0.42, H * 0.18, W / 2, H * 0.5, H * 0.75);
  g.addColorStop(0, "rgba(5,8,15,0)");
  g.addColorStop(1, `rgba(5,8,15,${strength})`);
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, W, H);
}

function flash(t, at, power = 0.4, color = "243, 227, 195") {
  const k = 1 - seg(t, at, at + 0.22);
  if (t < at || k <= 0) return;
  ctx.fillStyle = `rgba(${color}, ${power * k * k})`;
  ctx.fillRect(0, 0, W, H);
}

// --- сцены ---

function cameraAt(t) {
  // [z, y]: дальше/ближе и смещение (голова выше — под титры остаётся место)
  let z = 96, y = -6;
  if (t < S.verse) { z = 140 - 44 * easeOut(seg(t, 0, S.verse)); y = -4 - 2 * seg(t, 0, S.verse); }
  else if (t < S.skills) { z = 96 - 6 * seg(t, S.verse, S.skills); }
  else if (t < S.emotions) { z = 108; y = -12; }
  else if (t < S.skins) { z = 70; y = -5; }
  else if (t < S.privacy) { z = 100; y = -9; }
  else if (t < S.finale) { z = 112 + 8 * seg(t, S.privacy, S.finale); y = -10; }
  else if (t < S.end) { z = 88; y = -6; }
  else { z = 88 + 40 * easeInOut(seg(t, S.end, S.end + 2)); y = -6 - 16 * easeInOut(seg(t, S.end, S.end + 2)); }
  // толчок на сильные доли после «дропа»; в эмоциях и обликах — на каждую долю
  const beat = 60 / tl.bpm;
  if (t >= S.verse && t < S.end) {
    const fast = t >= S.emotions && t < S.privacy;
    const every = fast ? beat : beat * 2;
    const p = ((t - S.verse) % every) / every;
    z *= 1 - 0.035 * Math.pow(1 - p, 4);
  }
  return [z, y];
}

function scene(t, face) {
  if (t < 1.6) face.setState("loading");
  else if (t < S.verse) face.setState("dialog");
  else if (t < S.end) face.setState("speaking");
  else face.setState("muted");
  const inEmo = t >= S.emotions && t < S.skins;
  face.emotionRate = inEmo ? 40 : 6;
  face.emotionScale = inEmo ? 1.5 : 1.1;
  if (inEmo) {
    const i = Math.floor((t - S.emotions) / (60 / tl.bpm));
    const name = tl.emotions[Math.min(i, tl.emotions.length - 1)];
    if (face.emotion !== name || face.emotionUntil < face.t) face.setEmotion(name, 0.6);
  } else if (Math.abs(t - S.skins) < 0.02) face.setEmotion("радость", 3.5);
  else if (Math.abs(t - S.privacy) < 0.02) face.setEmotion("нейтрально", 1);
  else if (Math.abs(t - S.finale) < 0.02) face.setEmotion("радость", 4);
  else if (Math.abs(t - (S.verse + 0.2)) < 0.02) face.setEmotion("радость", 3);
}

function overlay(t, skin) {
  const beat = 60 / tl.bpm;
  const accent = accentOf(skin);
  vignette(0.55);

  // вступление: название собирается из разреженных букв
  if (t >= 2.4 && t < S.verse + 1) {
    const k = life(t, 2.4, S.verse + 1, 0.6, 0.6);
    const spacing = 44 - 24 * easeOut(seg(t, 2.4, S.verse));
    text("СПУТНИК", W / 2, 1520, { size: 120, font: "Cormorant Garamond", weight: 500, color: accent, spacing, alpha: k, glow: 30 });
    text("ГОЛОСОВОЙ АССИСТЕНТ", W / 2, 1625, { size: 30, weight: 600, color: MIST, spacing: 12, alpha: k * seg(t, 3.0, 3.6) });
  }

  // реплики с субтитрами
  const at = Object.fromEntries(tl.voice.map((v) => [v.id, v.t]));
  for (const id of ["hello", "home", "yours", "bye"]) caption(t, at[id], lines[id], { y: id === "yours" ? 1600 : 1560, color: accent });

  // умения: слово и карточка интерфейса
  const beats = [
    [S.skills, "СЛЫШУ", { kind: "user", body: "Спутник, напомни в семь позвонить маме" }],
    [S.skills + 2, "ДЕЛАЮ", { label: "НАПОМИНАНИЕ · 19:00", body: "Позвонить маме" }],
    [S.skills + 4, "ПОМНЮ", { label: "ЗАПОМНИЛ", body: "День рождения — пятнадцатого марта" }],
    [S.skills + 6, "ИЩУ", { label: "ПОГОДА НА ЗАВТРА", big: "+14°", body: "Пасмурно, без осадков" }],
  ];
  for (const [a, word, c] of beats) {
    bigWord(t, a, a + 2, word, { color: accent });
    card(t, a + 0.15, a + 2, { ...c, y: 1330, accent });
  }

  // управление компьютером: на каждые две доли — умение и пример просьбы
  if (t >= S.pc && t < S.emotions) {
    const k = life(t, S.pc, S.emotions, 0.2, 0.25);
    text("УПРАВЛЯЕТ КОМПЬЮТЕРОМ", W / 2, 230, { size: 34, weight: 600, color: MIST, spacing: 14, alpha: k });
    const step = 2 * beat;
    const i = Math.min(Math.floor((t - S.pc) / step), tl.pc.length - 1);
    const [label, example] = tl.pc[i];
    const a = S.pc + i * step;
    const kk = k * life(t, a, a + step, 0.12, 0.12);
    const pop = 1.25 - 0.25 * easeOut(seg(t, a, a + 0.25));
    const fit = fitScale(label, 130, "Cormorant Garamond", 500, 14, 960);
    text(label, W / 2, 1240, { size: 130, font: "Cormorant Garamond", weight: 500, color: accent, spacing: 14, alpha: kk, glow: 36, scale: pop * fit });
    text(example, W / 2, 1400, { size: 46, weight: 600, color: CREAM, alpha: kk * seg(t, a + 0.08, a + 0.25) });
  }

  // эмоции: подпись меняется на каждую долю
  if (t >= S.emotions && t < S.skins) {
    const i = Math.floor((t - S.emotions) / beat);
    const name = tl.emotions[Math.min(i, tl.emotions.length - 1)].toUpperCase();
    const pop = 1.25 - 0.25 * easeOut(clamp(((t - S.emotions) % beat) / 0.15));
    const fit = fitScale(name, 92, "Cormorant Garamond", 500, 10, 940);
    text(name, W / 2, 1560, { size: 92, font: "Cormorant Garamond", weight: 500, color: accent, spacing: 10, alpha: life(t, S.emotions, S.skins, 0.1, 0.2), glow: 30, scale: pop * fit });
    text("ВОСЕМЬ ВЫРАЖЕНИЙ ЛИЦА", W / 2, 1660, { size: 30, weight: 600, color: MIST, spacing: 10, alpha: life(t, S.emotions, S.skins, 0.3, 0.3) });
  }

  // облики: название текущего, подпись «меняются в настройках», точки-индикаторы
  if (t >= S.skins && t < S.privacy) {
    const k = life(t, S.skins, S.privacy, 0.2, 0.3);
    text("ЧЕТЫРЕ ОБЛИКА", W / 2, 230, { size: 34, weight: 600, color: MIST, spacing: 14, alpha: k });
    const shows = tl.skin_show;
    const cur = shows.findLastIndex(([, a]) => t >= a);
    const [name, a0] = shows[cur];
    const pop = 1.2 - 0.2 * easeOut(seg(t, a0, a0 + 0.25));
    const label = SKIN_NAMES[name];
    const fit = fitScale(label, 96, "Cormorant Garamond", 500, 12, 960);
    text(label, W / 2, 1520, { size: 96, font: "Cormorant Garamond", weight: 500, color: accentOf(name), spacing: 12, alpha: k * easeOut(seg(t, a0, a0 + 0.2)), glow: 34, scale: pop * fit });
    shows.forEach(([n], i) => {
      ctx.save();
      ctx.globalAlpha = k * (i === cur ? 1 : 0.35);
      ctx.fillStyle = i === cur ? accentOf(n) : MIST;
      ctx.beginPath(); ctx.arc(W / 2 + (i - (shows.length - 1) / 2) * 46, 1625, i === cur ? 10 : 7, 0, Math.PI * 2); ctx.fill();
      ctx.restore();
    });
    text("меняются в настройках — сразу", W / 2, 1700, { size: 38, weight: 400, color: MIST, alpha: k * seg(t, S.skins + 0.4, S.skins + 0.9) });
  }

  // приватность и узнавание голоса
  const P = S.privacy;
  text("БЕЗ ОБЛАКА", W / 2, 1230, { size: 110, font: "Cormorant Garamond", weight: 500, color: CREAM, spacing: 14, alpha: life(t, P, P + 4, 0.3, 0.3), glow: 20, scale: 1.1 - 0.1 * easeOut(seg(t, P, P + 0.5)) });
  text("БЕЗ ЧУЖИХ СЕРВЕРОВ", W / 2, 1345, { size: 56, weight: 600, color: accent, spacing: 8, alpha: life(t, P + 1, P + 4, 0.3, 0.3) });
  if (t >= P + 4 && t < S.finale + 0.2) {
    const k = life(t, P + 4, S.finale + 0.2, 0.25, 0.25);
    text("УЗНАЁТ ВАШ ГОЛОС", W / 2, 1250, { size: 64, weight: 600, color: CREAM, spacing: 8, alpha: k });
    const bk = life(t, P + 4.5, S.finale + 0.2, 0.2, 0.25) * (1.2 - 0.2 * easeOut(seg(t, P + 4.5, P + 4.8)));
    if (bk > 0) {
      ctx.save();
      ctx.globalAlpha = Math.min(1, bk);
      ctx.translate(W / 2, 1385);
      ctx.scale(bk, bk);
      roundRect(-170, -42, 340, 84, 42);
      ctx.fillStyle = "rgba(61,139,255,0.16)"; ctx.fill();
      ctx.lineWidth = 3; ctx.strokeStyle = accent; ctx.stroke();
      text("ГОСТЬ", 0, 2, { size: 38, weight: 600, color: CREAM, spacing: 10 });
      ctx.restore();
      text("чужому — ни слова о вас", W / 2, 1490, { size: 40, weight: 400, color: MIST, alpha: life(t, P + 4.8, S.finale + 0.2, 0.25, 0.25) });
    }
  }

  // финальная заставка
  const E = S.end;
  if (t >= E) {
    const k = easeOut(seg(t, E + 0.3, E + 1.3));
    const spacing = 40 - 20 * easeOut(seg(t, E + 0.3, E + 2));
    const fit = fitScale("СПУТНИК", 170, "Cormorant Garamond", 500, spacing, 980);
    text("СПУТНИК", W / 2, 1300, { size: 170, font: "Cormorant Garamond", weight: 500, color: accent, spacing, alpha: k, glow: 50, scale: fit });
    const k2 = easeOut(seg(t, E + 1.1, E + 1.9));
    text("Голосовой ассистент,", W / 2, 1450, { size: 52, weight: 400, color: CREAM, alpha: k2 });
    text("который работает только у вас", W / 2, 1520, { size: 52, weight: 400, color: CREAM, alpha: k2 });
    const k3 = easeOut(seg(t, E + 1.8, E + 2.5));
    ctx.save(); ctx.globalAlpha = k3; ctx.fillStyle = deepOf(skin); ctx.fillRect(W / 2 - 60, 1600, 120, 3); ctx.restore();
    text("БЕЗ ОБЛАЧНЫХ ИИ · НА ВАШЕМ КОМПЬЮТЕРЕ", W / 2, 1660, { size: 28, weight: 600, color: MIST, spacing: 8, alpha: k3 });
  }

  // вспышки и затемнение
  const flashColor = skin === "mask" ? "190, 225, 255" : "243, 227, 195";
  for (const a of tl.impacts) flash(t, a, a === S.verse ? 0.45 : 0.3, flashColor);
  for (const a of tl.whooshes) flash(t, a, 0.08, flashColor);
  for (const [, a] of tl.skin_show) flash(t, a, 0.35, flashColor);
  const [f0, f1] = tl.fade_out;
  const fade = Math.max(1 - seg(t, 0, 0.3), easeInOut(seg(t, f0, f1)));
  if (fade > 0) { ctx.fillStyle = `rgba(0,0,0,${fade})`; ctx.fillRect(0, 0, W, H); }
}

// --- кадры ---

function render() {
  const t = frameNo / tl.fps;
  const skin = skinAt(t);
  for (const face of Object.values(faces)) {
    scene(t, face);
    face.frame(1 / tl.fps); // все облики живут синхронно, рисуется каждый в свой холст
  }
  ctx.globalAlpha = 1;
  const tr = transitionAt(t);
  if (tr) {
    ctx.drawImage(faces[tr.from].renderer.domElement, 0, 0, W, H);
    ctx.globalAlpha = tr.k;
  }
  ctx.drawImage(faces[skin].renderer.domElement, 0, 0, W, H);
  ctx.globalAlpha = 1;
  overlay(t, skin);
  frameNo += 1;
  return t;
}

function makeCanvas() {
  const c = document.createElement("canvas");
  c.style.cssText = "position:absolute;left:0;top:0;width:108px;height:192px;visibility:hidden";
  document.body.append(c);
  return c;
}

window.promo = {
  async start(timeline, voiceLines) {
    tl = timeline;
    S = tl.sections;
    lines = voiceLines;
    await loadFonts();
    const head = await (await fetch("../head.json")).json();
    const opts = { manual: true, width: W, height: H };
    faces = {
      mask: new Face(makeCanvas(), head, { ...opts, look: "mask" }),
      classic: new Face(makeCanvas(), head, { ...opts, look: "classic" }),
      orb: new OrbFace(makeCanvas(), head, opts),
      sputnik: new SputnikFace(makeCanvas(), head, opts),
    };
    for (const face of Object.values(faces)) {
      face.assembleAt = (t) => easeOut(seg(t, 0.1, 2.6));
      face.sky.shown = 0;
      face.onBeforeRender = (t) => {
        const [z, y] = cameraAt(t);
        face.camera.position.z = face instanceof OrbFace ? z * 1.05 : z;
        face.camera.position.y = y;
      };
      face.sky.satDuration = 9;
      face.sky.trigger("sat", tl.satellite);
      face.sky.trigger("meteor", tl.meteor);
      for (const v of tl.voice) face.speak(lines[v.id].frames, lines[v.id].fps, v.t * 1000);
    }
    frameNo = 0;
    return Math.round(tl.duration * tl.fps);
  },
  // следующий кадр как JPEG
  frame(quality = 0.93) {
    render();
    return out.toDataURL("image/jpeg", quality);
  },
  // пропустить кадры без выдачи (для быстрых проб)
  skip(n) { for (let i = 0; i < n; i++) render(); return frameNo; },
};
