// Связь окна с Python-ядром Спутника (QWebChannel). Без Qt страница открывается в демо-режиме.
import { Face, EMOTIONS } from "./face.js";
import { OrbFace } from "./orb.js";
import { SputnikFace } from "./sputnik.js";
import { SnowGlobeFace } from "./snowglobe.js";
import { SnowmanFace } from "./snowman.js";
import { SettingsPanel } from "./settings.js";
import { LessonDesk, bindLessonKeys, stageLevel, stageView } from "./lesson.js";
import { SKIN_ART } from "./art.js";

const $ = (id) => document.getElementById(id);
const STATUS = {
  loading: "Загрузка…", idle: "Жду обращения", dialog: "Разговор", listening: "Слушаю",
  thinking: "Думаю", speaking: "Говорю", muted: "Микрофон выключен", saving: "Сохраняю память…",
};

let face, bridge = null, muted = false, state = "loading";
let sayTimers = [];
let panel, head, skin = "sputnik", applyLog = () => {};
const params = new URLSearchParams(location.search);
// ?stage — окно урока для телевизора: только лицо, картинки и выбор облика (см. lesson.js)
const STAGE = params.has("stage");
let desk = null;

// Пока идёт урок, лицо в главном окне не рисуется: оно есть на сцене, а видеокарта ноутбука одна.
const NULL_FACE = {
  setState() {}, speak() {}, stopSpeaking() {}, setEmotion() {}, dispose() {}, sky: { setLevel() {}, setTheme() {} },
  offsetX: 0, emotionScale: 1, state: "idle",
};
function pauseFace() {
  if (face === NULL_FACE) return;
  face.dispose();
  face = NULL_FACE;
}
function resumeFace() {
  if (face !== NULL_FACE) return;
  const fresh = $("face").cloneNode(false);
  $("face").replaceWith(fresh);
  face = null;
  setSkin(skin);
  face.sky.setLevel(skyLevel);
  face.sky.setTheme(skyTheme());
  applyLog();
}

function setState(name) {
  state = name;
  face.setState(muted && ["idle", "dialog", "listening"].includes(name) ? "muted" : name);
  const shown = muted && ["idle", "dialog", "listening"].includes(name) ? "muted" : name;
  $("status").dataset.state = shown;
  $("status-text").textContent = STATUS[shown] || name;
  $("stop").hidden = !["thinking", "speaking"].includes(name);
}

function interrupt() {
  if (!["thinking", "speaking"].includes(state)) return;
  if (bridge) bridge.interrupt();
  else hush();
}

function hush() {
  face.stopSpeaking();
  $("subtitle").classList.remove("show");
  for (const t of sayTimers) clearTimeout(t);
  sayTimers = [];
}

function addMessage(kind, text, guest = false) {
  const box = $("messages");
  box.querySelector(".empty")?.remove();
  const el = document.createElement("div");
  el.className = `msg ${kind}${guest ? " guest" : ""}`;
  if (kind !== "system") {
    const who = document.createElement("span");
    who.className = "who";
    who.textContent = kind === "user" ? (guest ? "Гость" : "Вы") : "Спутник";
    el.append(who);
  }
  el.append(document.createTextNode(text));
  // фразы одного ответа собираются в одно сообщение
  const last = box.lastElementChild;
  if (kind === "assistant" && last?.classList.contains("assistant") && last.dataset.open === "1") {
    last.append(document.createTextNode(" " + text));
  } else {
    if (kind === "assistant") el.dataset.open = "1";
    box.append(el);
  }
  if (kind === "user") box.querySelectorAll(".assistant[data-open='1']").forEach((m) => (m.dataset.open = "0"));
  box.scrollTop = box.scrollHeight;
}

let subtitleTimer;
function subtitle(text, who = "assistant", hold = 0) {
  const el = $("subtitle");
  el.textContent = text;
  el.classList.toggle("user", who === "user");
  el.classList.add("show");
  clearTimeout(subtitleTimer);
  subtitleTimer = setTimeout(() => el.classList.remove("show"), Math.max(hold, 2500 + text.length * 45));
}

