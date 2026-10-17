"""Склейка: кадры promo/build/frames + promo/build/soundtrack.wav → docs/video/Спутник — ролик.mp4 (нужен ffmpeg)."""

import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT.parent / "docs" / "video" / "Спутник — ролик.mp4"


def main():
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("нет ffmpeg: sudo apt install ffmpeg")
    tl = json.loads((ROOT / "timeline.json").read_text(encoding="utf-8"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        ffmpeg, "-y", "-loglevel", "error",
        "-framerate", str(tl["fps"]), "-i", str(ROOT / "build" / "frames" / "%05d.jpg"),
        "-i", str(ROOT / "build" / "soundtrack.wav"),
        # H.264 + AAC, yuv420p и faststart — так ролик принимают Instagram, YouTube Shorts и TikTok
        "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p", "-profile:v", "high",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart", "-shortest", str(OUT),
    ], check=True)
    print(f"{OUT} ({OUT.stat().st_size / 1e6:.1f} МБ)")


if __name__ == "__main__":
    main()
