"""Реплики Спутника для ролика: звук (promo/build/voice/<id>.wav) и движения губ (lines.json)."""

import json
from pathlib import Path

import numpy as np
import soundfile as sf

from sputnik import config
from sputnik.lipsync import FPS, mouth_frames

LINES = {
    "hello": "Добрый вечер, сэр. Я — Спутник.",
    "home": "Я живу на вашем компьютере.",
    "hear": "Слышу.",
    "remember": "Помню.",
    "do": "Делаю.",
    "find": "Ищу.",
    "skins": "Выбирайте, каким меня видеть.",
    "yours": "Ваши слова остаются у вас.",
    "bye": "Обращайтесь, сэр.",
}

OUT = Path(__file__).resolve().parent / "build" / "voice"


def trim_silence(audio: np.ndarray, rate: int, floor: float = 0.01, pad_s: float = 0.04) -> np.ndarray:
    """Убрать тишину и щелчки по краям: реплика должна начинаться точно в свою долю такта.
    Громкость меряем окнами по 10 мс, чтобы одиночный щелчок в начале не считался речью."""
    win = rate // 100
    n = len(audio) // win
    rms = np.sqrt((audio[: n * win].reshape(n, win) ** 2).mean(axis=1))
    loud = np.flatnonzero(rms > floor)
    # первое окно, после которого громко держится хотя бы 50 мс
    start = next((i for i in loud if (rms[i:i + 5] > floor).all()), loud[0] if len(loud) else 0)
    end = loud[-1] + 1 if len(loud) else n
    pad = int(rate * pad_s)
    return audio[max(start * win - pad, 0): end * win + pad]


def main():
    from sputnik.tts import Voice

    config.TTS_ENGINE = "clone"
    voice = Voice()
    OUT.mkdir(parents=True, exist_ok=True)
    meta_file = OUT / "lines.json"
    meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.exists() else {}
    for key, text in LINES.items():
        if key in meta and meta[key]["text"] == text and (OUT / f"{key}.wav").exists():
            continue  # уже озвучено — не тратим время и видеопамять
        audio = trim_silence(voice.synth(text).astype(np.float32), voice.rate)
        sf.write(OUT / f"{key}.wav", audio, voice.rate)
        meta[key] = {"text": text, "duration": round(len(audio) / voice.rate, 3), "fps": FPS,
                     "frames": mouth_frames(audio, voice.rate)}
        print(f"{key}: {meta[key]['duration']} с — {text}")
    meta = {k: meta[k] for k in LINES if k in meta}
    meta_file.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
