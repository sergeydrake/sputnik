// Раздел настроек: строится по значениям и вариантам, которые присылает ядро (событие settings).
// Каждое изменение сохраняется сразу; модель и голос ядро перезагружает само.

const el = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c != null));
  return node;
};

export class SettingsPanel {
  constructor(root, { save, onLocal }) {
    this.root = root;
    this.save = save;           // (changes) => void — отправить ядру
    this.onLocal = onLocal;     // (changes) => void — применить в окне (фон, эмоции, губы)
    this.values = {};
    this.options = { styles: [], models: [], voices: [] };
    this.actions = {};          // кнопки: enroll, forget (голос), renameCommand, deleteCommand
  }

  update(values, options) {
    this.values = values;
    if (options) this.options = options;
    this.render();
  }

  set(changes) {
    Object.assign(this.values, changes);
    this.save(changes);
    this.onLocal(changes);
    this.flash();
  }

  flash() {
    const note = this.root.querySelector(".saved");
    if (!note) return;
    note.classList.add("show");
    clearTimeout(this.flashTimer);
    this.flashTimer = setTimeout(() => note.classList.remove("show"), 1400);
  }

  section(title, ...rows) {
    return el("section", {}, el("h3", { textContent: title }), ...rows);
  }

  row(label, control, hint) {
    return el("div", { className: "row" },
      el("div", { className: "label" }, el("span", { textContent: label }), hint ? el("small", { textContent: hint }) : null),
      control);
  }

  toggle(key) {
    const input = el("input", { type: "checkbox", checked: !!this.values[key] });
    input.onchange = () => this.set({ [key]: input.checked });
    return el("label", { className: "switch" }, input, el("span"));
  }

  segmented(key, items) {
    const box = el("div", { className: "segmented" });
    for (const [value, title] of items) {
      const b = el("button", { type: "button", textContent: title, className: this.values[key] === value ? "on" : "" });
      b.onclick = () => {
        box.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
        this.set({ [key]: value });
      };
      box.append(b);
    }
    return box;
  }

  slider(key, { min, max, step, format }) {
    const out = el("output", { textContent: format(this.values[key]) });
    const input = el("input", { type: "range", min, max, step, value: this.values[key] });
    input.oninput = () => (out.textContent = format(+input.value));
    input.onchange = () => this.set({ [key]: +input.value });
    return el("div", { className: "slider" }, input, out);
  }

  // Готовые значения кнопками и поле для своего: «10 с · 20 с · 30 с · 40 с · [ 55 ] с»
  presets(key, values, { min, max, unit }) {
    const box = el("div", { className: "presets" });
    const seg = el("div", { className: "segmented" });
    const input = el("input", { type: "number", min, max, step: 1, value: this.values[key], title: "Своё значение" });
    const mark = (v) => seg.querySelectorAll("button").forEach((b) => b.classList.toggle("on", +b.dataset.v === v));
    for (const v of values) {
      const b = el("button", { type: "button", textContent: `${v} ${unit}` });
      b.dataset.v = v;
      b.onclick = () => { input.value = v; mark(v); this.set({ [key]: v }); };
      seg.append(b);
    }
    mark(+this.values[key]);
    input.onchange = () => {
      const v = Math.max(min, Math.min(max, Math.round(+input.value || min)));
      input.value = v;
      mark(v);
      this.set({ [key]: v });
    };
    box.append(seg, el("label", { className: "custom" }, input, el("span", { textContent: unit })));
    return box;
  }

  // Строка текста: сохраняется, когда поле теряет фокус или нажат Enter
  text(key, placeholder) {
    const input = el("input", { type: "text", className: "text", value: this.values[key] || "", placeholder, spellcheck: false });
    input.onchange = () => {
      this.set({ [key]: input.value.trim() });
      if (key === "calendar") this.calWarn.hidden = !this.wrongCalendar();
    };
    return input;
  }

