"""Микрофон и динамик.

На Linux с PipeWire — утилиты pw-record / pw-play и подавление эха PipeWire (без PortAudio и sudo).
На Windows и macOS (и на Linux при SPUTNIK_AUDIO=portaudio) — PortAudio через sounddevice; подавления эха
там пока нет, поэтому Спутник не слушает, пока говорит, а перебивают его кнопкой или Esc.
"""

import ctypes
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

PIPEWIRE = (os.environ.get("SPUTNIK_AUDIO", "pipewire" if sys.platform == "linux" else "portaudio") == "pipewire"
            and shutil.which("pw-record") is not None)

EC_CONF = Path(__file__).resolve().parent / "audio_conf" / "echo-cancel.conf"
EC_SOURCE, EC_SINK = "sputnik_ec_source", "sputnik_ec_sink"


def _die_with_parent():
    """Дочерний процесс получит SIGTERM, если Спутник завершится (даже аварийно)."""
    ctypes.CDLL("libc.so.6").prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG


def _node_exists(name: str) -> bool:
    out = subprocess.run(["pw-cli", "ls", "Node"], capture_output=True, text=True, timeout=5).stdout
    return f'node.name = "{name}"' in out


class EchoCancel:
    """Подавление эха PipeWire (WebRTC) на время работы Спутника: отдельный процесс pipewire -c
    audio_conf/echo-cancel.conf. Спутник играет в EC_SINK и слушает EC_SOURCE, поэтому свой голос
    в микрофоне почти не слышит и его можно перебивать. Системные устройства по умолчанию не меняются."""

    def __init__(self):
        self._proc: subprocess.Popen | None = None
        self.active = False

    def start(self, wait_s: float = 5.0) -> bool:
        if not PIPEWIRE or not shutil.which("pipewire"):
            return False
        if _node_exists(EC_SOURCE):  # остался от предыдущего запуска или запущен вручную
            self.active = True
            return True
        self._proc = subprocess.Popen(["pipewire", "-c", str(EC_CONF)], stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, preexec_fn=_die_with_parent)
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                break
            if _node_exists(EC_SOURCE) and _node_exists(EC_SINK):
                self.active = True
                return True
            time.sleep(0.2)
        self.stop()
        return False

    def stop(self):
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
        self._proc, self.active = None, False


