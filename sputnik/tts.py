"""Синтез речи: локальный клон CosyVoice 3, Piper (локально, ONNX) или ElevenLabs (облако)."""

import hashlib
import os
import re
import threading
from pathlib import Path

import numpy as np
from num2words import num2words

from . import config

VOICES_DIR = config.ROOT / "voices"

# Синтезаторы читают только кириллицу, цифры и базовую пунктуацию — остальное убираем.
# CosyVoice и ElevenLabs вдобавок сами произносят английские слова — для них латиницу оставляем.
_MARKDOWN = re.compile(r"[*_`#>\[\]|~]")
# Знак ударения U+0301 после гласной («Васили́са») оставляем: клон и Piper ставят ударение по нему
# (проверено на именах 2026-11-14) — так родитель подсказывает, как произносить имя ребёнка.
_UNSUPPORTED = re.compile(r"[^0-9а-яА-ЯёЁ\u0301\s.,!?…:;\-—()+%\"«»']")
_UNSUPPORTED_LATIN = re.compile(r"[^0-9a-zA-Zа-яА-ЯёЁ\u0301\s.,!?…:;\-—()+%\"«»']")
# Сокращения из ответов инструментов (погода, курсы), которые синтезатор прочитал бы буквами:
# после числа — в нужной форме («три метра в секунду»), без числа — во множественном.
_UNITS = [
    (r"°\s*[CС]?", ("градус", "градуса", "градусов")),
    (r"м/с\b", ("метр в секунду", "метра в секунду", "метров в секунду")),
    (r"км/ч\b", ("километр в час", "километра в час", "километров в час")),
    (r"%", ("процент", "процента", "процентов")),
    (r"руб\.", ("рубль", "рубля", "рублей")),
    (r"коп\.", ("копейка", "копейки", "копеек")),
]
_NUMBER = r"(?<![A-Za-z\d])\d+(?:[.,]\d+)?"


def _expand_units(text: str) -> str:
    from .llm import _plural

    for unit, forms in _UNITS:
        def with_number(m: re.Match) -> str:
            number = m.group(1)
            # Дробное число — родительный падеж единственного числа: «два и пять десятых градуса».
            form = forms[1] if re.search(r"[.,]", number) else _plural(int(number), *forms)
            return f"{number} {form}"
        text = re.sub(rf"({_NUMBER})\s*{unit}", with_number, text)
        text = re.sub(rf"\s*{unit}", " " + forms[2], text)
    return text


def clean(text: str, latin: bool = False) -> str:
    text = _MARKDOWN.sub("", text)
    text = _expand_units(text)
    text = (_UNSUPPORTED_LATIN if latin else _UNSUPPORTED).sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def numbers_to_words(text: str) -> str:
    """«85,42» → «восемьдесят пять целых сорок две сотых», «2027» → «две тысячи двадцать семь»."""
    def words(m: re.Match) -> str:
        number = m.group().replace(",", ".")
        return num2words(float(number) if "." in number else int(number), lang="ru")

    def clock(m: re.Match) -> str:  # «19:00» → «девятнадцать ноль-ноль», «7:05» → «семь ноль пять»
        h, mm = int(m.group(1)), int(m.group(2))
        if mm == 0:
            return f"{num2words(h, lang='ru')} ноль-ноль"
        return f"{num2words(h, lang='ru')} {'ноль ' if mm < 10 else ''}{num2words(mm, lang='ru')}"

    text = re.sub(r"(?<![\w:])([01]?\d|2[0-3]):([0-5]\d)(?![\w:])", clock, text)
    # «-5» после пробела или в начале — минус, а не дефис: иначе клон произносит просто «пять»
    text = re.sub(r"(?<![\w\d])[-−–](?=\d)", "минус ", text)
    return re.sub(_NUMBER, words, text)  # цифры внутри названий («CosyVoice3») не трогаем


class _Piper:
    def __init__(self):
        from huggingface_hub import hf_hub_download
        from piper import PiperVoice, SynthesisConfig

        name = f"ru_RU-{config.PIPER_VOICE}-medium"
        folder = f"ru/ru_RU/{config.PIPER_VOICE}/medium"
        model = hf_hub_download("rhasspy/piper-voices", f"{folder}/{name}.onnx")
        hf_hub_download("rhasspy/piper-voices", f"{folder}/{name}.onnx.json")
        self._voice = PiperVoice.load(model)
        self._syn = SynthesisConfig(length_scale=config.PIPER_LENGTH_SCALE)
        self.rate = self._voice.config.sample_rate

    def __call__(self, text: str) -> np.ndarray:
        pcm = b"".join(c.audio_int16_bytes for c in self._voice.synthesize(text, syn_config=self._syn))
        return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0


