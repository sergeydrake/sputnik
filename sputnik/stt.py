"""Распознавание речи (GigaAM v3) и нарезка микрофонного потока на фразы (Silero VAD)."""

import time

import numpy as np
import onnx_asr
import torch
from silero_vad import load_silero_vad

from . import config
from .audio import Microphone


class Recognizer:
    def __init__(self):
        self._model = onnx_asr.load_model(config.STT_MODEL)
        self._model.recognize(np.zeros(config.MIC_RATE, dtype=np.float32), sample_rate=config.MIC_RATE)  # прогрев

    def __call__(self, audio: np.ndarray, rate: int = config.MIC_RATE) -> str:
        return self._model.recognize(audio, sample_rate=rate).strip()


class PhraseListener:
    """Ждёт начала речи и возвращает фразу целиком, когда человек замолчал."""

    PREROLL_CHUNKS = 10  # ~320 мс до срабатывания VAD, чтобы не съесть начало слова
    CONFIRM_CHUNKS, CONFIRM_NEED = 25, 8  # перебивание: ~0,25 с речи за ~0,8 с (паузы внутри можно)
    KEEP_PAUSE_CHUNKS = 12  # ~380 мс — столько тишины оставляем от долгой паузы внутри фразы

    def __init__(self, mic: Microphone):
        self.mic = mic
        self._vad = load_silero_vad()
        self._chunk_ms = mic.chunk * 1000 / mic.rate

    def _confirm(self, first: np.ndarray) -> tuple[bool, np.ndarray]:
        """Речь устойчива: в ближайшие CONFIRM_CHUNKS кусков речь не меньше чем в CONFIRM_NEED."""
        chunks, speech = [first], 1
        while len(chunks) < self.CONFIRM_CHUNKS:
            chunks.append(self.mic.read())
            speech += self._prob(chunks[-1]) >= config.VAD_THRESHOLD - 0.15
            if speech >= self.CONFIRM_NEED:
                return True, np.concatenate(chunks)
        return False, np.concatenate(chunks)

    def _prob(self, chunk: np.ndarray) -> float:
        return self._vad(torch.from_numpy(chunk), self.mic.rate).item()

    def listen(self, timeout: float | None = None, on_speech=None, is_complete=None,
               strict=None, accept=None) -> np.ndarray | None:
        """Фраза как float32-массив, либо None, если за `timeout` секунд никто не заговорил.
        on_speech вызывается, когда человек начал говорить. is_complete(audio) -> bool проверяет фразу
        после паузы SILENCE_END_MS: если она оборвана на полуслове («и…», «напомни мне…»), ждём ещё
        до SILENCE_EXTRA_MS тишины. strict() -> bool: если в момент начала речи вернёт True (Спутник
        сам говорит), речь засчитывается, только если звучит устойчиво — кашель и «угу» не перебивают,
        и если accept(audio) не отверг её (например, это эхо собственного голоса Спутника)."""
        self._vad.reset_states()
        preroll: list[np.ndarray] = []
        start = time.monotonic()
        while True:
            chunk = self.mic.read()
            if self._prob(chunk) >= config.VAD_THRESHOLD:
                if not (strict and strict()):
                    break
                confirmed, chunk = self._confirm(chunk)
                if confirmed and (accept is None or accept(np.concatenate(preroll + [chunk]))):
                    break
                preroll = []  # не подтвердилось — шум; проверенный отрезок остаётся в chunk как предзапись
            preroll = (preroll + [chunk])[-self.PREROLL_CHUNKS:]
            if timeout is not None and time.monotonic() - start > timeout:
                return None

        if on_speech:
            on_speech()
        frames = preroll + [chunk]
        silence_ms = 0.0
        limit = config.SILENCE_END_MS
        checked = False  # проверяем на каждую паузу один раз: новая речь снова разрешает проверку
        max_chunks = config.MAX_PHRASE_S * 1000 / self._chunk_ms
        while len(frames) < max_chunks:
            if silence_ms >= limit:
                if checked or is_complete is None or is_complete(np.concatenate(frames)):
                    break
                checked, limit = True, config.SILENCE_EXTRA_MS
            chunk = self.mic.read()
            frames.append(chunk)
            if self._prob(chunk) >= config.VAD_THRESHOLD - 0.15:
                # Долгую паузу внутри фразы сжимаем: на секундах тишины распознавание теряет слова
                silent = int(silence_ms / self._chunk_ms)
                if silent > self.KEEP_PAUSE_CHUNKS:
                    del frames[-1 - silent:-1 - self.KEEP_PAUSE_CHUNKS]  # конец паузы — с началом слова
                silence_ms, limit, checked = 0.0, config.SILENCE_END_MS, False
            else:
                silence_ms += self._chunk_ms
        return np.concatenate(frames)