class PwMicrophone:
    """Непрерывно читает микрофон в фоновом потоке: моно, `rate` Гц, блоками по `chunk` сэмплов."""

    def __init__(self, rate: int = 16000, chunk: int = 512, target: str | None = None):
        self.rate = rate
        self.chunk = chunk
        self._queue: queue.Queue[np.ndarray | None] = queue.Queue()
        self._proc = subprocess.Popen(
            ["pw-record", "--rate", str(rate), "--channels", "1", "--format", "s16"]
            + (["--target", target] if target else []) + ["-"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        nbytes = self.chunk * 2
        while True:
            buf = self._proc.stdout.read(nbytes)
            if len(buf) < nbytes:
                self._queue.put(None)
                return
            self._queue.put(np.frombuffer(buf, dtype=np.int16).astype(np.float32) / 32768.0)

    def read(self) -> np.ndarray:
        """Следующий блок как float32 в диапазоне [-1, 1]."""
        chunk = self._queue.get()
        if chunk is None:
            raise RuntimeError("pw-record завершился — проверьте микрофон")
        return chunk

    def lag(self) -> float:
        """Сколько секунд записанного звука ещё не прочитано: на столько слушатель отстаёт от микрофона."""
        return self._queue.qsize() * self.chunk / self.rate

    def clear(self):
        """Выбросить всё, что накопилось (например, эхо собственного ответа)."""
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                return

    def close(self):
        self._proc.terminate()


class PwSpeaker:
    """Проигрывает float32-аудио. Воспроизведение можно прервать из другого потока."""

    def __init__(self, target: str | None = None):
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._target = target
        self.stopped = False

    def play(self, audio: np.ndarray, rate: int):
        pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16).tobytes()
        with self._lock:
            if self.stopped:
                return
            self._proc = subprocess.Popen(
                ["pw-play", "--rate", str(rate), "--channels", "1", "--format", "s16"]
                + (["--target", self._target] if self._target else []) + ["-"],
                stdin=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        try:
            self._proc.stdin.write(pcm)
            self._proc.stdin.close()
        except BrokenPipeError:
            pass
        self._proc.wait()

    def cut(self):
        """Оборвать то, что играет сейчас; следующие фразы играть можно."""
        with self._lock:
            if self._proc and self._proc.poll() is None:
                self._proc.kill()

    def stop(self):
        with self._lock:
            self.stopped = True
            if self._proc and self._proc.poll() is None:
                self._proc.kill()

    def reset(self):
        self.stopped = False


class SdMicrophone:
    """То же, что PwMicrophone, через PortAudio. Устройство пишет на своей частоте — пересчитываем в `rate`."""

    def __init__(self, rate: int = 16000, chunk: int = 512, target: str | None = None):
        import sounddevice as sd
        import soxr

        self.rate = rate
        self.chunk = chunk
        self._queue: queue.Queue[np.ndarray] = queue.Queue()
        self._buf = np.zeros(0, dtype=np.float32)
        try:
            dev_rate = int(sd.query_devices(kind="input")["default_samplerate"])
        except (sd.PortAudioError, ValueError) as e:
            raise RuntimeError(f"микрофон не найден: {e}") from e
        self._resample = None if dev_rate == rate else soxr.ResampleStream(dev_rate, rate, 1, dtype="float32")
        self._stream = sd.InputStream(samplerate=dev_rate, channels=1, dtype="float32", callback=self._callback)
        self._stream.start()

    def _callback(self, indata, frames, time_info, status):
        x = indata[:, 0].copy()
        if self._resample:
            x = self._resample.resample_chunk(x)
        buf = np.concatenate([self._buf, x])
        n = len(buf) // self.chunk * self.chunk
        for i in range(0, n, self.chunk):
            self._queue.put(buf[i:i + self.chunk])
        self._buf = buf[n:]

    def read(self) -> np.ndarray:
        try:
            return self._queue.get(timeout=5)
        except queue.Empty:
            raise RuntimeError("микрофон молчит — проверьте, что он подключён и разрешён") from None

    def lag(self) -> float:
        return self._queue.qsize() * self.chunk / self.rate

    def clear(self):
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                return

    def close(self):
        self._stream.close()


class SdSpeaker:
    """То же, что PwSpeaker, через PortAudio: каждая фраза — свой поток вывода на частоте устройства."""

    def __init__(self, target: str | None = None):
        self._lock = threading.Lock()
        self._stream = None
        self.stopped = False

    def play(self, audio: np.ndarray, rate: int):
        import sounddevice as sd
        import soxr

        dev_rate = int(sd.query_devices(kind="output")["default_samplerate"])
        data = np.clip(audio, -1.0, 1.0).astype(np.float32)
        if rate != dev_rate:
            data = soxr.resample(data, rate, dev_rate).astype(np.float32)
        pos, done = 0, threading.Event()

        def callback(outdata, frames, time_info, status):
            nonlocal pos
            n = min(frames, len(data) - pos)
            outdata[:n, 0] = data[pos:pos + n]
            outdata[n:] = 0
            pos += n
            if n < frames:
                raise sd.CallbackStop

        with self._lock:
            if self.stopped:
                return
            self._stream = sd.OutputStream(samplerate=dev_rate, channels=1, dtype="float32", callback=callback,
                                           finished_callback=done.set)
            self._stream.start()
        # устройство пропало посреди фразы (сняли наушники) — callback больше не придёт
        if not done.wait(len(data) / dev_rate + 5):
            self._stream.abort()
        with self._lock:
            self._stream.close()
            self._stream = None

    def cut(self):
        with self._lock:
            if self._stream is not None:
                self._stream.abort()

    def stop(self):
        with self._lock:
            self.stopped = True
            if self._stream is not None:
                self._stream.abort()

    def reset(self):
        self.stopped = False


Microphone = PwMicrophone if PIPEWIRE else SdMicrophone
Speaker = PwSpeaker if PIPEWIRE else SdSpeaker


def alarm_sound() -> tuple[np.ndarray, int]:
    """Сигнал таймера: звук системы (config.ALARM_SOUND), а если его нет — три мягких «динь»."""
    from . import config

    if config.ALARM_SOUND and Path(config.ALARM_SOUND).exists():
        try:
            import soundfile as sf

            audio, rate = sf.read(config.ALARM_SOUND, dtype="float32", always_2d=True)
            return audio.mean(axis=1), rate
        except Exception:
            pass
    rate = 24000
    t = np.arange(int(0.45 * rate)) / rate
    ding = (np.sin(2 * np.pi * 880 * t) + 0.4 * np.sin(2 * np.pi * 1760 * t)) * np.exp(-t * 7) * 0.35
    gap = np.zeros(int(0.12 * rate))
    return np.concatenate([ding, gap, ding, gap, ding]).astype(np.float32), rate