  wrongCalendar() {
    // ссылка «поделиться» (…/u/0?cid=…) открывает страницу календаря, а не сам календарь
    return (this.values.calendar || "").split(/\s+/).some((u) => u.includes("calendar.google.com") && !u.includes("/ical/"));
  }

  calendarWarning() {
    return this.calWarn = el("p", { className: "hint warn", hidden: !this.wrongCalendar(),
      textContent: "Это ссылка на страницу календаря, по ней Спутник календарь не прочитает. Нужен «Секретный адрес в формате iCal» — он начинается с https://calendar.google.com/calendar/ical/ и оканчивается на .ics." });
  }

  cards(key, items, describe) {
    const box = el("div", { className: "cards" });
    for (const item of items) {
      const card = el("button", { type: "button", className: "card" + (this.values[key] === item.id ? " on" : "") },
        el("b", { textContent: item.title }), el("small", { textContent: describe(item) }));
      card.onclick = () => {
        if (this.values[key] === item.id) return;
        box.querySelectorAll(".card").forEach((x) => x.classList.toggle("on", x === card));
        this.set({ [key]: item.id });
      };
      box.append(card);
    }
    return box;
  }

  voiceSection() {
    const vs = this.options.voice || { available: false, enrolled: false };
    const status = !vs.available ? "Недоступно: Спутник запущен без микрофона"
      : vs.enrolled ? `Образец записан ${vs.date || ""}`.trim() : "Образец голоса ещё не записан";
    const buttons = el("div", { className: "row buttons" });
    if (vs.available) {
      const rec = el("button", { type: "button", className: "btn", textContent: vs.enrolled ? "Записать заново" : "Записать мой голос" });
      rec.onclick = () => this.actions.enroll?.();
      buttons.append(rec);
      if (vs.enrolled) {
        const del = el("button", { type: "button", className: "btn quiet", textContent: "Удалить образец" });
        del.onclick = () => { if (confirm("Удалить образец голоса? Спутник перестанет отличать вас от гостей.")) this.actions.forget?.(); };
        buttons.append(del);
      }
    }
    return this.section("Узнавание голоса",
      el("p", { className: "hint", textContent: "Спутник отличает ваш голос от чужих. С гостем он говорит вежливо, но не рассказывает о вас, не трогает заметки, напоминания и память — а потом сообщает вам, что спрашивали." }),
      el("p", { className: "status-line", textContent: status }),
      buttons,
      vs.enrolled ? this.row("Узнавать голос", this.toggle("voice_id")) : null,
      vs.enrolled ? this.row("Гостям", this.segmented("guests", [["answer", "Отвечать"], ["ignore", "Не отвечать"]]),
        "«Не отвечать» — Спутник молчит, когда говорит не владелец: не реагирует на разговоры вокруг") : null,
    );
  }

  filesSection() {
    const pick = el("button", { type: "button", className: "btn quiet", textContent: "Добавить папку" });
    pick.onclick = () => this.actions.pickFolder?.();
    const mail = this.options.mail || {};
    const pass = el("input", { type: "password", className: "text", placeholder: mail.password ? "Пароль сохранён" : "Пароль приложения",
      autocomplete: "off", spellcheck: false });
    const savePass = el("button", { type: "button", className: "btn quiet", textContent: "Сохранить и проверить" });
    savePass.onclick = () => {
      if (pass.value.trim()) this.actions.saveMailPassword?.(pass.value.trim());
      else if (mail.password) this.actions.checkMail?.();
      pass.value = "";
    };
    return this.section("Документы и почта",
      el("p", { className: "hint", textContent: "«Найди договор аренды», «перескажи его», «открой второй» — по файлам PDF, Word и текстовым в выбранных папках. Выбирайте папки с документами, а не весь диск: Спутник читает в них до 5000 файлов." }),
      this.row("Папки с документами", this.text("doc_dirs", "Например, /home/имя/Документы/Договоры"), "Несколько папок — через «;»"),
      el("div", { className: "row buttons" }, pick),
      this.options.documents ? el("p", { className: "status-line", textContent: this.options.documents }) : null,
      el("p", { className: "hint", textContent: "«Есть новые письма?», «что пишет Иван?», «прочитай первое» — почта только читается: Спутник не отправляет и не удаляет письма и не помечает их прочитанными. Нужен пароль приложения, а не обычный пароль: Яндекс ID → «Безопасность» → «Пароли приложений» → «Почта». В настройках Яндекс Почты → «Почтовые программы» включите доступ по IMAP." }),
      this.row("Адрес почты", this.text("mail", "имя@yandex.ru")),
      this.row("Сервер IMAP", this.text("mail_server", "Подбирается по адресу"),
        "Нужен для почты на своём домене: если она в Яндексе — imap.yandex.ru"),
      this.row("Пароль приложения", pass, "Хранится на этом компьютере, в окно не возвращается"),
      el("div", { className: "row buttons" }, savePass),
      mail.status ? el("p", { className: "status-line", textContent: mail.status }) : null,
    );
  }

