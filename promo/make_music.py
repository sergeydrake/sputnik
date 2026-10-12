"""Саундтрек ролика: музыка (синтез на numpy), звуковые эффекты и голос Спутника по timeline.json.

Всё генерируется здесь же — без сэмплов и чужих треков. Результат: promo/build/soundtrack.wav (48 кГц, стерео).
"""

import json
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr
from scipy.signal import fftconvolve

ROOT = Path(__file__).resolve().parent
SR = 48000
RNG = np.random.default_rng(7)

# Am – F – C – G, по такту (2 с при 120 ударах в минуту)
CHORDS = [
    [110.00, 130.81, 164.81, 220.00],
    [87.31, 110.00, 130.81, 174.61],
    [130.81, 164.81, 196.00, 261.63],
    [98.00, 123.47, 146.83, 196.00],
]
ROOTS = [55.00, 43.65, 65.41, 49.00]


def env_ar(n, attack, release):
    """Огибающая: быстрая атака, экспоненциальный спад (длины в сэмплах)."""
    e = np.exp(-np.arange(n) / max(release, 1))
    a = min(attack, n)
    if a:
        e[:a] *= np.linspace(0, 1, a)
    return e


def lowpass(x, cutoff):
    """Однополюсный фильтр нижних частот; cutoff — число или массив по сэмплам (Гц)."""
    cutoff = np.broadcast_to(np.asarray(cutoff, dtype=np.float64), x.shape)
    a = 1 - np.exp(-2 * np.pi * cutoff / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i in range(len(x)):  # медленно, но трек короткий
        acc += a[i] * (x[i] - acc)
        y[i] = acc
    return y


def lowpass_fast(x, cutoff):
    """То же для постоянной частоты среза — через scipy."""
    from scipy.signal import lfilter

    a = 1 - np.exp(-2 * np.pi * cutoff / SR)
    return lfilter([a], [1, -(1 - a)], x)


def highpass_fast(x, cutoff):
    return x - lowpass_fast(x, cutoff)


def saw(freq, n, detune=0.0):
    t = np.arange(n) / SR
    f = freq * (1 + detune)
    return 2 * ((t * f) % 1.0) - 1


class Track:
    def __init__(self, seconds):
        self.n = int(seconds * SR)
        self.bus = {k: np.zeros((self.n, 2)) for k in ("music", "drums", "fx", "voice")}

    def add(self, bus, t, sig, gain=1.0, pan=0.0):
        i = int(t * SR)
        if i >= self.n:
            return
        sig = sig[: self.n - i]
        left, right = np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4)
        mono = sig if sig.ndim == 1 else None
        if mono is not None:
            self.bus[bus][i: i + len(sig), 0] += mono * gain * left * 1.414
            self.bus[bus][i: i + len(sig), 1] += mono * gain * right * 1.414
        else:
            self.bus[bus][i: i + len(sig)] += sig * gain


# --- инструменты ---

def kick():
    n = int(0.45 * SR)
    t = np.arange(n) / SR
    f = 45 + 110 * np.exp(-t * 28)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 7)
    click = RNG.standard_normal(n) * np.exp(-t * 300) * 0.25
    return np.tanh((body + click) * 1.6)


def hat():
    n = int(0.08 * SR)
    x = highpass_fast(RNG.standard_normal(n), 7000)
    return x * np.exp(-np.arange(n) / SR * 60)


def clap():
    n = int(0.3 * SR)
    t = np.arange(n) / SR
    noise = highpass_fast(RNG.standard_normal(n), 1200) * np.exp(-t * 18)
    tone = np.sin(2 * np.pi * 190 * t) * np.exp(-t * 30) * 0.5
    return noise + tone


def pluck(freq, dur=0.25):
    n = int(dur * SR)
    t = np.arange(n) / SR
    x = np.sign(np.sin(2 * np.pi * freq * t)) * 0.5 + np.sin(2 * np.pi * freq * 2 * t) * 0.3
    return lowpass_fast(x, 3500) * np.exp(-t * 14)


