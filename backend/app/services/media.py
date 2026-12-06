"""What is inside a video file, read with ffprobe and ffmpeg: codec, bit depth, audio, subtitle tracks and their text.
Code tells Traditional from Simplified by the characters (OpenCC); only the picture needs the AI."""
import json
import logging
import re
import shutil
import subprocess
import zipfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from opencc import OpenCC

log = logging.getLogger(__name__)
TEXT_SUBTITLE_CODECS = {"ass", "ssa", "subrip", "srt", "mov_text", "webvtt", "text"}
VIDEO_EXTS = {".mkv", ".mp4", ".avi", ".ts", ".m2ts", ".webm", ".mov", ".wmv", ".flv", ".rmvb"}
SUBTITLE_EXTS = {".ass", ".ssa", ".srt"}
ARCHIVE_EXTS = {".zip", ".7z"}


class MediaError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code, self.message = code, message


@dataclass
class SubtitleTrack:
    index: int            # ffprobe's stream index: "#3" on screen, `-map 0:3` for ffmpeg
    codec: str
    language: str | None  # the file's own tag, like chi / zho / jpn
    title: str | None

    @property
    def is_text(self) -> bool:
        return self.codec in TEXT_SUBTITLE_CODECS


@dataclass
class Probe:
    video_codec: str
    bit_depth: int
    pix_fmt: str | None
    duration: float | None
    audio_codec: str | None
    subtitles: list[SubtitleTrack] = field(default_factory=list)


@dataclass
class Line:
    start: float
    end: float
    text: str


def _run(cmd: list[str], timeout: float = 120, binary: bool = False) -> subprocess.CompletedProcess:
    log.debug("run %s", " ".join(cmd))
    return subprocess.run(cmd, capture_output=True, timeout=timeout, text=not binary)


def _stream_seconds(stream: dict | None) -> float | None:
    """A stream's own length: `duration`, or Matroska's DURATION tag like 00:23:40.123000000. The file's length can be
    longer, up to the last subtitle line."""
    if not stream:
        return None
    if stream.get("duration"):
        return float(stream["duration"])
    tag = next((v for k, v in (stream.get("tags") or {}).items() if k.upper() == "DURATION"), None)
    if tag and re.fullmatch(r"\d+:\d{2}:\d{2}(\.\d+)?", tag):
        h, m, sec = tag.split(":")
        return int(h) * 3600 + int(m) * 60 + float(sec)
    return None


def probe(path: Path | str) -> Probe:
    r = _run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)])
    try:
        data = json.loads(r.stdout or "{}")
    except json.JSONDecodeError:
        log.warning("probe %s: ffprobe's output is not JSON, read as no streams: %s", Path(path).name, (r.stdout or "")[:2000])
        data = {}
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    if r.returncode != 0 or video is None:
        raise MediaError("media_unreadable", (r.stderr or "").strip().splitlines()[-1:] and (r.stderr or "").strip().splitlines()[-1] or str(path))
    pix = video.get("pix_fmt")
    depth = int(video.get("bits_per_raw_sample") or 0) or (10 if pix and "10" in pix else 12 if pix and "12" in pix else 8)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = _stream_seconds(video) or _stream_seconds(audio) or (data.get("format") or {}).get("duration")
    subs = [SubtitleTrack(index=int(s["index"]), codec=s.get("codec_name") or "", language=(s.get("tags") or {}).get("language"),
                          title=(s.get("tags") or {}).get("title")) for s in streams if s.get("codec_type") == "subtitle"]
    p = Probe(video_codec=video.get("codec_name") or "", bit_depth=depth, pix_fmt=pix, duration=float(duration) if duration else None,
              audio_codec=audio.get("codec_name") if audio else None, subtitles=subs)
    log.debug("probe %s: %s %s-bit, audio %s, %d subtitle tracks", Path(path).name, p.video_codec, p.bit_depth, p.audio_codec, len(subs))
    return p


# --- subtitle text -------------------------------------------------------------------------------------------------

_TAGS = re.compile(r"\{[^}]*\}")


def _clean(text: str) -> str:
    return _TAGS.sub("", text).replace("\\N", " ").replace("\\n", " ").replace("\\h", " ").strip()


def _seconds(ts: str) -> float:
    h, m, s = ts.strip().replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def parse_ass(text: str) -> list[Line]:
    lines, fields = [], None
    for raw in text.splitlines():
        if raw.startswith("Format:") and fields is None and "Text" in raw:
            fields = [f.strip() for f in raw[7:].split(",")]
        elif raw.startswith("Dialogue:"):
            names = fields or ["Layer", "Start", "End", "Style", "Name", "MarginL", "MarginR", "MarginV", "Effect", "Text"]
            parts = raw[9:].split(",", len(names) - 1)
            row = dict(zip(names, (p.strip() if n != "Text" else p for n, p in zip(names, parts))))
            try:
                lines.append(Line(_seconds(row["Start"]), _seconds(row["End"]), _clean(row.get("Text", ""))))
            except (KeyError, ValueError):
                continue
    return [l for l in lines if l.text]