  commandsSection() {
    const list = this.options.commands || [];
    const items = list.map((c) => {
      const rename = el("button", { type: "button", className: "btn quiet", textContent: "Переименовать" });
      rename.onclick = () => {
        const name = prompt("Новое название команды — фраза, которую вы будете говорить:", c.name);
        if (name && name.trim() && name.trim() !== c.name) this.actions.renameCommand?.(c.name, name.trim());
      };
      const del = el("button", { type: "button", className: "btn quiet", textContent: "Удалить" });
      del.onclick = () => { if (confirm(`Удалить команду «${c.name}»?`)) this.actions.deleteCommand?.(c.name); };
      return el("div", { className: "command" },
        el("b", { textContent: `«${c.name}»` }), el("small", { textContent: c.steps }),
        el("div", { className: "row buttons" }, rename, del));
    });
    return this.section("Мои команды",
      el("p", { className: "hint", textContent: "Скажите «Спутник, научись» — он спросит название и что делать, перечислит шаги и запомнит после «да». Или одной фразой: «научись: когда я скажу „рабочий режим“ — открой Телеграм и включи музыку». Выполнять команды может только владелец." }),
      list.length ? null : el("p", { className: "status-line", textContent: "Выученных команд пока нет" }),
      ...items,
    );
  }