function toast(text) {
  const el = document.createElement("div");
  el.className = "toast";
  el.innerHTML = '<svg viewBox="0 0 24 24"><path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 21h4"/></svg>';
  el.append(document.createTextNode(text));
  $("toasts").append(el);
  setTimeout(() => { el.classList.add("out"); setTimeout(() => el.remove(), 500); }, 12000);
}

function setMuted(value) {
  muted = value;
  $("mic").classList.toggle("muted", muted);
  $("mic").title = muted ? "Микрофон выключен — нажмите, чтобы включить" : "Микрофон включён — нажмите, чтобы Спутник не слушал";
  setState(state);
}

function handle(ev) {
  switch (ev.type) {
    case "state": setState(ev.state); break;
    case "user": addMessage("user", ev.text, ev.guest); if (!STAGE) subtitle(ev.text, "user"); break;
    case "guest": $("guest").hidden = !ev.on; break;
    case "enroll": enroll(ev); break;
    case "setup": setup(ev); break;
    case "say": {
      addMessage("assistant", ev.text);
      const duration = ev.frames ? (ev.frames.length / ev.fps) * 1000 : 0;
      const start = performance.now() + (ev.delay || 0) * 1000;
      if (ev.frames) face.speak(ev.frames, ev.fps, start);
      sayTimers.push(setTimeout(() => subtitle(ev.text, "assistant", duration + 1200), (ev.delay || 0) * 1000));
      break;
    }
    case "hush": hush(); break;
    case "emotion": face.setEmotion(ev.emotion); break;
    case "notice": toast(ev.text); break;
    case "muted": setMuted(ev.muted); break;
    case "log": addMessage("system", ev.text); break;
    case "history": ev.messages.forEach(([kind, text]) => addMessage(kind, text)); break;
    case "settings": applyLocal(ev.values); panel.update(ev.values, ev.options); break;
    case "lessons": desk?.onLessons(ev); break;
    case "lesson_error": desk?.onError(ev); break;
    case "lesson_level":
      if (STAGE) {
        stageLevel(ev.level);
        if (ev.blow && face.sky.winter) face.sky.winter.wind = ev.level; // «вьюга»: метель от дуновения
      } else desk?.onLevel(ev.level);
      break;
    case "lesson":
      if (STAGE) { if (ev.stage) stageUpdate(ev.stage); } else desk?.onLesson(ev);
      break;
  }
}

// запись образца голоса: фразы по одной, ядро слушает и сообщает, принята ли фраза
function enroll(ev) {
  const box = $("enroll");
  if (ev.status === "cancel") { box.hidden = true; return; }
  box.hidden = false;
  const note = $("enroll-note");
  if (ev.status === "done") {
    $("enroll-step").textContent = "Готово";
    $("enroll-hint").textContent = "";
    $("enroll-phrase").textContent = "Голос записан";
    const scores = ev.scores.map((x) => x.toFixed(2).replace(".", ",")).join(" · ");
    note.className = "enroll-note";
    note.textContent = `Похожесть ваших фраз друг на друга: ${scores}. Порог узнавания: ${ev.owner_min.toFixed(2).replace(".", ",")}.`;
    $("enroll-cancel").textContent = "Закрыть";
    $("enroll-cancel").onclick = () => { box.hidden = true; bridge?.getSettings(); };
    return;
  }
  $("enroll-step").textContent = `Фраза ${ev.step} из ${ev.total}`;
  $("enroll-hint").textContent = "Прочитайте вслух обычным голосом:";
  $("enroll-phrase").textContent = `«${ev.phrase}»`;
  note.className = ev.status === "retry" ? "enroll-note warn" : "enroll-note";
  note.textContent = ev.status === "retry"
    ? `Не расслышал целиком${ev.heard ? ` («${ev.heard}»)` : ""} — повторите, пожалуйста.`
    : "Слушаю…";
  $("enroll-cancel").textContent = "Отмена";
  $("enroll-cancel").onclick = () => { bridge?.cancelEnroll(); box.hidden = true; };
}

