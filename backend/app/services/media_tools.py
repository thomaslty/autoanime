"""What Settings → Media shows: is ffmpeg there with what the convert needs, and is the prepared font there."""
import subprocess
from pathlib import Path

from app.config import get_settings

NEEDED = ("libx264", "libass", "subtitles")


def ffmpeg() -> dict:
    """{ok, version, has}: the version and which of libx264, libass and the subtitles filter it has. Blocking."""
    try:
        version = subprocess.run(["ffmpeg", "-hide_banner", "-version"], capture_output=True, text=True, timeout=20).stdout
        encoders = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20).stdout
        filters = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {"ok": False, "code": "ffmpeg_missing", "has": []}
    first = version.splitlines()[0] if version else ""
    number = first.split(" version ", 1)[1].split()[0] if " version " in first else None
    has = [x for x, ok in (("libx264", " libx264 " in encoders), ("libass", "--enable-libass" in version),
                           ("subtitles", " subtitles " in filters)) if ok]
    return {"ok": all(x in has for x in NEEDED), "version": number, "has": has}


def font_file() -> str | None:
    """The prepared font's file name in FONT_DIR, or None when it is not there."""
    folder = Path(get_settings().font_dir)
    if not folder.is_dir():
        return None
    found = sorted(p.name for p in folder.iterdir() if p.suffix.lower() in (".ttc", ".ttf", ".otf"))
    return found[0] if found else None