class _CosyClone:
    """Клон голоса CosyVoice 3 по образцу voices/<имя>.wav + .txt (готовится командой sputnik-voice).

    Код CosyVoice лежит в third_party/cosyvoice (с правками под свежие torch/transformers),
    веса — в config.CLONE_MODEL.
    """

    def __init__(self):
        import logging
        import sys
        import warnings

        wav, txt = VOICES_DIR / f"{config.CLONE_VOICE}.wav", VOICES_DIR / f"{config.CLONE_VOICE}.txt"
        if not wav.exists():
            raise FileNotFoundError(f"нет образца голоса {wav} — подготовьте его командой sputnik-voice")

        sys.path.insert(0, str(config.ROOT / "third_party" / "cosyvoice"))
        warnings.filterwarnings("ignore", category=FutureWarning)  # torch.cuda.amp.autocast в коде CosyVoice
        # Токенизатор образца просит CUDA у onnxruntime, а у нас CPU-сборка; он нужен только при запуске.
        warnings.filterwarnings("ignore", message="Specified provider 'CUDAExecutionProvider'")
        import cosyvoice.cli.cosyvoice as cosyvoice_cli
        from transformers.utils import logging as hf_logging

        logging.getLogger().setLevel(logging.WARNING)  # CosyVoice при импорте включает DEBUG для всех логов
        hf_logging.disable_progress_bar()
        cosyvoice_cli.tqdm = lambda items, **_: items  # прогресс-бар на каждую фразу
        CosyVoice3 = cosyvoice_cli.CosyVoice3

        # fp16: языковая модель и flow в половинной точности (правка в third_party/.../cli/model.py) —
        # 1,8 ГБ вместо 3,5, иначе вместе с T-lite не помещаемся в 8 ГБ. Вокодер остаётся в fp32.
        self._model = CosyVoice3(config.CLONE_MODEL, fp16=True)
        # Служебная фраза до <|endofprompt|> — так модель обучали; после неё — расшифровка образца.
        prompt = "You are a helpful assistant.<|endofprompt|>" + txt.read_text(encoding="utf-8").strip()
        self._model.add_zero_shot_spk(prompt, str(wav), "voice")
        self.rate = self._model.sample_rate
        self("Все системы готовы к работе.")  # прогрев

    def __call__(self, text: str) -> np.ndarray:
        # Встроенная нормализация CosyVoice английская (цифры читает как «five»), поэтому отключаем её
        # и сами переводим числа в слова.
        text = numbers_to_words(text)
        parts = [out["tts_speech"][0].numpy() for out in self._model.inference_zero_shot(
            text, "", "", zero_shot_spk_id="voice", stream=False, text_frontend=False)]
        return _trim(np.concatenate(parts).astype(np.float32), self.rate)


class _ElevenLabs:
    """Облачный синтез ElevenLabs. Ключ: $ELEVENLABS_API_KEY или ~/.config/elevenlabs/api_key."""

    def __init__(self):
        import httpx

        key = os.environ.get("ELEVENLABS_API_KEY")
        key_file = Path.home() / ".config/elevenlabs/api_key"
        if not key and key_file.exists():
            key = key_file.read_text().strip()
        if not key:
            raise RuntimeError(f"нет ключа ElevenLabs: задайте ELEVENLABS_API_KEY или положите его в {key_file}")
        self.rate = 24000
        self._client = httpx.Client(
            base_url="https://api.elevenlabs.io", headers={"xi-api-key": key}, timeout=httpx.Timeout(15, connect=5)
        )

    def __call__(self, text: str) -> np.ndarray:
        resp = self._client.post(
            f"/v1/text-to-speech/{config.ELEVEN_VOICE}/stream",
            params={"output_format": f"pcm_{self.rate}"},
            json={
                "text": text,
                "model_id": config.ELEVEN_MODEL,
                "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
                # Явный язык понимают только модели v2.5; без него английский голос может «съехать» в акцент.
                **({"language_code": "ru"} if config.ELEVEN_MODEL.endswith("v2_5") else {}),
            },
        )
        if resp.status_code != 200:
            raise RuntimeError(f"ElevenLabs {resp.status_code}: {resp.text[:200]}")
        return np.frombuffer(resp.content, dtype=np.int16).astype(np.float32) / 32768.0