// Первый запуск: скачивание моделей с прогрессом; ошибка остаётся на экране с объяснением
function setup(ev) {
  const box = $("setup"), fill = $("setup-fill");
  if (ev.status === "done") { box.hidden = true; return; }
  box.hidden = false;
  if (ev.status === "error") {
    box.classList.add("error");
    $("setup-step").textContent = "Подготовка остановлена";
    $("setup-title").textContent = "Не получилось";
    fill.className = ""; fill.style.width = "0";
    $("setup-detail").textContent = ev.text;
    return;
  }
  box.classList.remove("error");
  $("setup-step").textContent = `Первый запуск · шаг ${ev.step} из ${ev.steps}`;
  $("setup-title").textContent = ev.title;
  if (ev.total) {
    fill.className = "";
    fill.style.width = `${Math.min(100, (100 * ev.done) / ev.total).toFixed(1)}%`;
  } else {
    fill.style.width = "";
    fill.className = "busy";
  }
  $("setup-detail").textContent = (ev.detail || "").replace(/(\d)\.(\d)/g, "$1,$2");
}

// Сцена урока: облик, картинка (лицо отодвигается влево) и карточки выбора облика
function stageUpdate(st) {
  setSkin(st.skin);
  // фон урока: «фон: зима» в сценарии; на «вьюге» — всегда зима (ветер есть только у неё)
  face.sky.setTheme(st.theme || (st.blizzard ? "winter" : skyTheme()));
  if (face.sky.winter && st.blizzard?.phase !== "listen") face.sky.winter.wind = 0;
  const { side } = stageView(document, st);
  face.offsetX = side ? -15 : 0;
}

// Облики по порядку — так же их выбирают клавишами 1–6 на уроке (sputnik/lesson.py, SKIN_ORDER)
const SKINS = ["sputnik", "classic", "mask", "orb", "snowglobe", "snowman"];

// Облик лица: первый спутник, золотая сетка, синяя маска или планета. Старое лицо останавливается, холст — новый.
function setSkin(name) {
  name = SKINS.includes(name) ? name : "sputnik";
  if (face && name === skin) return;
  let canvas = $("face");
  const prev = face;
  if (prev) {
    prev.dispose();
    const fresh = canvas.cloneNode(false);
    canvas.replaceWith(fresh);
    canvas = fresh;
  }
  skin = name;
  try {
    // на сцене урока лицо мельче: рядом картинки, ракета, карта
    const opts = STAGE ? { distance: 1.3 } : {};
    const Skin = { orb: OrbFace, sputnik: SputnikFace, snowglobe: SnowGlobeFace, snowman: SnowmanFace }[name];
    face = Skin ? new Skin(canvas, head, opts) : new Face(canvas, head, { look: name, ...opts });
  } catch (e) { // нет WebGL (сломанный драйвер): окно работает и без лица
    console.log(`лицо не нарисовать: ${e.message}`);
    face = NULL_FACE;
  }
  face.sky.setTheme(skyTheme());
  if (prev) {
    face.sky.setLevel(skyLevel);
    face.emotionScale = prev.emotionScale;
    face.setState(prev.state);
    applyLog();
  }
}

let skyLevel = "normal";
// Фон: космос, зима или по сезону — зима с 15 декабря по 14 января (?theme=winter|space — для демо)
let skyThemeSetting = params.get("theme") || "season";
function skyTheme(date = new Date()) {
  if (skyThemeSetting !== "season") return skyThemeSetting === "winter" ? "winter" : "space";
  const m = date.getMonth() + 1, d = date.getDate();
  return (m === 12 && d >= 15) || (m === 1 && d <= 14) ? "winter" : "space";
}

// настройки, которые действуют в самом окне
// «По сезону»: окно может быть открыто неделями — раз в час проверяем, не наступила ли зима
setInterval(() => face?.sky.setTheme(skyTheme()), 3600 * 1000);

function applyLocal(v) {
  if ("skin" in v) setSkin(v.skin);
  if ("sky" in v) skyLevel = v.sky;
  if ("sky" in v) face.sky.setLevel(v.sky);
  if ("sky_theme" in v) { skyThemeSetting = v.sky_theme; face.sky.setTheme(skyTheme()); }
  if ("emotion_strength" in v) face.emotionScale = { quiet: 0.6, normal: 1, bright: 1.4 }[v.emotion_strength] ?? 1;
  if ("emotions" in v && !v.emotions) face.setEmotion("нейтрально");
}

