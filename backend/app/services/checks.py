"""The checks after a convert, before the file goes to the library:
  traditional — the text that was burned in reads as Traditional (characters counted with OpenCC);
  sync        — the subtitle lines sit on the speech: speech-band loudness every 50 ms, lines moved ±5 s in 0.1 s steps
                (ffsubsync's idea, plain ffmpeg); passes when the best move is within 0.5 s;
  picture     — the AI looks at 3 frames and says whether Traditional subtitles are on the picture (skipped with the AI off).
Nothing was burned in (the file already had them on the picture) → traditional and sync are skipped as `rename`."""
import asyncio
import logging
import math
import re
import statistics
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.services import llm, media

log = logging.getLogger("app.check")

FRAME = 0.05          # seconds per loudness value
SEARCH = 5.0          # how far lines are moved each way
STEP = 0.1
PASS_OFFSET = 0.5


@dataclass
class Check:
    """One row of anime_episode_media_check."""
    type: str                              # traditional | sync | picture
    passed: bool | None                    # None: skipped, or nothing could tell
    skip_reason: str | None = None         # rename | ai_off
    decision_maker: str = "code"
    confidence: float | None = None
    offset: float | None = None            # sync: seconds the lines are late (+) or early (−)
    match: float | None = None             # sync: share of lines that sit on speech
    note: str | None = None


def skipped(type_: str, reason: str) -> Check:
    return Check(type_, None, skip_reason=reason)


# --- Traditional ---------------------------------------------------------------------------------------------------

def traditional(lines: list[media.Line], duration: float | None = None) -> Check:
    """Judged on the middle half of the episode: a Simplified opening on a Traditional episode passes."""
    text = " ".join(l.text for l in media.middle(lines, duration))
    total, simp, trad = media.script_counts(text)
    lang = media.language_of(text)
    log.debug("traditional: %d Chinese characters, %d Simplified-only, %d Traditional-only → %s", total, simp, trad, lang)
    if lang == "zh-Hant":
        return Check("traditional", True)
    note = "Simplified characters in the burned subtitles" if lang == "zh-Hans" else "too few Chinese characters to tell"
    return Check("traditional", False, note=f"{note} ({simp} Simplified-only, {trad} Traditional-only of {total})")


# --- in sync -------------------------------------------------------------------------------------------------------

_RMS = re.compile(r"RMS_level=(-?[\d.]+|-inf|inf|nan)")


def loudness(video: Path | str) -> list[float]:
    """Speech-band loudness (dB) of the first audio track, one value per 50 ms. Blocking."""
    af = ("highpass=f=300,lowpass=f=3400,aresample=8000,asetnsamples=n=400:p=0,"
          "astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-")
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostats", "-i", str(video), "-map", "0:a:0", "-vn", "-sn", "-af", af, "-f", "null", "-"],
                       capture_output=True, text=True, timeout=1800)
    values = []
    for m in _RMS.finditer(r.stdout or ""):
        v = m.group(1)
        values.append(-120.0 if v in ("-inf", "nan") else max(-120.0, float(v)))
    log.debug("loudness of %s: %d values (%.0f s)", Path(video).name, len(values), len(values) * FRAME)
    return values


def _windows(lines: list[media.Line], shift: float, n: int) -> list[tuple[int, int]]:
    out = []
    for l in lines:
        a, b = int(round((l.start - shift) / FRAME)), int(round((l.end - shift) / FRAME))
        a, b = max(0, a), min(n, b)
        if b > a:
            out.append((a, b))
    return out


