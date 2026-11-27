// Урок: пульт ведущего в главном окне (выбор урока, подготовка голоса, ход урока) и клавиши управления.
// Сцена для телевизора — то же index.html с ?stage (см. app.js), ядро урока — sputnik/lesson.py.
import { ART } from "./art.js";

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

const STATUS = {
  ready: "Готов", waiting: "Ждём ответ", listening: "Слушаю", recognizing: "Распознаю", speaking: "Говорит",
  thinking: "Думает", preparing: "Озвучиваю", finished: "Урок пройден",
};
const KIND_HELP = {
  say: "→ — следующий шаг",
  quiz: "Держите пробел, пока ребёнок отвечает. Y — засчитать, N — не то, H — подсказка",
  game: "→ — следующая команда",
  skin: "Дети выбирают облик: 1 — спутник, 2 — золото, 3 — маска, 4 — планета, 5 — снежный шар, 6 — снеговик",
  free: "Держите пробел, пока ребёнок задаёт вопрос. Спутник ответит сам",
  launch: "Спутник сам считает и слушает крик «Поехали!». R — запустить ещё раз",
  freeze: "Музыка играет и обрывается сама. Esc — остановить, → — закончить игру и дальше",
  maze: "Пробел — ребёнок говорит команды (вверх, вниз, вправо, влево). Y — пуск, N — стереть последнюю, R — всё заново",
  choice: "Дети выбирают: нажмите 1, 2 или 3 (или ребёнок скажет в микрофон)",
  truth: "Держите пробел, пока дети кричат «правда» или «небылица». Y — ответили верно, N — неверно",
  flake: "Музыка играет и обрывается сама. → — задание выполнено, следующий раунд (во время музыки — остановить сразу)",
  call: "Спутник сам просит позвать шёпотом, голосом и громко и слушает микрофон. R — заново",
  tree: "Три попытки рассмешить ёлку, гирлянда загорается от смеха. R — заново",
  blizzard: "Дети дуют в микрофон — ветер уносит тучу. Крик не считается. R — заново",
  song: "Хоровод: мелодия играет, строки на экране. Со своей музыкой → — следующая строка. R — сначала",
};
const FLAKE_RU = { pass: "передают снежинку", stop: "стоп!", task: "задание — нажмите →, когда выполнят", done: "закончили" };
const CALL_RU = { say: "Спутник объясняет", listen: "слушаю", ok: "получилось", retry: "ещё попытка", done: "Дед Мороз услышал" };
const CALL_NAME = { 1: "шёпотом", 5: "голосом", 10: "громко" };
const TREE_RU = { say: "Спутник просит", listen: "слушаю смех", glow: "гирлянда разгорается", done: "ёлка горит" };
const BLIZZARD_RU = { listen: "дуют", more: "ещё попытка", done: "туча улетела" };
const ARROW = { up: "↑", down: "↓", right: "→", left: "←" };
const ARROW_RU = { up: "вверх", down: "вниз", right: "вправо", left: "влево" };
const LAUNCH_RU = { count: "отсчёт", listen: "слушаю крик", weak: "крик слабоват — ещё попытка", fly: "взлетела!" };
const FREEZE_RU = { dance: "музыка", freeze: "замри!", done: "закончили" };
const MAZE_RU = { edit: "составляем программу", run: "летит", crash: "врезалась в астероид", edge: "вылетела за край",
  short: "программа кончилась раньше", win: "долетела!" };
// Слово-награда: собранные буквы, остальные — точки
const wordText = (w) => w?.word ? [...w.word].map((ch, i) => (w.got[i] ? ch : "·")).join(" ") : "";
const SKIN_NAMES = { sputnik: "Спутник", classic: "Золото", mask: "Маска", orb: "Планета", snowglobe: "Снежный шар", snowman: "Снеговик" };

// Клавиша → команда урока. Кликер для презентаций шлёт PageDown/PageUp — они тоже работают.
// По коду клавиши, а не по букве: работает и в русской раскладке.
export function lessonKey(e) {
  const map = {
    ArrowRight: ["next"], PageDown: ["next"], Enter: ["next"], ArrowLeft: ["back"], PageUp: ["back"],
    KeyR: ["repeat"], KeyY: ["yes"], KeyN: ["no"], KeyH: ["hint"], KeyM: ["praise"],
    Digit1: ["skin", "1"], Digit2: ["skin", "2"], Digit3: ["skin", "3"], Digit4: ["skin", "4"], Digit5: ["skin", "5"], Digit6: ["skin", "6"], Escape: ["hush"],
  };
  return map[e.code] || null;
}

