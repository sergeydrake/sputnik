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
        import torch
        import torchaudio.compliance.kaldi as kaldi

        wav = torch.from_numpy(np.ascontiguousarray(audio, dtype=np.float32)).unsqueeze(0)
        feat = kaldi.fbank(wav, num_mel_bins=80, dither=0, sample_frequency=rate)
        feat = feat - feat.mean(dim=0, keepdim=True)
        with self._lock:
            vec = self._session.run(None, {self._input: feat.unsqueeze(0).numpy()})[0].flatten()
        return vec / (np.linalg.norm(vec) + 1e-9)

    def similarity(self, audio: np.ndarray, rate: int = 16000) -> float | None:
        """Похожесть на владельца от −1 до 1; None — образца нет или фраза слишком короткая."""
        if self.owner is None or len(audio) < MIN_SPEECH_S * rate:
            return None
        return float(np.dot(self.embed(audio, rate), self.owner))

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
        self.owner = mean
        return self.meta

    def forget(self):
        PRINT_FILE.unlink(missing_ok=True)
        META_FILE.unlink(missing_ok=True)
        self.owner, self.meta = None, {}
