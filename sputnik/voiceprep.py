"""Подготовка образца голоса для клонирования.

    uv run sputnik-voice путь/к/записи.wav --start 12.5 --end 24 [--name jarvis]

Вырезает фрагмент, приводит к моно 24 кГц, нормализует громкость и расшифровывает
текст через GigaAM. Результат: voices/<name>.wav и voices/<name>.txt (текст можно поправить руками).
"""

import argparse
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

VOICES_DIR = Path(__file__).resolve().parent.parent / "voices"
RATE = 24000


def load_audio(path: str) -> tuple[np.ndarray, int]:
    """Моно float32. wav/flac/ogg/mp3 читает soundfile, остальное (m4a, webm, mp4) — PyAV."""
    try:
        audio, rate = sf.read(path, dtype="float32", always_2d=True)
        return audio.mean(axis=1), rate
    except sf.LibsndfileError:
        import av

        with av.open(path) as container:
            stream = container.streams.audio[0]
            resampler = av.AudioResampler(format="flt", layout="mono")
            frames = [f.to_ndarray().reshape(-1)
                      for frame in container.decode(stream) for f in resampler.resample(frame)]
            return np.concatenate(frames), stream.rate


def main():
    p = argparse.ArgumentParser(description="Подготовить образец голоса для клонирования")
    p.add_argument("audio", help="исходная запись (wav, mp3, ogg, m4a, webm, mp4…)")
    p.add_argument("--start", type=float, default=0.0, help="начало фрагмента, секунды")
    p.add_argument("--end", type=float, help="конец фрагмента, секунды")
    p.add_argument("--name", default="jarvis", help="имя голоса")
    args = p.parse_args()

    audio, rate = load_audio(args.audio)
    audio = audio[int(args.start * rate) : int(args.end * rate) if args.end else None]
    audio = soxr.resample(audio, rate, RATE)
    audio = audio / max(np.abs(audio).max(), 1e-6) * 0.9
    seconds = len(audio) / RATE
    if not 3 <= seconds <= 30:
        print(f"Внимание: длина образца {seconds:.1f} с, лучше всего 5–15 секунд чистой речи.")

    from .stt import Recognizer

    text = Recognizer()(soxr.resample(audio, RATE, 16000), 16000)

    VOICES_DIR.mkdir(exist_ok=True)
    wav, txt = VOICES_DIR / f"{args.name}.wav", VOICES_DIR / f"{args.name}.txt"
    sf.write(wav, audio, RATE)
    txt.write_text(text + "\n", encoding="utf-8")
    print(f"Образец: {wav} ({seconds:.1f} с)\nТекст:   {text}\n"
          f"Проверьте текст в {txt} — он должен в точности совпадать с тем, что звучит.")


if __name__ == "__main__":
    main()