  render() {
    const v = this.values, o = this.options;
    const body = el("div", { className: "settings-body" },
      this.section("Облик",
        this.cards("skin", [
          { id: "sputnik", title: "Спутник", about: "Первый спутник Земли: блестящий шар с четырьмя антеннами" },
          { id: "classic", title: "Золотая сетка", about: "Лицо из золотых точек и линий" },
          { id: "mask", title: "Синяя маска", about: "Маска из синего пунктира, дорожки как на плате" },
          { id: "orb", title: "Планета", about: "Шар из звёздной пыли с глазами-огоньками" },
          { id: "snowglobe", title: "Снежный шар", about: "Стеклянный шар с зимней деревней: снег внутри взлетает от голоса" },
          { id: "snowman", title: "Снеговик", about: "Добрый снеговик в синем ведёрке, варежках и шарфе, с лёгким сиянием вокруг" },
        ], (x) => x.about),
      ),
      this.section("Окно",
        this.row("Фон", this.segmented("sky_theme", [["space", "Космос"], ["winter", "Зима"], ["season", "По сезону"]]),
          "«По сезону» — зимний фон со снегом и северным сиянием с 15 декабря по 14 января, в остальное время космос"),
        this.row("Яркость фона", this.segmented("sky", [["off", "Выкл."], ["quiet", "Тихий"], ["normal", "Обычный"]])),
        this.row("Системные строки в журнале", this.toggle("system_log"), "Загрузка, переключения, ошибки"),
      ),
      this.section("Общение",
        this.cards("style", o.styles, (s) => s.about),
        this.row("Эмоции на лице", this.toggle("emotions"), "Спутник выбирает выражение по смыслу ответа"),
        this.row("Сила выражений", this.segmented("emotion_strength", [["quiet", "Сдержанно"], ["normal", "Обычно"], ["bright", "Ярко"]])),
      ),
      this.section("Мозг",
        this.cards("model", o.models.map((m) => ({ id: m.name, title: m.name, note: m.note, size: m.size_gb })),
          (m) => [m.size != null ? `${String(m.size).replace(".", ",")} ГБ` : "", m.note].filter(Boolean).join(" · ")),
        el("p", { className: "hint", textContent: "Модель и голос делят видеопамять видеокарты. Смена модели займёт несколько секунд." }),
      ),
      this.section("Голос",
        this.cards("tts", o.voices, (x) => x.about),
        this.row("Задержка губ", this.slider("lip_delay", { min: 0, max: 0.4, step: 0.02, format: (x) => `${Math.round(x * 1000)} мс` }),
          "Если губы опережают звук — больше, отстают — меньше"),
      ),
      this.section("Слушание",
        this.row("Обращение", this.segmented("always_listen", [[false, "По имени"], [true, "Всегда слушать"]])),
        this.row("Слушать после ответа", this.presets("dialog_s", [10, 20, 30, 40], { min: 5, max: 300, unit: "с" }),
          "Столько секунд Спутник ждёт продолжения без обращения по имени. Меньше — реже отвечает на чужие разговоры. В режиме «Всегда слушать» не действует"),
        this.row("Пауза в конце фразы", this.slider("pause_ms", { min: 600, max: 2500, step: 100, format: (x) => `${(x / 1000).toFixed(1).replace(".", ",")} с` }),
          "Сколько молчать, чтобы Спутник начал отвечать"),
        this.row("Умная пауза", this.toggle("smart_pause"), "Ждать дольше, если фраза оборвалась на «и…», «мне…», «ээ…»"),
        this.row("Перебивать голосом", this.segmented("barge", [["off", "Выкл."], ["name", "Имя или «стоп»"], ["any", "Любой речью"]]),
          "«Спутник, …», «стоп», «хватит» — пока он отвечает. «Любой речью» — для наушников: из динамиков Спутник может принять эхо своего голоса за вас. Esc в окне работает всегда"),
        this.row("Чувствительность микрофона", this.slider("vad_threshold", { min: 0.3, max: 0.8, step: 0.05, format: (x) => (x <= 0.4 ? "высокая" : x >= 0.65 ? "низкая" : "средняя") }),
          "Высокая ловит тихую речь, низкая меньше реагирует на шум"),
      ),
      this.voiceSection(),
      this.section("Календарь и сводка",
        el("p", { className: "hint", textContent: "«Спутник, доброе утро» — встречи на сегодня, напоминания, погода и новости. «Что у меня в пятницу?», «Когда стоматолог?» — по календарю. Где взять ссылку: Google-календарь в браузере → шестерёнка → «Настройки» → слева ваш календарь → «Интеграция календаря» → «Секретный адрес в формате iCal». Календарь Спутник только читает. Ссылку никому не показывайте: по ней видно все встречи." }),
        this.row("Календарь", this.text("calendar", "https://calendar.google.com/calendar/ical/…/basic.ics"),
          "Несколько календарей — ссылки через пробел"),
        this.calendarWarning(),
        this.row("Город для погоды", this.text("city", "Например, Москва")),
      ),
      this.filesSection(),
      this.commandsSection(),
    );
    const head = el("div", { className: "settings-head" },
      el("span", { textContent: "Настройки" }), el("span", { className: "saved", textContent: "Сохранено" }));
    const scroll = this.root.querySelector(".settings-body")?.scrollTop || 0;
    this.root.replaceChildren(head, body);
    body.scrollTop = scroll;
  }
}