function send(text) {
  text = text.trim();
  if (!text) return;
  if (bridge) bridge.sendText(text);
  else demoAnswer(text);
}

// --- демо-режим: страница открыта без Qt (в браузере) ---

function syllables(text) {
  // грубая имитация речи: гласные раскрывают рот, о/у — округляют, и/е — растягивают
  const frames = [];
  for (const ch of text.toLowerCase()) {
    let f = [0.05, 0, 0];
    if ("аяё".includes(ch)) f = [0.85, 0, 0.1];
    else if ("оу".includes(ch)) f = [0.5, 0.9, 0];
    else if ("юы".includes(ch)) f = [0.4, 0.5, 0.2];
    else if ("иеэ".includes(ch)) f = [0.45, 0, 0.85];
    else if (" ,.".includes(ch)) f = [0, 0, 0];
    else if ("мбп".includes(ch)) f = [0, 0, 0];
    else f = [0.2, 0, 0.2];
    for (let i = 0; i < 5; i++) frames.push(f);
  }
  return frames;
}

function demoAnswer(text) {
  handle({ type: "user", text });
  setState("thinking");
  setTimeout(() => {
    const answer = "Безусловно, сэр. Это демонстрация: так я буду выглядеть, когда отвечаю.";
    handle({ type: "emotion", emotion: "радость" });
    setState("speaking");
    const frames = syllables(answer);
    handle({ type: "say", text: answer, frames, fps: 60 });
    setTimeout(() => setState("dialog"), (frames.length / 60) * 1000 + 300);
  }, 900);
}

function demoPanel() {
  const panel = $("demo");
  panel.hidden = false;
  panel.append(Object.assign(document.createElement("b"), { textContent: "Эмоция" }));
  for (const name of Object.keys(EMOTIONS)) {
    const b = Object.assign(document.createElement("button"), { textContent: name });
    b.onclick = () => face.setEmotion(name, 1e9);
    panel.append(b);
  }
  panel.append(Object.assign(document.createElement("b"), { textContent: "Состояние" }));
  for (const name of ["idle", "dialog", "listening", "thinking", "speaking"]) {
    const b = Object.assign(document.createElement("button"), { textContent: STATUS[name] });
    b.onclick = () => setState(name);
    panel.append(b);
  }
  panel.append(Object.assign(document.createElement("b"), { textContent: "Речь" }));
  const say = Object.assign(document.createElement("button"), { textContent: "Сказать фразу" });
  say.onclick = () => {
    const text = "Добрый вечер, сэр. Все системы работают нормально, погода отличная.";
    setState("speaking");
    const frames = syllables(text);
    handle({ type: "say", text, frames, fps: 60 });
    setTimeout(() => setState("dialog"), (frames.length / 60) * 1000 + 300);
  };
  panel.append(say);
}

// --- запуск ---