def boom(dur=2.4, big=1.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = 30 + 60 * np.exp(-t * 3)
    sub = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 1.6)
    noise = lowpass_fast(RNG.standard_normal(n), 900) * np.exp(-t * 4) * 0.6
    return np.tanh((sub + noise) * 1.4 * big)


def riser(dur):
    n = int(dur * SR)
    p = np.linspace(0, 1, n)
    noise = RNG.standard_normal(n)
    # полоса шума поднимается вверх; громкость нарастает к удару
    x = highpass_fast(noise, 400) * 0.5 + lowpass(noise, 300 + 9000 * p ** 2) * 0.5
    tone = np.sin(2 * np.pi * np.cumsum(200 + 900 * p ** 2) / SR) * 0.15
    return (x + tone) * p ** 2.2


def whoosh(dur=0.5):
    n = int(dur * SR)
    p = np.linspace(0, 1, n)
    x = lowpass(RNG.standard_normal(n), 300 + 5000 * np.sin(np.pi * p))
    return x * np.sin(np.pi * p) ** 2


def blip(f0=880, f1=1320, dur=0.18):
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = f0 + (f1 - f0) * np.minimum(1, t / 0.05)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * env_ar(n, int(0.004 * SR), 0.05 * SR)


def tick():
    n = int(0.03 * SR)
    t = np.arange(n) / SR
    return np.sin(2 * np.pi * 3200 * t) * np.exp(-t * 180)


def pad_chord(freqs, dur, brightness):
    n = int(dur * SR)
    x = np.zeros(n)
    for f in freqs:
        for d in (-0.004, 0.0, 0.005):
            x += saw(f, n, d)
    x /= len(freqs) * 3
    x = lowpass_fast(x, brightness)
    fade = int(0.08 * SR)
    x[:fade] *= np.linspace(0, 1, fade)
    x[-fade:] *= np.linspace(1, 0, fade)
    return x


def reverb(x, seconds=1.6, mix=0.25):
    n = int(seconds * SR)
    ir = RNG.standard_normal((n, 2)) * np.exp(-np.arange(n) / SR * 4.5)[:, None]
    ir = lowpass_fast(ir[:, 0], 5000)[:, None] * [1, 0.9] + lowpass_fast(ir[:, 1], 5000)[:, None] * [0.1, 1]
    wet = np.stack([fftconvolve(x[:, c], ir[:, c])[: len(x)] for c in range(2)], axis=1)
    wet *= np.max(np.abs(x)) / (np.max(np.abs(wet)) + 1e-9)
    return x + wet * mix


# --- сборка ---

