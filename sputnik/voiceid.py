"""Узнавание голоса владельца: отпечаток голоса (вектор CAM++) и сравнение с образцом.

Модель CAM++ (models/cosyvoice3/campplus.onnx) уже есть: CosyVoice берёт ею отпечаток голоса образца.
Работает на процессоре, на фразу уходят сотые доли секунды. Образец владельца — средний отпечаток
нескольких фраз, записанных в настройках окна (data/voiceprint.npy).
"""

import json
import threading
import time
from pathlib import Path

import numpy as np

from . import config

MODEL = Path(config.CLONE_MODEL) / "campplus.onnx"
PRINT_FILE = Path(config.MEMORY_DB).parent / "voiceprint.npy"
META_FILE = PRINT_FILE.with_suffix(".json")  # пороги и дата записи образца
MIN_SPEECH_S = 1.2  # на коротких фразах («да», «стоп», одно слово) отпечаток ненадёжен


def _mel(f):
    return 1127.0 * np.log(1.0 + np.asarray(f, dtype=np.float64) / 700.0)


def fbank(wav: np.ndarray, rate: int = 16000, bins: int = 80) -> np.ndarray:
    """Лог-мел признаки как у Kaldi (torchaudio.compliance.kaldi.fbank с настройками по умолчанию, dither=0):
    кадры 25 мс через 10 мс, без DC, предыскажение 0,97, окно Поуи, БПФ 512, мел-фильтры от 20 Гц."""
    size, shift, n_fft = int(rate * 0.025), int(rate * 0.010), 512
    if len(wav) < size:
        return np.zeros((0, bins), dtype=np.float32)
    count = 1 + (len(wav) - size) // shift
    idx = np.arange(size)[None, :] + shift * np.arange(count)[:, None]
    frames = wav[idx].astype(np.float32)
    frames = frames - frames.mean(axis=1, keepdims=True)
    frames = frames - 0.97 * np.concatenate([frames[:, :1], frames[:, :-1]], axis=1)
    n = np.arange(size)
    window = (0.5 - 0.5 * np.cos(2 * np.pi * n / (size - 1))) ** 0.85
    power = np.abs(np.fft.rfft(frames * window.astype(np.float32), n=n_fft)) ** 2
    # треугольные фильтры в мел-шкале
    lo, hi = _mel(20.0), _mel(rate / 2)
    delta = (hi - lo) / (bins + 1)
    left = lo + np.arange(bins)[:, None] * delta
    center, right = left + delta, left + 2 * delta
    mel = _mel(rate / n_fft * np.arange(n_fft // 2))[None, :]
    banks = np.maximum(0.0, np.minimum((mel - left) / (center - left), (right - mel) / (right - center)))
    banks = np.pad(banks, ((0, 0), (0, 1)))  # последний отсчёт спектра (Найквист) не участвует
    energies = power @ banks.T.astype(np.float32)
    return np.log(np.maximum(energies, np.finfo(np.float32).eps)).astype(np.float32)


class VoiceID:
    def __init__(self):
        import onnxruntime

        opts = onnxruntime.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.log_severity_level = 3
        self._session = onnxruntime.InferenceSession(str(MODEL), sess_options=opts,
                                                     providers=["CPUExecutionProvider"])
        self._input = self._session.get_inputs()[0].name
        self._lock = threading.Lock()
        self._last: tuple = (None, None)  # (фраза, отпечаток): эхо и «кто говорит» берут один отпечаток
        self._own: list[np.ndarray] = []  # отпечатки последних фраз самого Спутника — чтобы узнать его эхо
        self.owner: np.ndarray | None = np.load(PRINT_FILE) if PRINT_FILE.exists() else None
        try:
            self.meta = json.loads(META_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.meta = {}

    @property
    def owner_min(self) -> float:
        return self.meta.get("owner_min", config.VOICE_OWNER_MIN)

    @property
    def guest_max(self) -> float:
        return self.meta.get("guest_max", config.VOICE_GUEST_MAX)

    def classify(self, audio: np.ndarray, rate: int = 16000) -> tuple[str | None, float | None]:
        """("owner" | "guest" | None, похожесть). None — не уверен: фраза короткая или похожесть
        между порогами; тогда решает, с кем сейчас идёт разговор."""
        sim = self.similarity(audio, rate)
        if sim is None:
            return None, None
        if sim >= self.owner_min:
            return "owner", sim
        if sim < self.guest_max:
            return "guest", sim
        return None, sim

    def embed(self, audio: np.ndarray, rate: int = 16000) -> np.ndarray:
        """Отпечаток голоса: единичный вектор (как в CosyVoice: kaldi fbank 80, минус среднее)."""
        feat = fbank(np.asarray(audio, dtype=np.float32), rate)
        feat = feat - feat.mean(axis=0, keepdims=True)
        with self._lock:
            vec = self._session.run(None, {self._input: feat[None]})[0].flatten()
        return vec / (np.linalg.norm(vec) + 1e-9)

    def _print(self, audio: np.ndarray, rate: int) -> np.ndarray:
        if self._last[0] is not audio:
            self._last = (audio, self.embed(audio, rate))
        return self._last[1]

    def similarity(self, audio: np.ndarray, rate: int = 16000) -> float | None:
        """Похожесть на владельца от −1 до 1; None — образца нет или фраза слишком короткая."""
        if self.owner is None or len(audio) < MIN_SPEECH_S * rate:
            return None
        return float(np.dot(self._print(audio, rate), self.owner))

    def learn_own(self, audio: np.ndarray, rate: int):
        """Запомнить голос Спутника по его фразе (средний отпечаток последних 8 фраз)."""
        if len(audio) < MIN_SPEECH_S * rate:
            return
        if rate != 16000:
            import soxr

            audio = soxr.resample(np.asarray(audio, dtype=np.float32), rate, 16000)
        self._own = self._own[-7:] + [self.embed(audio)]

    def own_similarity(self, audio: np.ndarray, rate: int = 16000) -> float | None:
        """Похожесть на голос самого Спутника; None — он ещё ничего не сказал или фраза короткая."""
        if not self._own or len(audio) < MIN_SPEECH_S * rate:
            return None
        own = np.mean(self._own, axis=0)
        return float(np.dot(self._print(audio, rate), own / (np.linalg.norm(own) + 1e-9)))

    def enroll(self, phrases: list[np.ndarray], rate: int = 16000) -> dict:
        """Запомнить голос по нескольким фразам и подобрать порог под этот голос.

        Каждую фразу сравниваем с образцом из остальных. Фразы образца читаются ровно и подряд, поэтому
        похожи друг на друга сильнее, чем обычная речь: у владельца при записи было 0,88–0,89, а в разговоре
        его фразы давали 0,57–0,89. Поэтому порог «точно владелец» — на 0,32 ниже худшей фразы образца
        (в пределах 0,45–0,6), «точно чужой» — ещё на 0,15 ниже.
        """
        vecs = np.stack([self.embed(p, rate) for p in phrases])
        unit = lambda v: v / (np.linalg.norm(v) + 1e-9)  # noqa: E731
        loo = [float(np.dot(vecs[i], unit(np.delete(vecs, i, axis=0).mean(axis=0)))) for i in range(len(vecs))]
        owner_min = float(np.clip(min(loo) - 0.32, 0.45, 0.6))
        mean = unit(vecs.mean(axis=0))
        self.meta = {"owner_min": round(owner_min, 3), "guest_max": round(owner_min - 0.15, 3),
                     "phrases": len(phrases), "scores": [round(x, 3) for x in loo],
                     "date": time.strftime("%Y-%m-%d %H:%M")}
        PRINT_FILE.parent.mkdir(parents=True, exist_ok=True)
        np.save(PRINT_FILE, mean)
        META_FILE.write_text(json.dumps(self.meta, ensure_ascii=False, indent=2), encoding="utf-8")
        config.private(PRINT_FILE)
        self.owner = mean
        return self.meta

    def forget(self):
        PRINT_FILE.unlink(missing_ok=True)
        META_FILE.unlink(missing_ok=True)
        self.owner, self.meta = None, {}