async function main() {
  head = await (await fetch("head.json")).json();
  setSkin(params.get("look") || "sputnik"); // ?look=sputnik|classic|mask|orb — облик при запуске
  if (STAGE) return stageMain();
  const narrow = () => window.innerWidth < 860;
  let logHidden = narrow() || params.has("nolog");
  let settingsOpen = params.has("settings");
  applyLog = () => {
    const side = settingsOpen || !logHidden;
    document.body.classList.toggle("log-hidden", logHidden);
    document.body.classList.toggle("settings-open", settingsOpen);
    document.body.classList.toggle("side", side);
    $("toggle-log").classList.toggle("on", !logHidden && !settingsOpen);
    $("toggle-settings").classList.toggle("on", settingsOpen);
    face.offsetX = side && !narrow() ? -9 : 0;
  };
  applyLog();
  window.addEventListener("resize", applyLog);
  $("toggle-log").onclick = () => {
    if (settingsOpen) { settingsOpen = false; logHidden = false; } else logHidden = !logHidden;
    applyLog();
  };
  $("toggle-settings").onclick = () => {
    settingsOpen = !settingsOpen;
    if (settingsOpen) bridge?.getSettings();
    applyLog();
  };
  panel = new SettingsPanel($("settings"), {
    save: (changes) => bridge?.saveSettings(JSON.stringify(changes)),
    onLocal: applyLocal,
  });
  panel.actions = {
    enroll: () => { bridge?.startEnroll(); enroll({ status: "listen", step: 1, total: 5, phrase: "…" }); },
    forget: () => bridge?.forgetVoice(),
    renameCommand: (oldName, newName) => bridge?.renameCommand(oldName, newName),
    deleteCommand: (name) => bridge?.deleteCommand(name),
    pickFolder: () => bridge?.pickFolder(),
    saveMailPassword: (value) => bridge?.saveMailPassword(value),
    checkMail: () => bridge?.checkMail(),
  };
  $("messages").innerHTML = '<div class="empty">Скажите «Спутник, …» или напишите внизу</div>';

  $("form").onsubmit = (e) => { e.preventDefault(); send($("input").value); $("input").value = ""; };
  $("stop").onclick = interrupt;
  $("guest").onclick = () => { bridge?.confirmOwner(); $("guest").hidden = true; };
  $("mic").onclick = () => { setMuted(!muted); bridge?.setMuted(muted); };
  desk = new LessonDesk($("lesson"), () => bridge, {
    onRunning: (on) => { if (on) pauseFace(); else resumeFace(); },
  });
  $("toggle-lesson").onclick = () => (desk.visible ? desk.hide() : desk.show());
  bindLessonKeys(window, () => bridge, () => desk.visible && desk.running);
  if (params.has("lessondemo")) lessonDemo();
  window.addEventListener("keydown", (e) => {
    if (desk.visible) { if (e.key === "Escape") desk.hide(); return; } // клавиши — пульту урока
    if (e.key === "Escape") { $("input").blur(); interrupt(); }
    // набор с клавиатуры — в строку сообщения, если пользователь не печатает в другом поле (настройки)
    else if (e.key.length === 1 && !e.ctrlKey && !e.altKey && !e.metaKey
             && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) $("input").focus();
  });

  if (window.qt?.webChannelTransport) {
    new QWebChannel(qt.webChannelTransport, (channel) => {
      bridge = channel.objects.bridge;
      bridge.event.connect((s) => handle(JSON.parse(s)));
      bridge.ready();
      bridge.getSettings();
    });
  } else {
    setTimeout(() => setState("dialog"), 1500);
    panel.update({ style: "butler", model: "sputnik-tlite", tts: "clone", always_listen: false, pause_ms: 1000,
      smart_pause: true, vad_threshold: 0.5, barge: "name", skin: "sputnik", emotions: true, emotion_strength: "normal", sky: "normal", sky_theme: params.get("theme") || "season",
      lip_delay: 0.12, system_log: true, voice_id: true, guests: "answer", dialog_s: 40,
      calendar: params.has("calendar") ? "https://calendar.google.com/calendar/ical/…/basic.ics" : "", city: "Москва" }, {
      styles: [{ id: "butler", title: "Дворецкий", about: "На «вы» и «сэр», невозмутимо, с тонкой британской иронией" },
        { id: "friend", title: "Друг", about: "На «ты», тепло и по-простому, как старый приятель" },
        { id: "business", title: "Деловой", about: "На «вы», коротко и по делу, без шуток" },
        { id: "wit", title: "Остряк", about: "На «ты», с шутками и добрыми подколками, но по делу точно" }],
      models: [{ name: "sputnik-tlite", size_gb: 5.0, note: "T-lite с исправленным шаблоном — рекомендуется" }, { name: "llama3.2", size_gb: 2.0, note: "" }],
      voices: [{ id: "clone", title: "Клон", about: "CosyVoice 3, голос из voices/jarvis.wav" }, { id: "piper", title: "Piper", about: "Быстрее и легче, голос Дмитрий" }],
      voice: { available: true, enrolled: params.has("enrolled"), date: "2026-10-10 03:40" },
      commands: params.has("commands") ? [
        { name: "доброе утро", steps: "сказать «Доброе утро.»; погода: Москва; новости; курс USD" },
        { name: "рабочий режим", steps: "открыть Телеграм; включить «lo-fi»; громкость 30 процентов" }] : [],
    });
    // ?enrolldemo=2 — карточка записи образца на этом шаге; ?scroll — раздел настроек прокручен вниз
    if (params.has("enrolldemo")) enroll({ status: params.get("enrolldemo") === "done" ? "done" : "listen", step: +params.get("enrolldemo") || 1,
      total: 5, phrase: "Съешь же ещё этих мягких французских булок да выпей чаю.", scores: [0.84, 0.79, 0.81, 0.77, 0.83], owner_min: 0.67 });
    if (params.has("scroll")) setTimeout(() => ($("settings").querySelector(".settings-body").scrollTop = 1e5), 300);
    if (params.has("guest")) $("guest").hidden = false;
    // ?setupdemo — карточка первого запуска (?setupdemo=error — с ошибкой)
    if (params.has("setupdemo")) setup(params.get("setupdemo") === "error"
      ? { status: "error", text: "Не найдена Ollama — программа, в которой работает мозг Спутника. Установите её с сайта ollama.com и запустите Спутника снова." }
      : { status: "progress", step: 2, steps: 3, title: "Голос: клон CosyVoice 3 (около 4,4 ГБ)", done: 1.9 * 2 ** 30, total: 4.4 * 2 ** 30, detail: "1.9 из 4.4 ГБ" });
    // ?demochat — пример разговора в журнале (для снимков в руководстве)
    if (params.has("demochat")) {
      $("messages").innerHTML = "";
      [["user", "Спутник, какая погода завтра?"],
       ["assistant", "Завтра от семи до четырнадцати градусов, пасмурно, без осадков, сэр."],
       ["user", "Напомни в семь вечера позвонить маме."],
       ["assistant", "Готово, сэр. Напомню сегодня в девятнадцать ноль-ноль."]].forEach(([k, t]) => addMessage(k, t));
      subtitle("Готово, сэр. Напомню сегодня в девятнадцать ноль-ноль.", "assistant", 1e9);
      face.setEmotion("радость", 1e9);
    }
    if (!params.has("clean")) demoPanel();
    if (params.has("still")) face.assemble = 1;
    // ?pose=jawOpen:1,smileL:0.5 — проверка отдельных морфов
    if (params.has("pose")) face.pose = Object.fromEntries(params.get("pose").split(",").map((p) => [p.split(":")[0], +p.split(":")[1]]));
    if (params.has("emotion")) face.setEmotion(params.get("emotion"), 1e9);
    // ?meteor=3, ?sat=1 — падающая звезда / пролёт спутника через столько секунд; ?sky=quiet|off
    if (params.has("meteor")) face.sky.trigger("meteor", +params.get("meteor"));
    if (params.has("sat")) face.sky.trigger("sat", +params.get("sat"));
    if (params.has("sky")) face.sky.setLevel(params.get("sky"));
  }
}