def parse_srt(text: str) -> list[Line]:
    lines = []
    for block in re.split(r"\n\s*\n", text.replace("\r", "")):
        m = re.search(r"(\d+:\d+:\d+[,.]\d+)\s*-->\s*(\d+:\d+:\d+[,.]\d+)\s*\n(.*)", block, re.S)
        if m:
            lines.append(Line(_seconds(m.group(1)), _seconds(m.group(2)), _clean(re.sub(r"<[^>]+>", "", m.group(3)).replace("\n", " "))))
    return [l for l in lines if l.text]


def decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "gb18030", "big5"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def read_subtitle_file(path: Path | str) -> list[Line]:
    text = decode(Path(path).read_bytes())
    return parse_srt(text) if Path(path).suffix.lower() == ".srt" else parse_ass(text)


def extract_track(path: Path | str, index: int, dest: Path) -> Path:
    """Write one text subtitle track out as .ass (ffmpeg converts SRT to ASS on the way)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    r = _run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-map", f"0:{index}", "-c:s", "ass", str(dest)])
    if r.returncode != 0 or not dest.exists():
        raise MediaError("media_unreadable", (r.stderr or "").strip()[-300:])
    return dest


def track_lines(path: Path | str, index: int) -> list[Line]:
    r = _run(["ffmpeg", "-v", "error", "-i", str(path), "-map", f"0:{index}", "-c:s", "ass", "-f", "ass", "pipe:1"], binary=True)
    return parse_ass(decode(r.stdout or b"")) if r.returncode == 0 else []


def sample_line(lines: list[Line]) -> str | None:
    """A line from the middle with Chinese in it, to show next to the option."""
    good = [l.text for l in lines if 4 <= len(l.text) <= 40 and _CJK.search(l.text)]
    return good[len(good) // 2] if good else None


# --- Traditional or Simplified, by the characters -----------------------------------------------------------------

_CJK = re.compile(r"[一-鿿]")
_KANA = re.compile(r"[\u3040-\u30ff\uff66-\uff9f]")


@lru_cache(maxsize=1)
def _converters():
    return OpenCC("s2t"), OpenCC("t2s")


def script_counts(text: str) -> tuple[int, int, int]:
    """(Chinese characters, Simplified-only, Traditional-only). A word with kana in it is Japanese and not counted, so a
    Japanese track, or the Japanese half of a bilingual line, does not read as Chinese."""
    s2t, t2s = _converters()
    chars = [c for word in text.split() if not _KANA.search(word) for c in _CJK.findall(word)]
    unique = set(chars)
    simp = {c for c in unique if s2t.convert(c) != c}
    trad = {c for c in unique if t2s.convert(c) != c}
    return len(chars), sum(1 for c in chars if c in simp), sum(1 for c in chars if c in trad)


def language_of(text: str) -> str:
    total, simp, trad = script_counts(text)
    if total < 8 or simp + trad == 0:
        return "other"
    if trad >= 2 * simp:
        return "zh-Hant"
    if simp >= 2 * trad:
        return "zh-Hans"
    return "other"


def middle(lines: list[Line], duration: float | None = None) -> list[Line]:
    """The lines that start in the middle half of the episode (25–75 % of its length, else of its last line): a group
    can sing the opening in Simplified and subtitle the episode itself in Traditional, so the start never decides."""
    end = duration or max((l.end for l in lines), default=0.0)
    return [l for l in lines if end * 0.25 <= l.start <= end * 0.75]


def language_of_lines(lines: list[Line], duration: float | None = None) -> str:
    """Traditional or Simplified by the characters of the middle half of the episode."""
    return language_of(" ".join(l.text for l in middle(lines, duration)))


# --- what a release title says -------------------------------------------------------------------------------------

def title_hint(title: str) -> tuple[str | None, str | None]:
    """(subtitle source, language) a release title promises, or (None, None) for a raw / no promise. A group named Raws
    can still add Chinese subtitles ([Skymoon-Raws] … [CHT]): only the short markers (TC, SC, GB) are not read on a raw."""
    t = title or ""
    raw = re.search(r"raws?\]|\braw\b", t, re.I)
    if re.search(r"简日内封|簡日內封|简体内封|簡體內封|CHS内封", t):
        return "track", "zh-Hans"
    if re.search(r"繁日内封|繁日內封|简繁内封|簡繁內封|繁体内封|繁體內封|CHT内封", t):
        return "track", "zh-Hant"
    if re.search(r"外挂|外掛", t):
        return "file", "zh-Hant" if re.search(r"繁|简繁|簡繁", t) else "zh-Hans"
    if re.search(r"\bCHT\b|繁體|繁体|繁中|繁日|BIG5", t, re.I) or (not raw and re.search(r"\bTC\b", t, re.I)):
        return "burned_in", "zh-Hant"
    if re.search(r"\bCHS\b|简体|簡體|简中|简日", t, re.I) or (not raw and re.search(r"\bGB\b|\bSC\b", t, re.I)):
        return "burned_in", "zh-Hans"
    return None, None


@dataclass
class TitleSubtitles:
    """What a release title says about its subtitles: where they are, in which languages, and the words that say so."""
    source: str | None = None                            # track | file | burned_in; None: the title names none
    languages: list[str] = field(default_factory=list)   # zh-Hans, zh-Hant
    hint: str | None = None                              # the bracket that says so, like 简繁内封字幕


BOTH_LANGUAGES = re.compile(r"简繁|簡繁|繁简|繁簡|CHS[\s&_+/]*CHT|CHT[\s&_+/]*CHS|GB[\s&_+/]*BIG5|BIG5[\s&_+/]*GB", re.I)
SUBTITLE_BRACKET = re.compile(r"[\[【(（]([^\[\]【】()（）]*?(?:内封|內封|外挂|外掛|内嵌|內嵌)[^\[\]【】()（）]*)[\]】)）]")


def title_subtitles(title: str) -> TitleSubtitles:
    """简繁内封字幕 → inside the file, Simplified and Traditional; a title with no subtitle words → nothing."""
    source, language = title_hint(title)
    if source is None:
        return TitleSubtitles()
    languages = ["zh-Hans", "zh-Hant"] if BOTH_LANGUAGES.search(title) else [language]
    bracket = SUBTITLE_BRACKET.search(title)
    return TitleSubtitles(source, languages, bracket.group(1) if bracket else None)


# --- what the convert has to do ------------------------------------------------------------------------------------

def plan_for(video_codec: str, bit_depth: int, subtitle_source: str | None, subtitle_language: str | None,
             keep: bool = False) -> str:
    """none: straight in · transcode: H.264 only · burn_in · convert_burn_in: 繁化姬 first · hold: waits for you.
    keep: the season or episode said Keep as downloaded, so a file whose subtitles are a track inside it goes in as it is."""
    if keep and subtitle_source == "track":
        return "none"
    if subtitle_source is None or (subtitle_source == "burned_in" and subtitle_language != "zh-Hant"):
        return "hold"
    if subtitle_source == "burned_in":
        return "none" if video_codec == "h264" and bit_depth == 8 else "transcode"
    return "convert_burn_in" if subtitle_language == "zh-Hans" else "burn_in"


# --- frames for the AI ---------------------------------------------------------------------------------------------

def frames(path: Path | str, at_seconds: list[float], width: int = 960, real_times: bool = False) -> list[bytes]:
    """real_times: the times are the episode's own (a read's copy, whose first video may sit in the middle part when
    fonts fill its start), not counted from the file's first packet."""
    out = []
    for t in at_seconds:
        r = _run(["ffmpeg", "-v", "error", *(["-seek_timestamp", "1"] if real_times else []), "-ss", f"{max(0.0, t):.2f}",
                  "-i", str(path), "-frames:v", "1",
                  "-vf", f"scale={width}:-2", "-f", "image2", "-c:v", "mjpeg", "-q:v", "4", "pipe:1"], timeout=60, binary=True)
        if r.returncode == 0 and r.stdout:
            out.append(r.stdout)
    return out