// Пробел зажат — Спутник слушает (только пока держат); автоповтор клавиши не считается.
export function bindLessonKeys(target, bridgeOf, active) {
  target.addEventListener("keydown", (e) => {
    if (!active() || ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
    if (e.code === "Space") {
      e.preventDefault();
      if (!e.repeat) bridgeOf()?.lessonListen(true);
      return;
    }
    const action = lessonKey(e);
    if (!action) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    if (!e.repeat) bridgeOf()?.lessonKey(action[0], action[1] || "");
  }, true);
  target.addEventListener("keyup", (e) => {
    if (e.code === "Space" && active()) {
      e.preventDefault();
      bridgeOf()?.lessonListen(false);
    }
  }, true);
}

const fmtTime = (s) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

export class LessonDesk {
  constructor(root, bridgeOf, { onRunning } = {}) {
    this.root = root;
    this.bridgeOf = bridgeOf;
    this.onRunning = onRunning || (() => {});
    this.items = null;
    this.state = null; // последнее состояние урока из ядра
    this.error = null;
    this.visible = false;
    this.elapsedAt = 0;
    this.root.addEventListener("click", (e) => this.click(e));
    setInterval(() => this.tick(), 1000);
  }

  get bridge() { return this.bridgeOf(); }
  get running() { return !!this.state?.running; }

  show() {
    this.visible = true;
    document.body.classList.add("lesson-open");
    if (!this.state?.open) this.bridge?.lessonList();
    this.render();
  }

  hide() {
    if (this.running) return; // идёт урок — сначала «Закончить урок»
    this.visible = false;
    document.body.classList.remove("lesson-open");
  }

  onLessons(ev) { this.items = ev.items; this.folder = ev.folder; this.render(); }

  // громкость крика на запуске ракеты — без перерисовки всего пульта
  onLevel(level) {
    const el = this.root.querySelector(".ld-level i");
    if (el) el.style.width = `${(level * 100).toFixed(0)}%`;
  }

  onError(ev) { this.error = ev; this.render(); }

  onLesson(ev) {
    const wasRunning = this.running;
    this.state = ev.open ? ev : null;
    if (ev.open) this.error = null;
    this.elapsedAt = performance.now() / 1000 - (ev.elapsed || 0);
    if (wasRunning !== this.running) this.onRunning(this.running);
    if (!ev.open) this.bridge?.lessonList();
    this.render();
  }

  tick() {
    const el = this.root.querySelector(".ld-time");
    if (el && this.running) el.textContent = fmtTime(performance.now() / 1000 - this.elapsedAt);
  }

  click(e) {
    const t = e.target.closest("[data-act]");
    if (!t) return;
    const b = this.bridge;
    const act = t.dataset.act;
    t.blur(); // пробел не должен «нажимать» кнопку — он для микрофона
    if (act === "open") b?.lessonOpen(t.dataset.name);
    else if (act === "folder") b?.lessonFolder();
    else if (act === "refresh") b?.lessonList();
    else if (act === "close") b?.lessonClose();
    else if (act === "hide") this.hide();
    else if (act === "prepare") b?.lessonPrepare();
    else if (act === "start") b?.lessonStart(false);
    else if (act === "rehearse") b?.lessonStart(true);
    else if (act === "stop") b?.lessonStop();
    else if (act === "stage") b?.lessonStage();
    else if (act === "play") b?.lessonKey("play", t.dataset.text);
    else if (act === "resynth") b?.lessonKey("resynth", t.dataset.text);
    else if (act === "goto") b?.lessonKey("goto", t.dataset.i);
    else if (act === "key") b?.lessonKey(t.dataset.key, t.dataset.arg || "");
  }

  render() {
    if (!this.visible) return;
    // Пульт перерисовывается на каждое событие урока (фраза зазвучала, закончилась) — прокрутка остаётся на месте
    const view = !this.state ? "picker" : this.state.running ? "run" : "prep";
    const kept = view === this.view
      ? [".ld-scroll", ".ld-steps", ".ld-main"].map((sel) => [sel, this.root.querySelector(sel)?.scrollTop || 0]) : [];
    this.view = view;
    if (view === "picker") this.root.innerHTML = this.picker();
    else if (view === "prep") this.root.innerHTML = this.prepView();
    else this.root.innerHTML = this.runView();
    for (const [sel, top] of kept) {
      const el = this.root.querySelector(sel);
      if (el) el.scrollTop = top;
    }
    // список шагов докручивается до текущего, только когда шаг сменился
    const index = this.state?.running ? this.state.index : null;
    if (index !== this.shownIndex) {
      this.shownIndex = index;
      this.root.querySelector(".ld-steps .cur")?.scrollIntoView({ block: "nearest" });
    }
  }

  // --- выбор урока ---

  picker() {
    const items = this.items;
    const card = (it) => `
        <button class="ld-card" data-act="open" data-name="${esc(it.name)}" ${it.error ? "disabled" : ""}>
          <span class="ld-card-title">${esc(it.title)}</span>
          <span class="ld-card-sub">${it.error ? `<span class="ld-bad">Ошибка в файле: ${esc(it.error)}</span>`
            : `${it.steps} шагов · ${it.builtin ? "встроенный" : "свой"} · файл «${esc(it.name)}.txt»`}</span>
        </button>`;
    const sections = {};
    for (const it of items || []) (sections[it.section || ""] ||= []).push(it);
    const list = items == null ? '<div class="ld-empty">Загружаю список…</div>'
      : !items.length ? '<div class="ld-empty">Уроков пока нет.</div>'
      : Object.entries(sections).sort(([a], [b]) => (a ? 1 : 0) - (b ? 1 : 0) || a.localeCompare(b))
        .map(([name, list]) => `${name ? `<div class="ld-section">${esc(name)}</div>` : ""}${list.map(card).join("")}`).join("");
    const err = this.error ? `<div class="ld-bad ld-box">Урок «${esc(this.error.name)}» не открылся: ${esc(this.error.text)}</div>` : "";
    return `
      <div class="ld-top"><div class="ld-title">Урок</div><div class="spacer"></div>
        <button class="btn" data-act="refresh">Обновить</button>
        <button class="btn" data-act="folder">Папка уроков</button>
        <button class="icon" data-act="hide" title="Закрыть"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div>
      <div class="ld-scroll"><div class="ld-narrow">
        <p class="ld-lead">Спутник ведёт занятие по сценарию, а вы управляете клавишами. Лицо Спутника и картинки
          показываются в отдельном окне — его можно вывести на телевизор или проектор.</p>
        ${err}${list}
        <p class="ld-hint">Свои уроки — текстовые файлы в папке уроков${this.folder ? ` (${esc(this.folder)})` : ""}.
          Проще всего скопировать туда встроенный урок и поменять в нём текст.</p>
      </div></div>`;
  }

  // --- урок открыт: проверка фраз и подготовка голоса ---

  prepView() {
    const s = this.state, sc = s.script, p = s.prep;
    let prep;
    if (!s.voice) prep = '<span class="ld-bad">Голос выключен — Спутник будет только показывать текст</span>';
    else if (p.busy) {
      const pct = p.total ? (100 * p.done) / p.total : 0;
      prep = `<div class="ld-prep"><span>Озвучиваю фразы: ${p.done} из ${p.total}</span>
        <div class="setup-bar"><div style="width:${pct.toFixed(1)}%"></div></div></div>`;
    } else if (p.missing) prep = `<span>Не озвучено фраз: ${p.missing}</span>
        <button class="btn primary" data-act="prepare">Подготовить голос</button>`;
    else prep = '<span class="ld-ok">Все фразы озвучены</span>';
    const steps = sc.steps.map((st, i) => `
      <section class="ld-step">
        <div class="ld-step-head"><span class="ld-num">${i + 1}</span><span class="ld-kind k-${st.kind}">${esc(st.kind_ru)}</span>
          <b>${esc(st.title)}</b>${st.picture ? `<span class="ld-pic">картинка: ${esc(st.picture)}</span>` : ""}
          ${st.answer_picture ? `<span class="ld-pic">отгадка: ${esc(st.answer_picture)}</span>` : ""}</div>
        ${st.notes.map((n) => `<div class="ld-note">${esc(n)}</div>`).join("")}
        ${this.lines(st.say)}
        ${st.answers.length ? `<div class="ld-meta">Ответы: ${esc(st.answers.join(", "))}</div>` : ""}
        ${st.hints.length ? `<div class="ld-meta">Подсказки:</div>${this.lines(st.hints)}` : ""}
        ${st.correct.length ? `<div class="ld-meta">Если верно:</div>${this.lines(st.correct)}` : ""}
        ${st.commands.length ? `<div class="ld-meta">Команды:</div>${this.lines(st.commands)}` : ""}
        ${st.kind === "launch" ? `<div class="ld-meta">Отсчёт с ${st.count}, потом крик «Поехали!»</div>` : ""}
        ${st.kind === "song" ? `<div class="ld-meta">Песня (${st.music ? "своя музыка" : `мелодия «${esc(st.melody || "ёлочка")}»`}):</div><ol class="ld-cmds">${st.lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ol>` : ""}
        ${st.kind === "freeze" ? `<div class="ld-meta">Раундов: ${st.rounds}${st.poses?.length ? ` · позы: ${esc(st.poses.join(", "))}` : ""}</div>` : ""}
        ${st.kind === "flake" ? `<div class="ld-meta">Раундов: ${Math.min(st.rounds, st.commands.length)}</div>` : ""}
        ${st.kind === "truth" ? `<div class="ld-meta">Ответ: ${esc(st.answers[0])}</div>` : ""}
        ${st.snare?.length ? `<div class="ld-meta">Подвох: ${esc(st.snare.join(", "))}</div>` : ""}
        ${st.reward ? `<div class="ld-meta">Награда: буква «${esc(st.reward)}»</div>` : ""}
        ${st.kind === "maze" ? `<div class="ld-meta">Карта (цель — ${esc(st.target)}):</div>${mapText(st.maze)}` : ""}
        ${st.options.length ? `<div class="ld-meta">Варианты:</div>${this.lines(st.options.map((o) => o.text))}
          <div class="ld-meta">${st.options.map((o, i) => `${i + 1} → «${esc(o.step)}»`).join(" · ")}</div>` : ""}
        ${st.goto ? `<div class="ld-meta">Дальше → «${esc(st.goto)}»</div>` : ""}
      </section>`).join("");
    return `
      <div class="ld-top">
        <button class="btn" data-act="close">← Все уроки</button>
        <div class="ld-title">${esc(sc.title)}</div>${sc.word ? `<span class="ld-word">слово: ${esc(sc.word)}</span>` : ""}<div class="spacer"></div>${prep}
        <button class="btn" data-act="rehearse" title="Как урок, но в журнал пишется, что услышал Спутник">Репетиция</button>
        <button class="btn primary" data-act="start">Начать урок</button>
        <button class="icon" data-act="hide" title="Свернуть"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button>
      </div>
      <div class="ld-scroll"><div class="ld-narrow">
        <p class="ld-lead">Послушайте фразы до урока: ▶ — прослушать, ↻ — озвучить заново (если не понравилось
          ударение или интонация; если и так не выходит — поменяйте слова в файле урока). «Начать урок» откроет окно
          для телевизора.</p>
        ${steps}
      </div></div>`;
  }

  lines(list) {
    return list.map((t) => `
      <div class="ld-line"><button class="ld-play" data-act="play" data-text="${esc(t)}" title="Прослушать">▶</button>
        ${this.state.voice ? `<button class="ld-play" data-act="resynth" data-text="${esc(t)}" title="Озвучить заново">↻</button>` : ""}
        <span>${esc(t)}</span></div>`).join("");
  }

  // --- урок идёт ---

  runView() {
    const s = this.state, sc = s.script, n = sc.steps.length;
    const st = sc.steps[s.index];
    const nav = sc.steps.map((x, i) => `
      <button class="ld-nav${i === s.index ? " cur" : ""}${i < s.index ? " done" : ""}" data-act="goto" data-i="${i}">
        <span class="ld-num">${i + 1}</span><span>${esc(x.title)}</span><span class="ld-kind k-${x.kind}">${esc(x.kind_ru)}</span></button>`).join("");
    let main;
    if (!st) {
      main = s.index < 0
        ? `<div class="ld-big">Всё готово. Нажмите <kbd>→</kbd>, чтобы начать.</div>
           <div class="ld-meta">Первый шаг: «${esc(sc.steps[0].title)}»</div>`
        : `<div class="ld-big">Урок пройден!</div><div class="ld-meta">Можно задать ещё вопросы или нажать «Закончить урок».</div>`;
    } else {
      main = `
        <div class="ld-step-head"><span class="ld-num">${s.index + 1}</span><span class="ld-kind k-${st.kind}">${esc(st.kind_ru)}</span>
          <b class="ld-cur-title">${esc(st.title)}</b></div>
        <div class="ld-help">${KIND_HELP[st.kind]}</div>
        ${st.notes.map((x) => `<div class="ld-note">${esc(x)}</div>`).join("")}
        ${this.lines(st.say)}
        ${st.kind === "quiz" ? this.quiz(s, st) : ""}
        ${st.kind === "game" ? this.game(s, st) : ""}
        ${st.kind === "skin" ? `<div class="ld-meta">Сейчас: ${SKIN_NAMES[s.stage.skin]}</div>
          <div class="ld-skins">${Object.keys(SKIN_NAMES).map((k, i) =>
            `<button class="btn${s.stage.skin === k ? " primary" : ""}" data-act="key" data-key="skin" data-arg="${i + 1}">${i + 1} · ${SKIN_NAMES[k]}</button>`).join("")}</div>` : ""}
        ${st.kind === "free" ? this.heard(s) : ""}
        ${s.mic_silent && ["launch", "call", "tree", "blizzard"].includes(st.kind)
          ? `<div class="ld-meta warn">Микрофон молчит — похоже, выключен. Игра пройдёт сама, но лучше включить микрофон.</div>` : ""}
        ${st.kind === "launch" ? this.launchPanel(s, st) : ""}
        ${st.kind === "freeze" ? this.freezePanel(s) : ""}
        ${st.kind === "maze" ? this.mazePanel(s, st) : ""}
        ${st.kind === "truth" ? this.truthPanel(s, st) : ""}
        ${st.kind === "flake" ? this.flakePanel(s) : ""}
        ${st.kind === "call" ? this.callPanel(s) : ""}
        ${st.kind === "tree" ? this.treePanel(s) : ""}
        ${st.kind === "blizzard" ? this.blizzardPanel(s) : ""}
        ${st.kind === "song" ? this.songPanel(s, st) : ""}
        ${st.reward ? `<div class="ld-meta">Награда за шаг: буква «${esc(st.reward)}»</div>` : ""}
        ${st.kind === "choice" ? `<div class="ld-skins">${st.options.map((o, i) =>
          `<button class="btn${i ? "" : " primary"}" data-act="key" data-key="skin" data-arg="${i + 1}">${i + 1} · ${esc(o.text)} → «${esc(o.step)}»</button>`).join("")}</div>${this.heard(s)}` : ""}
        ${st.goto ? `<div class="ld-meta">Дальше → «${esc(st.goto)}»</div>` : ""}`;
    }
    const next = sc.steps[s.index + 1];
    const pic = s.stage.picture ? `<div class="ld-stagepic">${ART[s.stage.picture] || ""}<span>${esc(s.stage.caption)}</span></div>` : "";
    return `
      <div class="ld-top">
        <div class="ld-title">${esc(sc.title)}</div>
        <span class="ld-progress">шаг ${Math.max(0, Math.min(s.index + 1, n))} из ${n}</span>
        ${s.word?.word ? `<span class="ld-word" title="Слово из букв-наград">${esc(wordText(s.word))}</span>` : ""}
        <span class="ld-time">${fmtTime(performance.now() / 1000 - this.elapsedAt)}</span>
        <span class="ld-status st-${s.status}"><span class="dot"></span>${STATUS[s.status] || s.status}</span>
        ${s.rehearsal ? '<span class="ld-rehearsal">Репетиция</span>' : ""}
        <div class="spacer"></div>
        <button class="btn" data-act="stage" title="Открыть окно для телевизора, если его закрыли">Экран урока</button>
        <button class="btn" data-act="stop">Закончить урок</button>
      </div>
      <div class="ld-run">
        <nav class="ld-steps">${nav}</nav>
        <div class="ld-main">
          <div class="ld-current">${main}</div>
          ${next ? `<div class="ld-next"><span class="ld-meta">Дальше:</span> <b>${esc(next.title)}</b>
            ${next.say[0] ? `<div class="ld-next-say">${esc(next.say[0])}</div>` : ""}</div>` : ""}
        </div>
        <aside class="ld-side">${pic}
          <div class="ld-keys">
            <div><kbd>→</kbd> дальше</div><div><kbd>←</kbd> назад</div>
            <div><kbd>Пробел</kbd> держать — слушает</div><div><kbd>Y</kbd> верно · пуск ракеты</div>
            <div><kbd>N</kbd> не то · стереть команду</div><div><kbd>H</kbd> подсказка</div>
            <div><kbd>R</kbd> повторить · заново</div><div><kbd>M</kbd> похвалить</div>
            <div><kbd>1</kbd>–<kbd>6</kbd> облик · выбор в сказке</div><div><kbd>Esc</kbd> замолчать</div>
          </div>
        </aside>
      </div>`;
  }

  heard(s) {
    if (s.status === "listening") return '<div class="ld-heard live">Слушаю… отпустите пробел, когда договорят</div>';
    if (s.status === "recognizing") return '<div class="ld-heard live">Распознаю…</div>';
    if (s.verdict === "empty") return '<div class="ld-heard">Не расслышал — попробуйте ещё раз ближе к микрофону</div>';
    if (!s.heard) return "";
    const v = { verno: ['ok', "верно"], wrong: ["bad", "не то"], answer: ["", ""], ignored: ["", "(на этом шаге ответа не ждём)"] }[s.verdict] || ["", ""];
    return `<div class="ld-heard">Услышал: «${esc(s.heard)}» ${v[1] ? `<b class="ld-${v[0]}">${v[1]}</b>` : ""}</div>`;
  }

  quiz(s, st) {
    return `
      <div class="ld-meta">Ответы: ${esc(st.answers.join(", "))}${s.answered ? ' · <b class="ld-ok">отгадали</b>' : ""}</div>
      ${st.hints.length ? `<div class="ld-meta">Подсказки (${Math.min(s.hint_no, st.hints.length)} из ${st.hints.length}):</div>${this.lines(st.hints)}` : ""}
      ${this.heard(s)}
      <div class="ld-skins">
        <button class="btn primary" data-act="key" data-key="yes">Y · Верно</button>
        <button class="btn" data-act="key" data-key="no">N · Не то</button>
        ${st.hints.length ? '<button class="btn" data-act="key" data-key="hint">H · Подсказка</button>' : ""}
      </div>`;
  }

  launchPanel(s, st) {
    const l = s.launch;
    return `<div class="ld-meta">${l ? `Попытка ${l.attempt}: ${LAUNCH_RU[l.phase]}${l.phase === "count" ? ` — ${l.n}` : ""}` : "Ракета на старте"}</div>
      <div class="ld-level" title="Черта — сколько нужно для взлёта (строка «громкость:» в уроке)"><i></i><b style="left:${st.loudness * 10}%"></b></div>
      <div class="ld-skins"><button class="btn" data-act="key" data-key="repeat">R · Запустить ещё раз</button></div>`;
  }

  truthPanel(s, st) {
    return `<div class="ld-meta">Ответ: <b>${esc(st.answers[0])}</b>${s.answered ? ' · <b class="ld-ok">ответили</b>' : ""}</div>
      ${st.hints.length ? `<div class="ld-meta">Пояснение после ответа:</div>${this.lines(st.hints)}` : ""}
      ${this.heard(s)}
      <div class="ld-skins">
        <button class="btn primary" data-act="key" data-key="yes">Y · Ответили верно</button>
        <button class="btn" data-act="key" data-key="no">N · Ответили неверно</button>
      </div>`;
  }

  flakePanel(s) {
    const f = s.flake;
    return `<div class="ld-meta">${f ? `Раунд ${f.round} из ${f.rounds}: ${FLAKE_RU[f.phase]}` : "Игра остановлена"}</div>
      ${f?.task ? `<div class="ld-note">Задание: ${esc(f.task)}</div>` : ""}
      <div class="ld-skins"><button class="btn primary" data-act="key" data-key="next">→ ${f?.phase === "pass" ? "Остановить музыку" : "Дальше"}</button></div>`;
  }

  callPanel(s) {
    const c = s.call;
    return `<div class="ld-meta">${c ? `Зовём ${CALL_NAME[c.target]}: ${CALL_RU[c.phase]}${c.peak != null ? ` (громкость ${Math.round(c.peak * 100)})` : ""}` : "Игра остановлена"}</div>
      <div class="ld-level" title="Громкость в микрофоне; черты — шёпот, голос, громко"><i></i><b style="left:45%"></b><b style="left:75%"></b></div>
      <div class="ld-skins"><button class="btn" data-act="key" data-key="repeat">R · Заново</button></div>`;
  }

  treePanel(s) {
    const t = s.tree;
    return `<div class="ld-meta">${t ? `Попытка ${t.attempt} из ${t.tries}: ${TREE_RU[t.phase]} · гирлянда ${Math.round(t.lit * 100)}%` : "Игра остановлена"}</div>
      <div class="ld-level"><i></i></div>
      <div class="ld-skins"><button class="btn" data-act="key" data-key="repeat">R · Заново</button></div>`;
  }

  blizzardPanel(s) {
    const b = s.blizzard;
    return `<div class="ld-meta">${b ? `Попытка ${b.attempt}: ${BLIZZARD_RU[b.phase]} · туча унесена на ${Math.round(b.progress * 100)}%` : "Игра остановлена"}</div>
      <div class="ld-level" title="Сила дуновения (крик не считается)"><i></i></div>
      <div class="ld-skins"><button class="btn" data-act="key" data-key="repeat">R · Заново</button></div>`;
  }

  songPanel(s, st) {
    const g = s.song;
    return `<div class="ld-meta">${g ? (g.phase === "done" ? "Песня спета" : g.manual ? "Играет ваша музыка — → следующая строка" : "Играет мелодия, строки идут сами") : "Песня остановлена"}</div>
      <ol class="ld-cmds">${st.lines.map((l, i) => `<li class="${g && i === g.at ? "next" : g && i < g.at ? "done" : ""}">${esc(l)}</li>`).join("")}</ol>
      <div class="ld-skins"><button class="btn" data-act="key" data-key="repeat">R · Сначала</button></div>`;
  }

  freezePanel(s) {
    const f = s.freeze;
    return `<div class="ld-meta">${f ? `Раунд ${f.round} из ${f.rounds}: ${FREEZE_RU[f.phase]}` : "Игра остановлена"}</div>
      <div class="ld-skins"><button class="btn" data-act="key" data-key="hush">Esc · Остановить</button></div>`;
  }

  mazePanel(s, st) {
    const m = s.maze;
    const prog = m.program.length ? m.program.map((d, i) => `<span class="ld-arrow${i === m.at ? " at" : ""}">${ARROW[d]}</span>`).join("")
      : '<span class="ld-meta">пусто — пусть дети скажут, куда лететь</span>';
    return `<div class="ld-meta">Программа · ${MAZE_RU[m.phase]}</div><div class="ld-prog">${prog}</div>
      ${mapText(st.maze, m.pos)}
      ${this.heard(s)}
      <div class="ld-skins">
        <button class="btn primary" data-act="key" data-key="yes">Y · Пуск</button>
        <button class="btn" data-act="key" data-key="no">N · Стереть последнюю</button>
        <button class="btn" data-act="key" data-key="repeat">R · Всё заново</button>
      </div>`;
  }

  game(s, st) {
    return `<div class="ld-meta">Команды (${s.sub} из ${st.commands.length}):</div>
      <ol class="ld-cmds">${st.commands.map((c, i) => `<li class="${i < s.sub ? "done" : i === s.sub ? "next" : ""}">${esc(c)}</li>`).join("")}</ol>
      ${this.heard(s)}`;
  }
}

// Карта маршрута текстом для пульта: Р — ракета, Ц — цель, А — астероид
function mapText(map, pos) {
  const ch = { ".": "·", R: "·", T: "Ц", A: "А" };
  return `<pre class="ld-map">${map.map((row, r) => row.map((x, c) =>
    pos && pos[0] === r && pos[1] === c ? "Р" : !pos && x === "R" ? "Р" : ch[x]).join(" ")).join("\n")}</pre>`;
}

// --- сцена (окно для телевизора) ---

const ROCKET_TURN = { up: -35, right: 55, down: 145, left: -125 }; // рисунок ракеты наклонён на 35°
let mazeKey = "", level = 0, levelTarget = 0, levelLoop = false;

// Громкость крика двигает ракету плавно, а не скачками по 10 раз в секунду
export function stageLevel(value) {
  levelTarget = value;
  if (levelLoop) return;
  levelLoop = true;
  const step = () => {
    level += (Math.max(levelTarget, level * 0.97) - level) * 0.25; // вверх быстро, вниз медленно
    document.body.style.setProperty("--lvl", level.toFixed(3)); // ракета, ёлка, шкала зова, вьюга
    if (Math.abs(level - levelTarget) > 0.002) requestAnimationFrame(step);
    else levelLoop = false;
  };
  requestAnimationFrame(step);
}

function launchView(el, l) {
  if (!el.firstChild) {
    el.innerHTML = `<div class="sl-count"></div><div class="sl-pad"><div class="sl-ship">${ART["ракета"]}</div></div>
      <div class="sl-meter"><i></i></div>`;
  }
  el.classList.toggle("show", !!l);
  if (!l) return;
  el.dataset.phase = l.phase;
  el.querySelector(".sl-count").textContent = l.phase === "count" ? l.n : l.phase === "listen" ? "Поехали!" : "";
  if (l.phase === "count" || l.phase === "weak") stageLevel(0);
}

function mazeView(el, m) {
  el.classList.toggle("show", !!m);
  if (!m) { mazeKey = ""; return; }
  const key = JSON.stringify(m.map) + m.target;
  const rows = m.map.length, cols = m.map[0].length;
  if (key !== mazeKey) { // поле строим один раз — тогда ракета едет по клеткам плавно
    mazeKey = key;
    el.innerHTML = `<div class="mz-grid" style="--rows:${rows};--cols:${cols}">
        ${m.map.map((row) => row.map((x) => `<div class="mz-cell">${x === "A" ? ART["астероид"] : x === "T" ? ART[m.target] || "" : ""}</div>`).join("")).join("")}
        <div class="mz-rocket"><div class="mz-ship">${ART["ракета"]}</div></div>
      </div>
      <div class="mz-prog"></div>
      <div class="mz-legend">${Object.keys(ARROW).map((d) => `<span>${ARROW[d]} ${ARROW_RU[d]}</span>`).join("")}</div>`;
  }
  el.dataset.phase = m.phase;
  const rocket = el.querySelector(".mz-rocket");
  rocket.style.left = `${(100 * m.pos[1]) / cols}%`;
  rocket.style.top = `${(100 * m.pos[0]) / rows}%`;
  rocket.querySelector(".mz-ship").style.transform = `rotate(${ROCKET_TURN[m.dir]}deg)`;
  el.querySelector(".mz-prog").innerHTML = m.program.map((d, i) =>
    `<span class="${i === m.at ? "at" : i < m.at ? "done" : ""}">${ARROW[d]}</span>`).join("");
}

let wordShown = "";
// Слово-награда: снежинки с буквами вверху экрана; новая буква прилетает
function wordView(el, w) {
  const on = !!w?.word;
  el.classList.toggle("show", on);
  if (!on) { wordShown = ""; return; }
  const key = w.word + w.got.join();
  if (key === wordShown) return;
  const was = wordShown;
  wordShown = key;
  el.classList.toggle("done", w.got.every(Boolean));
  el.innerHTML = [...w.word].map((ch, i) => `<div class="sw-flake${w.got[i] ? " got" : ""}${w.got[i] && i === w.new && was ? " new" : ""}">
    ${ART["снежинка"]}<span>${w.got[i] ? esc(ch) : ""}</span></div>`).join("");
}

function treeView(el, t) {
  el.classList.toggle("show", !!t);
  if (!t) return;
  if (!el.firstChild) el.innerHTML = `<div class="st-tree">${ART["ёлка"]}</div>`;
  el.dataset.phase = t.phase;
  const bulbs = [...el.querySelectorAll(".bulb")];
  const lit = Math.round(t.lit * bulbs.length);
  bulbs.forEach((b) => b.classList.toggle("on", +b.style.getPropertyValue("--n") < lit));
}

function callView(el, c) {
  el.classList.toggle("show", !!c);
  if (!c) return;
  if (!el.firstChild) {
    el.innerHTML = `<div class="sc-meter"><i></i>${[1, 5, 10].map((n) => `<div class="sc-mark" data-n="${n}"><span></span></div>`).join("")}</div>`;
  }
  el.dataset.phase = c.phase;
  el.querySelectorAll(".sc-mark").forEach((m) => m.classList.toggle("on", +m.dataset.n === c.target));
}

// Хоровод: три строки — прошлая, текущая (крупно) и следующая
function songView(el, g) {
  el.classList.toggle("show", !!g);
  if (!g) return;
  const at = Math.max(g.at, 0);
  el.innerHTML = [at - 1, at, at + 1].map((i) => `<div class="ss-line${i === at && g.at >= 0 ? " cur" : ""}">${i >= 0 && g.lines[i] ? esc(g.lines[i]) : "&nbsp;"}</div>`).join("");
}

function blizzardView(el, b) {
  el.classList.toggle("show", !!b);
  if (!b) return;
  const pic = b.picture || "снеговик";
  if (el.dataset.pic !== pic) {
    el.dataset.pic = pic;
    el.innerHTML = `<div class="sb-pic"><div class="sp-art">${ART[pic] || ""}</div>
      <div class="sb-cloud"><svg viewBox="0 0 400 300"><defs><radialGradient id="sb-g" cx="40%" cy="30%" r="80%">
        <stop offset="0" stop-color="#E4EAF6"/><stop offset="1" stop-color="#8E99B8"/></radialGradient></defs>
        <g fill="url(#sb-g)">${[[110, 180, 70], [180, 130, 85], [270, 140, 75], [320, 195, 55], [70, 215, 45], [200, 210, 80], [280, 220, 60]]
          .map(([x, y, r]) => `<circle cx="${x}" cy="${y}" r="${r}"/>`).join("")}</g>
        <path d="M150 180 q14 12 28 0 M222 180 q14 12 28 0" stroke="#4A5068" stroke-width="7" fill="none" stroke-linecap="round"/>
        <ellipse cx="200" cy="222" rx="13" ry="9" fill="#4A5068"/>
        <ellipse cx="136" cy="206" rx="15" ry="9" fill="#F2A3B4" opacity=".6"/><ellipse cx="264" cy="206" rx="15" ry="9" fill="#F2A3B4" opacity=".6"/>
        </svg></div></div>`; // сонная тучка: ветер её будит и уносит
  }
  el.dataset.phase = b.phase;
  el.style.setProperty("--gone", b.progress.toFixed(3));
}

export function stageView(root, stage) {
  const busy = !!(stage.launch || stage.maze || stage.tree || stage.call || stage.blizzard || stage.song);
  const picName = stage.picture || (stage.flake ? "снежинка" : "");
  const pic = !busy && picName && ART[picName];
  root.querySelector("#stage-pic").innerHTML = pic ? `<div class="sp-art">${pic}</div><div class="sp-cap">${esc(stage.caption)}</div>` : "";
  root.querySelector("#stage-pic").classList.toggle("show", !!pic);
  root.querySelector("#stage-pic").classList.toggle("spin", !!stage.flake && stage.flake.phase === "pass");
  const cards = root.querySelector("#stage-cards");
  cards.classList.toggle("show", !!stage.cards);
  document.body.classList.toggle("cards-on", !!stage.cards);
  cards.querySelectorAll("[data-skin]").forEach((c) => c.classList.toggle("on", c.dataset.skin === stage.skin));
  launchView(root.querySelector("#stage-launch"), stage.launch);
  mazeView(root.querySelector("#stage-maze"), stage.maze);
  wordView(root.querySelector("#stage-word"), stage.word);
  treeView(root.querySelector("#stage-tree"), stage.tree);
  callView(root.querySelector("#stage-call"), stage.call);
  blizzardView(root.querySelector("#stage-blizzard"), stage.blizzard);
  songView(root.querySelector("#stage-song"), stage.song);
  // надпись крупно: «замри», «горячая снежинка», ответ в «правде или небылице»
  const banner = root.querySelector("#stage-banner");
  const f = stage.freeze, fl = stage.flake;
  const [text, phase] = f ? [{ dance: "Танцуем!", freeze: "Замри!", done: "Молодцы!" }[f.phase], f.phase]
    : fl ? [{ pass: "Передаём!", stop: "Стоп!", task: "Стоп!", done: "Молодцы!" }[fl.phase], { pass: "dance", stop: "freeze", task: "freeze", done: "done" }[fl.phase]]
    : stage.truth ? [stage.truth === "правда" ? "Правда!" : "Небылица!", stage.truth === "правда" ? "yes" : "no"]
    : ["", ""];
  banner.textContent = text;
  banner.dataset.phase = phase;
  banner.classList.toggle("show", !!text);
  const choices = root.querySelector("#stage-choices");
  choices.innerHTML = (stage.choices || []).map((c, i) =>
    `<div class="ch-card"><div class="sc-num">${i + 1}</div>${ART[c.picture] || ""}<div class="ch-text">${esc(c.text)}</div></div>`).join("");
  choices.classList.toggle("show", !!stage.choices?.length);
  document.body.classList.toggle("cards-on", !!stage.cards);
  return { side: !!pic || busy || !!stage.choices?.length };
}