// Окно урока для телевизора: лицо, субтитры, картинки. Клавиши ведущего работают и здесь.
function stageMain() {
  document.body.classList.add("stage");
  $("stage-cards").innerHTML = SKINS.map((k, i) =>
    `<div class="sc-card" data-skin="${k}"><div class="sc-num">${i + 1}</div>${SKIN_ART[k]}</div>`).join("");
  bindLessonKeys(window, () => bridge, () => true);
  if (window.qt?.webChannelTransport) {
    new QWebChannel(qt.webChannelTransport, (channel) => {
      bridge = channel.objects.bridge;
      bridge.event.connect((s) => handle(JSON.parse(s)));
      bridge.lessonSync();
    });
  } else {
    // без Qt: ?stage&pic=ракета или ?stage&cards — проверка вёрстки сцены в браузере
    setState("dialog");
    const demo = { skin: params.get("look") || "orb", picture: params.get("pic") || "", caption: params.get("cap") || "",
      cards: params.has("cards") };
    if (params.has("launch")) demo.launch = { phase: params.get("launch") || "count", n: 7, attempt: 1 };
    if (params.has("freeze")) demo.freeze = { phase: params.get("freeze") || "dance", round: 2, rounds: 5 };
    if (params.has("maze")) demo.maze = { map: [[".", ".", "A", "T"], [".", "A", ".", "."], ["R", ".", ".", "."]],
      target: "луна", pos: [2, 1], dir: "right", program: ["right", "right", "right", "up", "up"], at: 0, phase: params.get("maze") || "run" };
    if (params.has("choice")) demo.choices = [{ text: "Летим на Луну!", picture: "луна" }, { text: "Летим к Сатурну!", picture: "сатурн" }];
    // новогодние игры: ?tree=listen&lit=0.4, ?call=listen&target=5, ?blizzard=listen&gone=0.4, ?word=ЧУДО&got=1100,
    // ?truth=правда, ?flake=pass, ?theme=winter
    if (params.has("tree")) demo.tree = { phase: params.get("tree") || "listen", attempt: 2, tries: 3, lit: +(params.get("lit") || 0.4) };
    if (params.has("call")) demo.call = { phase: params.get("call") || "listen", target: +(params.get("target") || 5), attempt: 1, peak: null };
    if (params.has("blizzard")) demo.blizzard = { phase: params.get("blizzard") || "listen", attempt: 1, progress: +(params.get("gone") || 0.3), picture: params.get("bpic") || "снеговик" };
    if (params.has("word")) demo.word = { word: params.get("word"), got: [...(params.get("got") || "")].map((c) => c === "1"), new: -1 };
    if (params.has("truth")) demo.truth = params.get("truth");
    if (params.has("flake")) demo.flake = { phase: params.get("flake") || "pass", round: 1, rounds: 3, task: "" };
    if (params.has("theme")) demo.theme = params.get("theme");
    if (params.has("song")) demo.song = { phase: "play", at: +(params.get("song") || 1), manual: false,
      lines: ["В лесу родилась ёлочка,", "В лесу она росла,", "Зимой и летом стройная,", "Зелёная была."] };
    if (Object.keys(demo).length > 4 || demo.picture || demo.cards) setTimeout(() => stageUpdate(demo), 300);
    if (params.has("level")) setTimeout(() => stageLevel(+params.get("level")), 400);
    if (params.has("sub")) subtitle(params.get("sub"), "assistant", 1e9);
    if (params.has("still")) face.assemble = 1;
  }
}