def _trim(audio: np.ndarray, rate: int, threshold: float = 0.02, pad_s: float = 0.08) -> np.ndarray:
    """Срезать тишину и шум по краям: клон иногда дописывает хвосты в секунду-другую."""
    win = int(rate * 0.02)
    n = len(audio) // win
    if n == 0:
        return audio
    rms = np.sqrt((audio[: n * win].reshape(n, win) ** 2).mean(axis=1))
    loud = np.flatnonzero(rms > threshold * rms.max())
    if not len(loud):
        return audio
    pad = int(rate * pad_s)
    return audio[max(loud[0] * win - pad, 0) : min((loud[-1] + 1) * win + pad, len(audio))]


class Voice:
    def __init__(self):
        engines = {"eleven": _ElevenLabs, "piper": _Piper, "clone": _CosyClone}
        self._engine = engines[config.TTS_ENGINE]()
        self.rate = self._engine.rate
        # Облачному голосу нужен запасной локальный: без интернета Спутник не должен замолкать.
        self._fallback = _Piper() if config.TTS_ENGINE == "eleven" else None
        # Медленные голоса (облако, клон) кешируют короткие частые фразы вроде «Слушаю вас, сэр.».
        self._cache = None
        if config.TTS_ENGINE == "eleven":
            self._cache = VOICES_DIR / "cache" / f"eleven-{config.ELEVEN_VOICE}-{config.ELEVEN_MODEL}"
        elif config.TTS_ENGINE == "clone":
            sample = VOICES_DIR / f"{config.CLONE_VOICE}.wav"
            tag = hashlib.sha1(sample.read_bytes() + config.CLONE_MODEL.encode()).hexdigest()[:12]
            self._cache = VOICES_DIR / "cache" / f"clone-{config.CLONE_VOICE}-{tag}"
        # Клон синтезирует фразу целиком (~0,4 от её длительности): длинную фразу режем на куски,
        # чтобы первый звук появился быстрее, а следующий кусок готовился, пока играет текущий.
        # Совсем короткие куски клон произносит хуже — их склеиваем с соседними.
        # Синтез по одному: фразы урока готовятся заранее, пока Спутник может отвечать в разговоре.
        self._lock = threading.Lock()
        clone = config.TTS_ENGINE == "clone"
        self.max_chunk = 60 if clone else 0
        self.min_chunk = 15 if clone else 0

    def chunks(self, sentence: str, first: bool = False) -> list[str]:
        """Куски для синтеза. У первого куска ответа лимит вдвое меньше — от него зависит, как быстро
        Спутник начнёт говорить."""
        limit = self.max_chunk // 2 if first else self.max_chunk
        if not limit or len(sentence) <= limit:
            return [sentence]
        parts = [p for p in re.split(r"(?<=[,;:—])\s+", sentence) if p.strip()]
        merged: list[str] = []
        for part in parts:
            if merged and (len(merged[-1]) < self.min_chunk or len(merged[-1]) + len(part) < limit):
                merged[-1] += " " + part
            else:
                merged.append(part)
        return merged

    def _cached_path(self, text: str) -> Path | None:
        text = clean(text, latin=config.TTS_ENGINE in ("clone", "eleven"))
        return self._cache / f"{hashlib.sha1(text.encode()).hexdigest()}.npy" if self._cache else None

    def cached(self, text: str) -> bool:
        """Фраза уже озвучена и лежит в кеше (у Piper кеша нет — он и так говорит сразу)."""
        path = self._cached_path(text)
        return path is None or path.exists()

    def synth(self, text: str, keep: bool = False, fresh: bool = False) -> np.ndarray | None:
        """keep — сохранить в кеш фразу любой длины (фразы урока); fresh — озвучить заново, даже если она
        уже есть в кеше (не понравилось ударение или интонация)."""
        text = clean(text, latin=config.TTS_ENGINE in ("clone", "eleven"))
        if not re.search(r"[0-9а-яА-ЯёЁ]", text):
            return None
        if not self._cache:
            with self._lock:
                return self._engine(text)

        cached = self._cache / f"{hashlib.sha1(text.encode()).hexdigest()}.npy"
        if cached.exists() and not fresh:
            return np.load(cached)
        try:
            with self._lock:
                audio = self._engine(text)
        except Exception as e:
            if not self._fallback:
                raise
            from .main import log

            log("система", f"облачный голос недоступен ({e}) — говорю локальным")
            import soxr

            return soxr.resample(self._fallback(text), self._fallback.rate, self.rate).astype(np.float32)
        if len(text) <= 40 or keep:
            cached.parent.mkdir(parents=True, exist_ok=True)
            np.save(cached, audio)
        return audio
