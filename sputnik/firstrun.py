"""Первый запуск: проверить железо, запустить Ollama и скачать недостающие модели.

Окно показывает прогресс (событие «setup»); в терминале — строками журнала. Всё, что уже скачано,
пропускается, поэтому подготовка идёт заново только для недостающего — например, после смены голоса.

Набор под железо:
  клон голоса (CosyVoice 3) — если установлен torch и есть видеокарта NVIDIA от 8 ГБ; иначе голос Piper. Мозг везде один — T-lite через Ollama.
"""

import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

from . import config

LLM_SOURCE = "hf.co/t-tech/T-lite-it-2.1-GGUF:Q4_K_M"
MODELFILE = config.ROOT / "models" / "tlite.Modelfile"
COSY_REPO = "FunAudioLLM/Fun-CosyVoice3-0.5B-2512"
COSY_FILES = ["flow.pt", "hift.pt", "campplus.onnx", "speech_tokenizer_v3.onnx", "llm.rl.pt"]
COSY_DIRS = ["CosyVoice-BlankEN"]
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


class SetupError(Exception):
    """Подготовка не удалась; текст — понятное пользователю объяснение, что сделать."""


# --- железо ---

def hardware() -> dict:
    hw = {"os": sys.platform, "arch": platform.machine().lower(), "vram_gb": 0.0, "gpu": "", "ram_gb": _ram_gb(),
          "torch": importlib.util.find_spec("torch") is not None}
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW).stdout
        name, mib = out.strip().splitlines()[0].rsplit(",", 1)
        hw["gpu"], hw["vram_gb"] = name.strip(), round(int(mib) / 1024, 1)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        pass
    hw["apple_silicon"] = sys.platform == "darwin" and hw["arch"] == "arm64"
    return hw


def _ram_gb() -> float:
    try:
        if sys.platform == "win32":
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            m = MemoryStatus()
            m.dwLength = ctypes.sizeof(m)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return round(m.ullTotalPhys / 2**30, 1)
        if sys.platform == "darwin":
            return round(int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout) / 2**30, 1)
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
    except (OSError, ValueError, AttributeError):
        return 0.0


def voice_for(hw: dict) -> str:
    """clone — клон голоса, piper — лёгкий голос."""
    # На Apple Silicon клон пока работает только на процессоре — в десятки раз медленнее речи
    # (проверено: 46 с на 3,6 с фразы), поэтому там Piper, пока не перенесём клон на Metal.
    if hw["torch"] and hw["vram_gb"] >= 7.5:
        return "clone"
    return "piper"


def describe(hw: dict) -> str:
    gpu = f"{hw['gpu']} ({hw['vram_gb']:g} ГБ)" if hw["gpu"] else ("Apple Silicon" if hw["apple_silicon"] else "нет")
    return f"{platform.system()} {hw['arch']}, память {hw['ram_gb']:g} ГБ, видеокарта: {gpu}"


# --- что нужно сделать ---

def clone_ready() -> bool:
    folder = Path(config.CLONE_MODEL)
    return all((folder / f).exists() for f in ["flow.pt", "hift.pt", "campplus.onnx", "speech_tokenizer_v3.onnx",
                                                "llm.pt", "cosyvoice3.yaml"]) and (folder / "CosyVoice-BlankEN").is_dir()


def voiceprint_ready() -> bool:
    return (Path(config.CLONE_MODEL) / "campplus.onnx").exists()


