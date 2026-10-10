"""Движение губ по звуку синтезированной речи: открытость рта и форма гласной на каждый кадр.

Без распознавания фонем: громкость кадра задаёт, насколько открыт рот, а распределение энергии по
частотам — форму губ. У «о/у» почти нет энергии выше килогерца, у «и» она собрана ниже 500 Гц
и выше 1,8 кГц, у «а» сильна полоса 0,5–1,8 кГц.
"""

import numpy as np

FPS = 60


def mouth_frames(audio: np.ndarray, rate: int, fps: int = FPS) -> list[list[float]]:
    """[[open, round, wide], …] по кадру на 1/fps секунды; значения 0…1, округлены до сотых."""
    hop = rate // fps
    n = len(audio) // hop
    if n == 0:
        return []
    win = hop * 2
    padded = np.pad(audio.astype(np.float32), (0, win))
    frames = np.lib.stride_tricks.sliding_window_view(padded, win)[::hop][:n] * np.hanning(win)
    spec = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    freqs = np.fft.rfftfreq(win, 1 / rate)

    def band(lo, hi):
        return spec[:, (freqs >= lo) & (freqs < hi)].sum(axis=1)

    low, f1, mid, high = band(150, 500), band(500, 1000), band(1000, 1800), band(1800, 4000)
    total = low + f1 + mid + high + 1e-9
    low, f1, mid, high = low / total, f1 / total, mid / total, high / total

    rms = np.sqrt((frames ** 2).mean(axis=1))
    level = 20 * np.log10(rms + 1e-6)
    ref = np.percentile(level, 95)  # громкость фразы, относительно неё — открытость рта
    voiced = np.clip((level - (ref - 30)) / 30, 0, 1) ** 1.4
    # Коэффициенты подобраны на протяжных гласных Piper: открытость «а» 0,78, «о» 0,63, «э» 0,51, «у» 0,46, «и» 0,3;
    # округлость «о» 0,54, «у» 0,78; ширина «и» 0,95, остальных — не больше 0,15.
    open_ = voiced * np.clip(0.35 + f1 * 0.6 + mid * 1.5 - low * 0.3, 0.3, 1)
    round_ = voiced * np.clip(1 - (mid + 2.5 * high) / 0.15, 0, 1)
    wide = voiced * np.clip(high * 6 + np.maximum(low - 0.5, 0) * 1.5 + mid * 0.5 - f1 * 0.8, 0, 1)
    out = np.stack([open_, round_, wide], axis=1)
    return np.round(out, 2).tolist()