def measure(loud: list[float], lines: list[media.Line]) -> tuple[float, float]:
    """(offset, match) of these lines against this loudness: the best move in ±5 s, and the share of lines (at no move)
    where most of the line is louder than the file's median."""
    lines = [l for l in lines if l.end - l.start >= 0.3]
    n = len(loud)
    if not lines or n < 20:
        return 0.0, 0.0
    mean = statistics.fmean(loud)
    sd = statistics.pstdev(loud) or 1.0
    z = [(v - mean) / sd for v in loud]
    prefix = [0.0]
    for v in z:
        prefix.append(prefix[-1] + v)
    # every line counts with its full length: the part moved outside the audio adds nothing (average loudness)
    total = sum(max(1, int(round((l.end - l.start) / FRAME))) for l in lines)
    best, best_score = 0.0, -math.inf
    steps = int(round(SEARCH / STEP))
    for k in range(-steps, steps + 1):
        shift = k * STEP
        score = sum(prefix[b] - prefix[a] for a, b in _windows(lines, shift, n)) / total
        # a tie keeps the smaller move
        if score > best_score + 1e-9 or (abs(score - best_score) <= 1e-9 and abs(shift) < abs(best)):
            best, best_score = shift, score
    median = statistics.median(loud)
    win0 = _windows(lines, 0.0, n)
    hits = sum(1 for a, b in win0 if sum(1 for v in loud[a:b] if v > median) * 2 > (b - a))
    match = hits / len(lines)
    return round(best, 2), round(match, 3)


def sync_check(offset: float, match: float, *, has_audio: bool = True) -> Check:
    if not has_audio:
        return Check("sync", None, note="no audio track to compare with")
    ok = abs(offset) <= PASS_OFFSET
    when = "late" if offset > 0 else "early"
    note = None if ok else f"the subtitles are {abs(offset):.1f} s {when}, {match:.0%} of lines sit on speech"
    return Check("sync", ok, offset=offset, match=match, note=note)


async def in_sync(video: Path | str, lines: list[media.Line]) -> tuple[Check, list[float]]:
    """The check, and the loudness so other subtitle options can be measured against it without reading the audio again."""
    loud = await asyncio.to_thread(loudness, video)
    if not loud:
        return sync_check(0, 0, has_audio=False), loud
    offset, match = measure(loud, lines)
    c = sync_check(offset, match)
    (log.info if c.passed else log.error)("in sync %s: %+.1f s, %.0f%% of lines on speech", "passed" if c.passed else "failed",
                                          offset, match * 100)
    return c, loud


def measure_options(loud: list[float], options: dict[str, list[media.Line]]) -> dict[str, tuple[float, float]]:
    """After a failed sync: each other subtitle option's (offset, match) against the same audio."""
    out = {key: measure(loud, lines) for key, lines in options.items() if lines}
    for key, (offset, match) in out.items():
        log.debug("option %s: %+.1f s, %.0f%%", key, offset, match * 100)
    return out


# --- the picture ---------------------------------------------------------------------------------------------------

def frame_times(lines: list[media.Line] | None, duration: float | None) -> list[float]:
    """The middle of 3 lines spread over the episode, or 30 / 50 / 70 % of it when there are no lines."""
    good = [l for l in (lines or []) if l.end - l.start >= 0.5]
    if len(good) >= 3:
        return [(good[i].start + good[i].end) / 2 for i in (len(good) // 4, len(good) // 2, 3 * len(good) // 4)]
    d = duration or 0
    return [d * 0.3, d * 0.5, d * 0.7] if d else [1.0]


async def picture(video: Path | str, lines: list[media.Line] | None, duration: float | None, *, ai: bool) -> Check:
    if not ai:
        log.warning("picture check skipped: the AI is off")
        return skipped("picture", "ai_off")
    jpegs = await asyncio.to_thread(media.frames, video, frame_times(lines, duration))
    verdict = await llm.frames_show_subtitles(jpegs)
    if verdict is None:
        return Check("picture", None, decision_maker="llm", note="the AI did not answer")
    ok = verdict.seen and verdict.traditional
    log.debug("picture: seen %s, Traditional %s (%.2f) %s", verdict.seen, verdict.traditional, verdict.confidence, verdict.reason)
    (log.info if ok else log.error)("picture check %s: %s", "passed" if ok else "failed", verdict.reason)
    return Check("picture", ok, decision_maker="llm", confidence=verdict.confidence, note=verdict.reason or None)


def all_passed(checks: list[Check]) -> bool:
    return all(c.passed is not False for c in checks)