def main():
    tl = json.loads((ROOT / "timeline.json").read_text(encoding="utf-8"))
    beat = 60 / tl["bpm"]
    bar = beat * 4
    T = Track(tl["duration"])

    order = sorted(tl["sections"].items(), key=lambda kv: kv[1])

    def section(t):
        name = order[0][0]
        for n, start in order:
            if t >= start:
                name = n
        return name

    S = tl["sections"]

    # пэд: каждый такт — аккорд; яркость и громкость по сценам
    for k in range(int(tl["duration"] / bar)):
        t = k * bar
        sec = section(t)
        bright = {"intro": 500 + 400 * k, "verse": 1400, "skills": 1800, "pc": 2000, "emotions": 2200, "skins": 2400,
                  "privacy": 1100, "finale": 2600, "end": 900}[sec]
        gain = {"intro": 0.25 + 0.15 * k, "verse": 0.45, "skills": 0.4, "pc": 0.42, "emotions": 0.45, "skins": 0.45,
                "privacy": 0.6, "finale": 0.55, "end": 0.6}[sec]
        T.add("music", t, pad_chord(CHORDS[k % 4], bar + 0.1, bright), gain)

    # бас восьмыми с «подкачкой» от бочки
    for k in range(int(S["verse"] / (beat / 2)), int(S["end"] / (beat / 2))):
        t = k * beat / 2
        sec = section(t)
        if sec == "privacy" and (k % 4) not in (0, 3):
            continue
        root = ROOTS[int(t / bar) % 4]
        n = int(beat / 2 * SR)
        note = lowpass_fast(saw(root, n) + 0.5 * saw(root * 2, n, 0.003), 420) * env_ar(n, int(0.01 * SR), 0.2 * SR)
        T.add("music", t, note, 0.55)

    # ударные
    for k in range(int(S["verse"] / beat), int(S["end"] / beat)):
        t = k * beat
        sec = section(t)
        if sec == "privacy" and k % 2:
            continue
        T.add("drums", t, kick(), 0.9)
        if sec in ("skills", "pc", "emotions", "skins", "finale") and k % 2 == 1:
            T.add("drums", t, clap(), 0.35, pan=0.05)
        if sec in ("skills", "pc", "emotions", "skins", "finale", "verse"):
            T.add("drums", t + beat / 2, hat(), 0.18 if sec == "verse" else 0.25, pan=0.3)
    # арпеджио в сцене умений: шестнадцатые по звукам аккорда, стерео «пинг-понг»
    for k in range(int(S["skills"] / (beat / 4)), int(S["emotions"] / (beat / 4))):
        t = k * beat / 4
        ch = CHORDS[int(t / bar) % 4]
        f = ch[[0, 2, 3, 1][k % 4]] * 2
        T.add("music", t, pluck(f), 0.16, pan=0.5 if k % 2 else -0.5)

    # эффекты
    for a, b in tl["risers"]:
        T.add("fx", a, riser(b - a), 0.35)
    for t in tl["impacts"]:
        T.add("fx", t, boom(big=1.2 if t == S["end"] else 1.0), 0.8)
    for t in tl["whooshes"]:
        T.add("fx", t - 0.25, whoosh(), 0.3, pan=-0.2)
    t = tl["ticks_from"]
    while t < tl["ticks_to"] - 1e-6:
        T.add("fx", t, tick(), 0.25, pan=0.15)
        t += beat
    for t in tl["blips"]:
        T.add("fx", t, blip(), 0.22)
    for _, t in tl["skin_show"]:  # смена облика — «вжух» вверх
        T.add("fx", t, blip(660, 1760, 0.25), 0.2)

    # голос: точно по сценарию; музыку под ним приглушаем
    lines = json.loads((ROOT / "build" / "voice" / "lines.json").read_text(encoding="utf-8"))
    duck = np.ones(T.n)
    for v in tl["voice"]:
        audio, rate = sf.read(ROOT / "build" / "voice" / f"{v['id']}.wav", dtype="float32")
        audio = soxr.resample(audio, rate, SR)
        T.add("voice", v["t"], audio, 1.0)
        a, b = int((v["t"] - 0.05) * SR), int((v["t"] + lines[v["id"]]["duration"] + 0.25) * SR)
        duck[max(a, 0): b] = 0.45
    duck = lowpass_fast(duck, 6)  # плавно, без щелчков

    music = reverb(T.bus["music"], 2.2, 0.35)
    drums = reverb(T.bus["drums"], 0.8, 0.12)
    fx = reverb(T.bus["fx"], 1.8, 0.3)
    voice = reverb(T.bus["voice"], 1.2, 0.12)
    mix = (music * 0.7 + drums * 0.8) * duck[:, None] + fx * 0.8 + voice * 1.25

    # затухание в конце, мягкое ограничение, нормализация до −1 дБ
    f0, f1 = tl["fade_out"]
    t = np.arange(T.n) / SR
    mix *= np.clip((f1 - t) / (f1 - f0), 0, 1)[:, None] ** 1.5
    mix = np.tanh(mix * 1.2) / np.tanh(1.2)
    mix *= 10 ** (-1 / 20) / np.max(np.abs(mix))
    out = ROOT / "build" / "soundtrack.wav"
    sf.write(out, mix.astype(np.float32), SR)
    print(f"{out}: {T.n / SR:.1f} с")


if __name__ == "__main__":
    main()