def frame_times_after(path: Path | str, start_byte: int) -> list[float]:
    """3 times whose frames are inside the file's bytes from `start_byte` on (the middle part a read downloaded, in a
    file where nothing before it came but the start): 30 / 50 / 70 % between the first keyframe there and its last
    packet, so each frame decodes from a keyframe on disk."""
    r = _run(["ffprobe", "-v", "quiet", "-select_streams", "v:0", "-show_entries", "packet=pts_time,pos,flags",
              "-of", "csv=p=0", str(path)], timeout=120)
    inside = []
    for row in (r.stdout or "").split():
        t, pos, flags = (row.split(",") + ["", "", ""])[:3]
        if pos.isdigit() and int(pos) >= start_byte and re.fullmatch(r"[\d.]+", t):
            inside.append((float(t), "K" in flags))
    first_key = next((t for t, key in inside if key), None)
    if first_key is None:
        return []
    last = max(t for t, _ in inside)
    return [first_key + (last - first_key) * x for x in (0.3, 0.5, 0.7)] if last > first_key else []


# --- archives ------------------------------------------------------------------------------------------------------

SUBTITLE_SUFFIXES = (".ass", ".ssa", ".srt")
ARCHIVE_SUBTITLES_MAX = 200 * 1024 * 1024   # every subtitle file of one archive together; a season's are a few MB


