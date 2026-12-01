"""The convert: take the picked subtitles out, turn Simplified into Traditional with 繁化姬, burn them in with the
prepared font (convert_mp4's force-font way) while encoding H.264, then check the result plays as H.264.

  ffmpeg -i <video> -vf "subtitles=sub.ass:fontsdir=/app/fonts:force_style='FontName=GenSenRounded2 TW R'"
         -c:v libx264 -pix_fmt yuv420p -crf 23 -preset medium -c:a aac -movflags +faststart out.mp4
"""
import logging
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

from app.config import get_settings
from app.services import media, zhconvert

log = logging.getLogger(__name__)
live: dict[int, dict] = {}   # episode id → {fps, etaSeconds} while it encodes; not stored, only sent to the page


class ConvertError(Exception):
    code = "convert_failed"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ConvertCancelled(Exception):
    pass


@dataclass
class SubtitleInput:
    """Where the burned-in subtitles come from: a track inside the video, or a file on disk (loose or from an archive)."""
    language: str                      # zh-Hant or zh-Hans
    track_index: int | None = None     # ffprobe stream index in the video
    file_path: Path | None = None


def work_dir(name: str) -> Path:
    d = get_settings().downloads_dir / ".autoanime" / "work" / name
    d.mkdir(parents=True, exist_ok=True)
    return d


async def prepare_subtitle(video: Path, sub: SubtitleInput, work: Path, on_step: Callable[[str], Awaitable[None]]) -> Path:
    """extract → zhconvert (Simplified only). Returns the .ass to burn in, Traditional, as `work/sub.ass`."""
    import asyncio

    await on_step("extract")
    raw = work / "source.ass"
    if sub.track_index is not None:
        await asyncio.to_thread(media.extract_track, video, sub.track_index, raw)
    elif sub.file_path is not None:
        if sub.file_path.suffix.lower() == ".srt":
            r = await asyncio.to_thread(subprocess.run, ["ffmpeg", "-v", "error", "-y", "-i", str(sub.file_path), str(raw)],
                                        capture_output=True, text=True)
            if r.returncode != 0:
                raise ConvertError(f"subtitle file: {(r.stderr or '').strip()[-200:]}")
        else:
            raw.write_text(media.decode(sub.file_path.read_bytes()), encoding="utf-8")
    else:
        raise ConvertError("no subtitle to burn in")
    text = raw.read_text(encoding="utf-8")
    if sub.language == "zh-Hans":
        await on_step("zhconvert")
        before = len(media.parse_ass(text))
        converted = await zhconvert.convert(text)
        if len(media.parse_ass(converted)) != before:
            raise ConvertError(f"繁化姬 changed the number of subtitle lines ({before} → {len(media.parse_ass(converted))})")
        text = converted
    out = work / "sub.ass"
    out.write_text(text, encoding="utf-8")
    log.debug("subtitle ready: %s (%d lines)", out, len(media.parse_ass(text)))
    return out


def encode_command(video: Path, dest: Path, ass: Path | None, audio_codec: str | None) -> list[str]:
    s = get_settings()
    cmd = ["ffmpeg", "-v", "error", "-y", "-nostats", "-progress", "pipe:1", "-i", str(video), "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn"]
    if ass is not None:
        fonts = f":fontsdir={s.font_dir}" if Path(s.font_dir).is_dir() else ""
        cmd += ["-vf", f"subtitles={ass.name}{fonts}:force_style='FontName={s.font_name}'"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "23", "-preset", "medium"]
    cmd += ["-c:a", "copy"] if audio_codec == "aac" else ["-c:a", "aac", "-b:a", "192k"]
    cmd += ["-movflags", "+faststart", str(dest)]
    return cmd


def encode(video: Path, dest: Path, ass: Path | None, *, duration: float | None, audio_codec: str | None,
           on_progress: Callable[[float, float | None], None], should_stop: Callable[[], bool] = lambda: False) -> Path:
    """Blocking; run it in a thread. on_progress(fraction 0–1, fps) about once a second."""
    cmd = encode_command(video, dest, ass, audio_codec)
    log.debug("encode: %s", " ".join(cmd))
    dest.parent.mkdir(parents=True, exist_ok=True)
    started = last = time.monotonic()
    proc = subprocess.Popen(cmd, cwd=str(ass.parent) if ass else None, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    fps = None
    try:
        for line in proc.stdout:
            key, _, value = line.strip().partition("=")
            if key == "fps":
                try:
                    fps = float(value)
                except ValueError:
                    pass
            elif key in ("out_time_us", "out_time_ms") and duration:
                try:
                    done = int(value) / 1_000_000
                except ValueError:
                    continue
                if time.monotonic() - last >= 1:
                    last = time.monotonic()
                    on_progress(min(0.999, max(0.0, done / duration)), fps)
            if should_stop():
                proc.kill()
                raise ConvertCancelled()
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
    if proc.returncode != 0:
        err = (proc.stderr.read() or "").strip().splitlines()
        raise ConvertError(err[-1] if err else f"ffmpeg exited {proc.returncode}")
    on_progress(1.0, fps)
    log.info("encoded %s in %.0f s", dest.name, time.monotonic() - started)
    return dest


def verify(dest: Path, duration: float | None) -> None:
    """The result must be H.264, 8-bit 4:2:0, and as long as the source (±1.5 s)."""
    try:
        p = media.probe(dest)
    except media.MediaError as e:
        raise ConvertError(f"the result does not read: {e.message}") from e
    if p.video_codec != "h264" or p.pix_fmt != "yuv420p":
        raise ConvertError(f"the result is {p.video_codec} {p.pix_fmt}, not h264 yuv420p")
    if duration and p.duration and abs(p.duration - duration) > 1.5:
        raise ConvertError(f"the result is {p.duration:.1f} s long, the source {duration:.1f} s")


def cleanup(work: Path) -> None:
    shutil.rmtree(work, ignore_errors=True)
