"""Спокойный ролик для воспитателя: как пройдёт «Папин урок» со Спутником (1920×1080, около трёх минут).

Рассказывает сам Спутник клоном голоса, внизу — субтитры (ролик можно смотреть без звука), фоном — тихая музыка.
Сцены и реплики — в SCENES; время каждой реплики считается по длине озвучки, поэтому текст можно менять свободно.

uv run python -m promo.lesson_video voice    # озвучить реплики (видеокарта, клон голоса)
uv run python -m promo.lesson_video render   # кадры (окно Qt WebEngine, как у promo.render)
uv run python -m promo.lesson_video music    # тихая музыка + голос → звуковая дорожка
uv run python -m promo.lesson_video encode   # → docs/video/Папины уроки со Спутником.mp4
uv run python -m promo.lesson_video all
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build" / "lesson"
VOICE = BUILD / "voice"
PAGE = ROOT.parent / "sputnik" / "ui" / "web" / "promo" / "lessons.html"
OUT = ROOT.parent / "docs" / "video" / "Папины уроки со Спутником.mp4"
FPS, W, H = 30, 1920, 1080
GAP = 1.1  # пауза между репликами внутри сцены, с — спокойный темп
SCENE_PAD = 2.4  # пауза после сцены, с
SENTENCE_PAUSE = 0.45  # пауза между предложениями одной реплики, с

# Сцены: что на экране (kind и поля для страницы) и что говорит Спутник
SCENES = [
    {"id": "intro", "kind": "title", "lines": [
        ("hello", "Здравствуйте! Меня зовут Спутник."),
        ("whoami", "Я голосовой помощник, который живёт на компьютере."),
    ]},
    {"id": "who", "kind": "list", "title": "Кто такой Спутник", "items": [
        "Слышит ребят и отвечает сам — это не мультфильм и не запись",
        "Живое лицо: губы двигаются, глаза улыбаются и удивляются",
        "Нейросеть внутри — прямо на ноутбуке, без интернета",
        "Создан папой Василисы",
    ], "lines": [
        ("who1", "Я не мультфильм и не запись. Я слышу, что мне говорят, и отвечаю сам."),
        ("who2", "У меня есть лицо: когда я говорю, двигаются губы, а глаза улыбаются или удивляются."),
        ("who3", "Внутри меня работает нейросеть, как у больших голосовых помощников. Только прямо на ноутбуке, без интернета."),
        ("who4", "Меня создал папа Василисы."),
    ]},
    {"id": "idea", "kind": "idea", "lines": [
        ("idea", "Он предлагает провести со мной «Папин урок». Про космос и про то, как устроен робот."),
    ]},
    {"id": "format", "kind": "facts", "title": "Как это устроено", "items": [
        ["около 25 минут", "для группы ребят пяти лет"],
        ["ведёт папа", "Спутник помогает"],
        ["экран", "лицо Спутника и картинки на телевизоре"],
    ], "lines": [
        ("format1", "Урок длится около двадцати пяти минут."),
        ("format2", "Ведёт его папа, а я помогаю. Говорю, показываю картинки и играю с ребятами."),
    ]},
    {"id": "plan", "kind": "chapter", "title": "Как пройдёт урок", "lines": [
        ("plan", "Вот как пройдёт урок."),
    ]},
    {"id": "robot", "kind": "pictures", "step": 1, "title": "Как устроен робот",
     "pictures": [["микрофон", "уши"], ["компьютер", "голова"], ["колонка", "рот"]], "lines": [
        ("robot", "Сначала я расскажу, как устроен робот. Уши — это микрофон, голова — компьютер, а рот — колонка."),
    ]},
    {"id": "game", "kind": "pictures", "step": 2, "title": "Игра «Папа-робот»", "pictures": [["робот", ""]], "lines": [
        ("game1", "Потом — игра «Папа-робот». Ребята дают команды, а папа выполняет их точь-в-точь."),
        ("game2", "Так дети узнают, что такое программа."),
    ]},
    {"id": "riddles", "kind": "pictures", "step": 3, "title": "Загадки про космос",
     "pictures": [["луна", "Луна"], ["ракета", "Ракета"], ["солнце", "Солнце"]], "lines": [
        ("riddles", "Дальше — загадки про космос. Про Луну, звёзды, Солнце и ракету."),
    ]},
    {"id": "launch", "kind": "launch", "step": 4, "title": "Запуск ракеты", "lines": [
        ("launch", "Потом мы запустим ракету. Ребята кричат «Поехали!», и ракета на экране взлетает тем выше, чем громче крик."),
    ]},
    {"id": "moves", "kind": "freeze", "step": 5, "title": "Зарядка и «Замри»", "lines": [
        ("moves", "Будут и подвижные игры. Зарядка «Спутник говорит» и космическая «Замри» под музыку."),
    ]},
    {"id": "faces", "kind": "skins", "step": 6, "title": "Выбор лица и вопросы", "lines": [
        ("faces", "Ребята выберут, какое у меня будет лицо, и смогут задать мне свои вопросы."),
    ]},
    {"id": "safe", "kind": "list", "title": "Бережно к детям", "items": [
        "Ничего не запоминаю, голоса детей не записываются",
        "Работаю без интернета — прямо на ноутбуке",
        "Взрослые и страшные темы — «спросите папу или воспитателя»",
        "Папа может остановить меня в любой момент",
    ], "lines": [
        ("safe1", "Я ничего не запоминаю и не записываю голоса детей."),
        ("safe2", "На уроке я работаю без интернета, прямо на ноутбуке."),
        ("safe3", "На страшные и взрослые темы я не отвечаю, а предлагаю спросить папу или воспитателя."),
        ("safe4", "А папа в любой момент может меня остановить."),
    ]},
    {"id": "needs", "kind": "list", "title": "Что понадобится", "items": [
        "Телевизор или проектор, к которому можно подключить ноутбук",
        "Розетка рядом",
        "Около 25 минут — утром или после полдника",
        "Ноутбук, колонку и микрофон папа принесёт",
    ], "lines": [
        ("needs1", "От детского сада понадобится только телевизор или проектор и розетка рядом."),
        ("needs2", "Ноутбук, колонку и микрофон папа принесёт с собой."),
    ]},
    {"id": "bye", "kind": "outro", "lines": [
        ("bye1", "Будем рады прийти к ребятам в гости."),
        ("bye2", "До встречи на уроке! Бип-бип!"),
    ]},
]


def trim_tail(audio: np.ndarray, rate: int, gap_s: float = 0.12, max_tail_s: float = 0.35) -> np.ndarray:
    """Клон иногда дописывает после фразы короткий лишний звук («…робот. По»): тишина, потом всплеск.
    Если в конце после паузы от gap_s остаётся меньше max_tail_s звука — отрезаем его вместе с паузой."""
    win = rate // 100
    n = len(audio) // win
    if n < 10:
        return audio
    rms = np.sqrt((audio[: n * win].reshape(n, win) ** 2).mean(axis=1))
    loud = rms > 0.02 * rms.max()
    end = int(np.flatnonzero(loud)[-1]) + 1 if loud.any() else n
    i = end - 1
    while i > 0 and loud[i]:  # начало последнего звучащего куска
        i -= 1
    tail = end - (i + 1)
    j = i
    while j > 0 and not loud[j]:  # пауза перед ним
        j -= 1
    gap = i - j
    if gap * 0.01 >= gap_s and tail * 0.01 <= max_tail_s and j > 0.5 * n:
        return audio[: (j + 1) * win + int(0.04 * rate)]
    return audio


def voice():
    """Озвучить реплики клоном (только новые или изменённые) и записать движения губ."""
    from promo.make_voice import trim_silence
    from sputnik import config
    from sputnik.lipsync import FPS as LIP_FPS, mouth_frames
    from sputnik.tts import Voice

    config.TTS_ENGINE = "clone"
    VOICE.mkdir(parents=True, exist_ok=True)
    meta_file = VOICE / "lines.json"
    meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.exists() else {}
    v = None
    lines = {key: text for s in SCENES for key, text in s["lines"]}
    for key, text in lines.items():
        if key in meta and meta[key]["text"] == text and (VOICE / f"{key}.wav").exists():
            continue
        v = v or Voice()
        # каждое предложение отдельно и ровная пауза между ними: внутри одной фразы клон паузы почти не делает
        parts = [trim_tail(trim_silence(v.synth(p).astype(np.float32), v.rate), v.rate)
                 for p in re.split(r"(?<=[.!?…])\s+", text) if p]
        pause = np.zeros(int(SENTENCE_PAUSE * v.rate), dtype=np.float32)
        audio = np.concatenate([x for part in parts for x in (part, pause)][:-1])
        sf.write(VOICE / f"{key}.wav", audio, v.rate)
        meta[key] = {"text": text, "duration": round(len(audio) / v.rate, 3), "fps": LIP_FPS,
                     "frames": mouth_frames(audio, v.rate)}
        print(f"{key}: {meta[key]['duration']} с — {text}", flush=True)
    meta = {k: meta[k] for k in lines}
    meta_file.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    timeline()


def timeline() -> dict:
    """Время сцен и реплик по длине озвучки: build/lesson/timeline.json."""
    meta = json.loads((VOICE / "lines.json").read_text(encoding="utf-8"))
    t = 2.0  # заставка до первой реплики
    scenes = []
    for s in SCENES:
        start = t
        lines = []
        t += 1.3 if s["kind"] != "title" else 0  # сначала появляется картинка, потом голос
        for key, text in s["lines"]:
            lines.append({"id": key, "text": text, "t": round(t, 3), "duration": meta[key]["duration"]})
            t += meta[key]["duration"] + GAP
        t += SCENE_PAD - GAP
        scenes.append({**{k: v for k, v in s.items() if k != "lines"}, "start": round(start, 3), "end": round(t, 3),
                       "lines": lines})
    tl = {"fps": FPS, "width": W, "height": H, "duration": round(t + 3.0, 2), "scenes": scenes}
    (BUILD / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"ролик: {tl['duration']:.1f} с, сцен {len(scenes)}")
    return tl


def render():
    subprocess.run([sys.executable, "-m", "promo.render", "--page", str(PAGE), "--timeline", str(BUILD / "timeline.json"),
                    "--lines", str(VOICE / "lines.json"), "--out", str(BUILD / "frames")], check=True)


def music():
    """Тихая музыка (мягкие аккорды и колокольчики, 72 удара в минуту) и голос поверх, с приглушением музыки."""
    tl = json.loads((BUILD / "timeline.json").read_text(encoding="utf-8"))
    sr = 48000
    n = int(tl["duration"] * sr)
    rng = np.random.default_rng(4)
    pad, bells, voice_bus = np.zeros(n), np.zeros(n), np.zeros(n)
    beat = 60 / 72
    chords = [(261.63, 329.63, 392.00), (220.00, 261.63, 329.63), (174.61, 220.00, 261.63), (196.00, 246.94, 293.66)]
    bar = 4 * beat
    t_bar = np.arange(int(bar * sr)) / sr
    for b in range(int(tl["duration"] / bar) + 1):
        c = chords[b % 4]
        env = np.minimum(1, t_bar / 1.2) * np.minimum(1, (bar - t_bar) / 1.0)  # мягко вступает и затихает
        chord = sum(np.sin(2 * np.pi * f * t_bar) * (0.6 if k else 1) + 0.25 * np.sin(2 * np.pi * f * 2.003 * t_bar)
                    for k, f in enumerate(c)) * env
        i = int(b * bar * sr)
        seg = chord[: max(0, n - i)]
        pad[i:i + len(seg)] += seg
        for k in range(4):  # колокольчик на каждую долю — нота аккорда октавой выше
            j = int((b * bar + k * beat) * sr)
            if j >= n or rng.random() < 0.3:
                continue
            f = c[(k + b) % 3] * 2
            tb = np.arange(int(1.6 * sr)) / sr
            bell = (np.sin(2 * np.pi * f * tb) + 0.3 * np.sin(2 * np.pi * f * 2.76 * tb)) * np.exp(-tb * 3.2) * np.minimum(1, tb / 0.004)
            seg = bell[: n - j]
            bells[j:j + len(seg)] += seg
    music = pad / np.abs(pad).max() * 0.6 + bells / max(np.abs(bells).max(), 1e-6) * 0.35
    import soxr

    duck = np.ones(n)
    for s in tl["scenes"]:
        for line in s["lines"]:
            audio, rate = sf.read(VOICE / f"{line['id']}.wav", dtype="float32")
            audio = soxr.resample(audio, rate, sr)
            i = int(line["t"] * sr)
            seg = audio[: n - i]
            voice_bus[i:i + len(seg)] += seg
            a, b = max(0, i - int(0.3 * sr)), min(n, i + len(seg) + int(0.4 * sr))
            duck[a:b] = 0.35
    duck = np.convolve(duck, np.ones(int(0.3 * sr)) / int(0.3 * sr), mode="same")  # плавно, без «качелей»
    fade = np.minimum(1, np.arange(n) / (2 * sr)) * np.minimum(1, (n - np.arange(n)) / (3 * sr))
    voice_bus *= 0.9 / max(np.abs(voice_bus).max(), 1e-6)
    mix = voice_bus + music * 0.16 * duck * fade
    mix = np.clip(mix, -0.98, 0.98)
    sf.write(BUILD / "soundtrack.wav", np.stack([mix, mix], axis=1).astype(np.float32), sr)
    print(f"{BUILD / 'soundtrack.wav'}: {n / sr:.1f} с")


def encode():
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("нет ffmpeg: sudo apt install ffmpeg")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        ffmpeg, "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(BUILD / "frames" / "%05d.jpg"),
        "-i", str(BUILD / "soundtrack.wav"),
        "-c:v", "libx264", "-preset", "slow", "-crf", "20", "-pix_fmt", "yuv420p", "-profile:v", "high",
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", "-shortest", str(OUT),
    ], check=True)
    print(f"{OUT} ({OUT.stat().st_size / 1e6:.1f} МБ)")


if __name__ == "__main__":
    steps = {"voice": voice, "timeline": timeline, "render": render, "music": music, "encode": encode}
    for name in (sys.argv[1:] or ["all"]):
        for step in (steps.values() if name == "all" else [steps[name]]):
            step()