def _ollama_up() -> bool:
    try:
        return httpx.get(f"{config.OLLAMA_URL}/api/version", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


def _ollama_models() -> set[str]:
    tags = httpx.get(f"{config.OLLAMA_URL}/api/tags", timeout=10).json().get("models", [])
    return {m["name"].removesuffix(":latest") for m in tags}


def needed(voice: str) -> list[str]:
    """Шаги, которые ещё не сделаны (без сети — только по файлам и ответу Ollama)."""
    steps = []
    if not _ollama_up() or config.LLM_MODEL not in _ollama_models():
        steps.append("brain")
    if voice == "clone" and not clone_ready():
        steps.append("clone")
    if voice != "clone" and not voiceprint_ready():
        steps.append("voiceprint")
    if not _hf_cached("istupakov/gigaam-v3-onnx"):
        steps.append("ears")
    if voice != "clone" and not _hf_cached("rhasspy/piper-voices"):
        steps.append("piper")
    return steps


def _hf_cached(repo: str) -> bool:
    from huggingface_hub.constants import HF_HUB_CACHE

    folder = Path(HF_HUB_CACHE) / f"models--{repo.replace('/', '--')}" / "snapshots"
    return folder.is_dir() and any(folder.iterdir())


# --- выполнение ---

class Progress:
    """Сообщает о ходе подготовки: в окно (ui.emit «setup») и в журнал."""

    def __init__(self, ui, log, steps: list[str]):
        self.ui, self.log, self.steps = ui, log, steps
        self.index, self.title = 0, ""
        self._last = 0.0

    def step(self, name: str, title: str):
        self.index = self.steps.index(name) + 1
        self.title = title
        self.log("система", f"подготовка {self.index}/{len(self.steps)}: {title}")
        self.update(0, 0)

    def update(self, done: int, total: int, detail: str = ""):
        now = time.monotonic()
        if done and total and done < total and now - self._last < 0.4:
            return  # не чаще пары раз в секунду
        self._last = now
        if not detail and total:
            detail = f"{done / 2**30:.1f} из {total / 2**30:.1f} ГБ"
        elif not detail and done:
            detail = f"скачано {done / 2**20:.0f} МБ"
        self.ui.emit("setup", status="progress", step=self.index, steps=len(self.steps), title=self.title,
                     done=done, total=total, detail=detail)


def _dir_size(folder: Path) -> int:
    total = 0
    for root, _, files in os.walk(folder):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def _watch(folder: Path, total: int, progress: Progress, stop: threading.Event):
    """Прогресс скачивания с Hugging Face по росту папки: так видны и обычные загрузки, и загрузки xet."""
    start = _dir_size(folder) if folder.exists() else 0
    while not stop.wait(0.7):
        done = max(0, _dir_size(folder) - start) if folder.exists() else 0
        progress.update(min(done, total) if total else done, total)


def _download_hf(repo: str, folder: Path, progress: Progress, files: list[str] | None = None,
                 patterns: list[str] | None = None, local_dir: Path | None = None) -> list[str]:
    from huggingface_hub import HfApi, hf_hub_download, snapshot_download

    info = HfApi().model_info(repo, files_metadata=True)
    sizes = {s.rfilename: s.size or 0 for s in info.siblings}
    wanted = [f for f in sizes if (files and f in files) or (patterns and any(re.fullmatch(p, f) for p in patterns))]
    if local_dir:  # уже скачанные файлы не считаем
        wanted_left = [f for f in wanted if not (local_dir / f).exists()]
    else:
        wanted_left = wanted
    stop = threading.Event()
    watcher = threading.Thread(target=_watch, args=(folder, sum(sizes[f] for f in wanted_left), progress, stop),
                               daemon=True)
    watcher.start()
    try:
        if local_dir:
            for f in wanted_left:
                hf_hub_download(repo, f, local_dir=local_dir)
        else:
            snapshot_download(repo, allow_patterns=wanted)
    finally:
        stop.set()
        watcher.join()
    return wanted


def start_ollama() -> bool:
    if _ollama_up():
        return True
    mac_apps = [Path("/Applications/Ollama.app"), Path.home() / "Applications" / "Ollama.app"]  # см. installer/macos
    if sys.platform == "darwin" and any(app.exists() for app in mac_apps):
        subprocess.Popen(["open", "-a", next(str(app) for app in mac_apps if app.exists())])
    else:
        exe = shutil.which("ollama")
        if sys.platform == "win32" and not exe:
            candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
            exe = str(candidate) if candidate.exists() else None
        if not exe:
            return False
        subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=NO_WINDOW, start_new_session=sys.platform != "win32")
    for _ in range(40):
        time.sleep(0.5)
        if _ollama_up():
            return True
    return False


def parse_modelfile(text: str) -> dict:
    """FROM, TEMPLATE и PARAMETER из Modelfile → тело запроса /api/create."""
    body: dict = {"parameters": {}}
    body["from"] = re.search(r"^FROM\s+(\S+)", text, re.M).group(1)
    template = re.search(r'^TEMPLATE\s+"""(.*?)"""', text, re.M | re.S)
    if template:
        body["template"] = template.group(1)
    for key, value in re.findall(r"^PARAMETER\s+(\w+)\s+(.+?)\s*$", text, re.M):
        if key == "stop":
            body["parameters"].setdefault("stop", []).append(value)
        else:
            try:
                body["parameters"][key] = int(value)
            except ValueError:
                try:
                    body["parameters"][key] = float(value)
                except ValueError:
                    body["parameters"][key] = value
    return body


def _pull(model: str, progress: Progress):
    with httpx.stream("POST", f"{config.OLLAMA_URL}/api/pull", json={"model": model}, timeout=None) as resp:
        for line in resp.iter_lines():
            if not line:
                continue
            ev = json.loads(line)
            if "error" in ev:
                raise SetupError(f"Ollama не смогла скачать модель: {ev['error']}")
            if ev.get("total"):
                progress.update(ev.get("completed", 0), ev["total"])