// ?lessondemo — пульт урока с примером (для проверки вёрстки и снимков в руководстве)
function lessonDemo() {
  const script = { name: "космос", title: "Космос и как устроен робот", skin: "orb", steps: [
    { title: "Прилёт", kind: "say", kind_ru: "реплика", say: ["Бип-бип! Здравствуйте, ребята!", "Я Спутник. Я прилетел к вам из космоса."], picture: "спутник", answer_picture: "", notes: ["Включите звук погромче."], answers: [], hints: [], correct: [], commands: [], skin: "", sound: "бип" },
    { title: "Загадка про Луну", kind: "quiz", kind_ru: "загадка", say: ["Ночью по небу гуляю, тускло землю освещаю. Кто я?"], picture: "", answer_picture: "луна", notes: [], answers: ["луна", "месяц"], hints: ["Она бывает круглой, а бывает как рогалик."], correct: ["Правильно, это Луна!"], commands: [], skin: "", sound: "" },
    { title: "Зарядка «Спутник говорит»", kind: "game", kind_ru: "зарядка", say: ["А теперь зарядка!"], picture: "", answer_picture: "", notes: [], answers: [], hints: [], correct: [], commands: ["Спутник говорит: прыгаем!", "Хлопаем!", "Спутник говорит: присели!"], skin: "", sound: "" },
  ] };
  script.steps = script.steps.map((st) => ({ count: 10, rounds: 5, maze: [], target: "луна", options: [], goto: "", ...st }));
  const running = params.get("lessondemo") === "run";
  desk.show();
  desk.onLesson({ open: true, running, rehearsal: false, script, index: running ? 1 : -1, sub: 0, answered: true,
    hint_no: 1, status: running ? "waiting" : "ready", heard: "это луна", verdict: "verno", elapsed: 452,
    prep: { done: 12, total: 30, busy: params.has("busy"), missing: 18 }, voice: true,
    stage: { skin: "orb", picture: "луна", caption: "Луна", cards: false, running } });
}

main();