def extract_archive(path: Path | str, dest: Path) -> list[Path]:
    """The subtitle files of a .zip (standard library), .7z or .rar (the 7z tool), never outside `dest`. Fonts and the rest
    stay packed, and an archive whose subtitle files list more than ARCHIVE_SUBTITLES_MAX is refused before anything is
    written: it comes from a pasted torrent, and a small archive can unpack to gigabytes."""
    path, dest = Path(path), Path(dest)
    ext = path.suffix.lower()
    if ext == ".zip":
        with zipfile.ZipFile(path) as z:
            wanted = [i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(SUBTITLE_SUFFIXES)]
            _refuse_over_cap(path, sum(_on_disk(i.filename, i.file_size) for i in wanted))
            dest.mkdir(parents=True, exist_ok=True)
            for info in wanted:
                target = (dest / info.filename).resolve()
                if not target.is_relative_to(dest.resolve()):
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as fin, open(target, "wb") as fout:   # never more than the entry's listed size
                    shutil.copyfileobj(fin, fout)
    elif ext in (".7z", ".rar"):
        # -t7z, -trar (RAR 4) or -trar5 by the file's first bytes: only a real 7z or rar is opened (7z would open a
        # bzip2 or gzip by its bytes too, and those list no true size). The listing uses the extract's own switches, so
        # it counts every file the extract would write, whatever its name. -sns-: a RAR 5 file's alternate streams, which
        # the listing leaves out but the extract would write as files of their own, are never written.
        kind = "-t7z" if ext == ".7z" else _rar_kind(path)
        only_subtitles = [kind, "-r", "-ssc-", "-sns-"] + [f"-i!*{s}" for s in SUBTITLE_SUFFIXES]
        r = _run(["7z", "l", "-slt", *only_subtitles, str(path)], timeout=60, binary=True)
        listing = (r.stdout or b"").decode("utf-8", "replace")
        if r.returncode != 0:
            raise MediaError("media_unreadable", listing[-300:])
        # read as bytes and split on \n only: text mode turns a \r into a line break, and splitlines() breaks at U+2028
        # too, so a file name could fake a line (7z prints a real newline in a name as _, so each name stays one value)
        entries = [dict(line.split(" = ", 1) for line in block.split("\n") if " = " in line)
                   for block in listing.split("----------", 1)[-1].split("\n\n")]
        listed = [(e["Path"], "0" if e.get("Folder") == "+" else e.get("Size", "")) for e in entries if e.get("Path")]
        if not all(size.isdigit() for _, size in listed):
            raise MediaError("media_unreadable", f"{path.name}: a file lists no size")
        _refuse_over_cap(path, sum(_on_disk(name, int(size)) for name, size in listed))
        dest.mkdir(parents=True, exist_ok=True)
        r = _run(["7z", "x", "-y", f"-o{dest}", *only_subtitles, str(path)], timeout=300)
        if r.returncode != 0:
            raise MediaError("media_unreadable", (r.stdout or "")[-300:])
    else:
        raise MediaError("media_unreadable", f"{path.name}: not a .zip, .7z or .rar")
    return sorted(p for p in dest.rglob("*") if p.is_file() and p.resolve().is_relative_to(dest.resolve()))


def _rar_kind(path: Path) -> str:
    """7z's type switch for a rar, by its signature: RAR 4 (older packs) or RAR 5; anything else is refused."""
    with open(path, "rb") as f:
        head = f.read(8)
    if head.startswith(b"Rar!\x1a\x07\x01\x00"):
        return "-trar5"
    if head.startswith(b"Rar!\x1a\x07\x00"):
        return "-trar"
    raise MediaError("media_unreadable", f"{path.name}: not a rar archive")


def _on_disk(name: str, size: int) -> int:
    """What an archive entry takes once written: its bytes, plus a 4 KB block for itself and each folder of its path,
    so a million empty files or folders (0 bytes listed) count too."""
    return size + 4096 * len(re.split(r"[/\\]+", name.strip("/\\")))


def _refuse_over_cap(path: Path, total: int) -> None:
    if total > ARCHIVE_SUBTITLES_MAX:
        raise MediaError("media_unreadable", f"{path.name}: its subtitle files list {total // (1024 * 1024)} MB")