def setup_brain(progress: Progress):
    progress.step("brain", "Мозг: языковая модель T-lite (около 5 ГБ)")
    if not start_ollama():
        raise SetupError("Не найдена Ollama — программа, в которой работает мозг Спутника. "
                         "Установите её с сайта ollama.com и запустите Спутника снова.")
    models = _ollama_models()
    if config.LLM_MODEL in models:
        return
    if config.LLM_MODEL != "sputnik-tlite":  # выбрана другая модель Ollama — её и скачиваем
        _pull(config.LLM_MODEL, progress)
        return
    body = parse_modelfile(MODELFILE.read_text(encoding="utf-8"))
    if body["from"].removesuffix(":latest") not in models:
        _pull(body["from"], progress)
    progress.update(0, 0, "настраиваю модель…")
    resp = httpx.post(f"{config.OLLAMA_URL}/api/create", json={"model": config.LLM_MODEL, **body, "stream": False},
                      timeout=600)
    if resp.status_code != 200:
        raise SetupError(f"Ollama не смогла создать модель: {resp.text[:200]}")


def setup_clone(progress: Progress):
    progress.step("clone", "Голос: клон CosyVoice 3 (около 4,4 ГБ)")
    folder = Path(config.CLONE_MODEL)
    folder.mkdir(parents=True, exist_ok=True)
    have_llm = (folder / "llm.pt").exists()
    files = [f for f in COSY_FILES if not (f == "llm.rl.pt" and have_llm)]
    _download_hf(COSY_REPO, folder, progress, files=files, patterns=[rf"{d}/.*" for d in COSY_DIRS], local_dir=folder)
    if (folder / "llm.rl.pt").exists():
        (folder / "llm.rl.pt").replace(folder / "llm.pt")  # RL-версия звучит лучше; код CosyVoice ждёт llm.pt


def setup_voiceprint(progress: Progress):
    progress.step("voiceprint", "Узнавание голоса (30 МБ)")
    folder = Path(config.CLONE_MODEL)
    folder.mkdir(parents=True, exist_ok=True)
    _download_hf(COSY_REPO, folder, progress, files=["campplus.onnx"], local_dir=folder)


def setup_ears(progress: Progress):
    progress.step("ears", "Слух: распознавание речи GigaAM")
    from huggingface_hub.constants import HF_HUB_CACHE

    folder = Path(HF_HUB_CACHE) / "models--istupakov--gigaam-v3-onnx"
    stop = threading.Event()
    watcher = threading.Thread(target=_watch, args=(folder, 0, progress, stop), daemon=True)
    watcher.start()
    try:
        import onnx_asr

        onnx_asr.load_model(config.STT_MODEL)  # скачивает сама и проверяет, что модель открывается
    finally:
        stop.set()
        watcher.join()


def setup_piper(progress: Progress):
    progress.step("piper", "Голос Piper (60 МБ)")
    from .tts import _Piper

    _Piper()


RUNNERS = {"brain": setup_brain, "clone": setup_clone, "voiceprint": setup_voiceprint, "ears": setup_ears,
           "piper": setup_piper}


def run(ui, log, forced_voice: str | None = None) -> bool:
    """Подготовить всё недостающее. True — можно запускаться; False — ошибка (показана пользователю).
    forced_voice — голос из командной строки (--tts): тогда готовим его и ничего не запоминаем."""
    from . import settings

    prefs = settings.load()
    hw = hardware()
    if forced_voice:
        voice = forced_voice
    elif "tts" not in json.loads(_saved_settings() or "{}"):
        # голос ещё не выбирали: подбираем под железо и запоминаем
        voice = voice_for(hw)
        settings.save({"tts": voice})
        config.TTS_ENGINE = voice
        log("система", f"компьютер: {describe(hw)} → голос {'клон' if voice == 'clone' else 'Piper'}")
    else:
        voice = prefs["tts"]
        if voice == "clone" and not hw["torch"]:
            voice = config.TTS_ENGINE = "piper"
    if voice == "eleven":
        voice = "piper"  # облачному голосу нужен запасной Piper
    try:
        steps = needed(voice)
    except httpx.HTTPError:
        steps = ["brain"]
    if not steps:
        return True
    progress = Progress(ui, log, steps)
    try:
        for name in steps:
            RUNNERS[name](progress)
    except SetupError as e:
        log("система", f"подготовка остановлена: {e}")
        ui.emit("setup", status="error", text=str(e))
        return False
    except Exception as e:  # сеть, диск — показываем как есть, чтобы друг мог прислать текст
        log("система", f"подготовка остановлена: {type(e).__name__}: {e}")
        ui.emit("setup", status="error", text=f"Не получилось скачать модели: {e}. Проверьте интернет и "
                                               "свободное место на диске и запустите Спутника снова.")
        return False
    ui.emit("setup", status="done")
    log("система", "подготовка завершена")
    return True


def _saved_settings() -> str | None:
    from . import settings

    try:
        return settings.FILE.read_text(encoding="utf-8")
    except OSError:
        return None
