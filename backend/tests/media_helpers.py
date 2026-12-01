"""Small real video files for the media tests, made with ffmpeg: a test picture, a 1 kHz tone where people "speak",
and ASS subtitle tracks or files whose lines sit on those tones (or late, to fail the in-sync check)."""
import subprocess
from pathlib import Path

SIMPLIFIED = ["这一战，由我来结束。", "规则很简单，活下来就行。", "这就是魔法吗？我们一起走吧。"]
TRADITIONAL = ["這一戰，由我來結束。", "規則很簡單，活下來就行。", "這就是魔法嗎？我們一起走吧。"]
# Where the tone sounds, in seconds: the "speech" the in-sync check hears.
SPEECH = [(1.0, 2.2), (3.6, 4.8), (6.2, 7.4)]

ASS_HEAD = """[Script Info]
ScriptType: v4.00+
PlayResX: 320
PlayResY: 240

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def ts(sec: float) -> str:
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def ass_text(lines: list[str], late: float = 0.0, speech=SPEECH) -> str:
    body = "".join(f"Dialogue: 0,{ts(a + late)},{ts(b + late)},Default,,0,0,0,,{text}\n" for (a, b), text in zip(speech, lines))
    return ASS_HEAD + body


def write_ass(path: Path, lines: list[str], late: float = 0.0) -> Path:
    path.write_text(ass_text(lines, late), encoding="utf-8")
    return path


def make_video(path: Path, *, seconds: float = 8.5, codec: str = "hevc", ten_bit: bool = True,
               tracks: list[tuple[str, str, list[str]]] = (), late: float = 0.0, audio: str = "aac") -> Path:
    """tracks: (title, language tag, lines) per subtitle track, in order (#2, #3, … after video #0 and audio #1)."""
    work = path.parent
    tone = "+".join(f"between(t\\,{a}\\,{b})" for a, b in SPEECH)
    cmd = ["ffmpeg", "-v", "error", "-y",
           "-f", "lavfi", "-i", f"testsrc2=size=320x240:rate=24:duration={seconds}",
           "-f", "lavfi", "-i", f"aevalsrc=0.5*sin(2*PI*1000*t)*({tone})+0.01*(random(0)-0.5):s=48000:d={seconds}"]
    subs = []
    for i, (_, _, lines) in enumerate(tracks):
        subs.append(write_ass(work / f".{path.stem}.{i}.ass", lines, late))
        cmd += ["-i", str(subs[-1])]
    cmd += ["-map", "0:v", "-map", "1:a"] + [x for i in range(len(tracks)) for x in ("-map", f"{i + 2}:s")]
    if codec == "hevc":
        cmd += ["-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=error",
                "-pix_fmt", "yuv420p10le" if ten_bit else "yuv420p"]
    else:
        cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p10le" if ten_bit else "yuv420p"]
    cmd += ["-c:a", audio] + (["-b:a", "64k"] if audio == "aac" else [])
    for i, (title, lang, _) in enumerate(tracks):
        cmd += [f"-metadata:s:s:{i}", f"title={title}", f"-metadata:s:s:{i}", f"language={lang}"]
    if tracks:
        cmd += ["-c:s", "ass"]
    cmd.append(str(path))
    subprocess.run(cmd, check=True)
    for s in subs:
        s.unlink()
    return path


def bottom_strip(path: Path, at: float) -> bytes:
    """The bottom quarter of one frame, grey, raw: where subtitles sit."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{at}", "-i", str(path), "-frames:v", "1",
                        "-vf", "crop=iw:ih/4:0:ih*3/4,format=gray,scale=320:60", "-f", "rawvideo", "-"], capture_output=True, check=True)
    return r.stdout


def difference(a: bytes, b: bytes) -> float:
    """Mean difference of two grey strips, 0–255."""
    return sum(abs(x - y) for x, y in zip(a, b)) / max(1, min(len(a), len(b)))


def make_pack(root: Path, show: str, count: int, *, tracks=None, zip_subs=None, loose_subs=None, swapped=(), **video) -> Path:
    """A collection folder: `count` episodes named "[Test] <show> - 01 [1080p].mkv", each with `tracks`
    ([(title, lang, lines)], the first two swapped on the episodes in `swapped`), a Subtitles.zip of `zip_subs`
    ({suffix: lines}, like {".tc": TRADITIONAL}) and loose files of `loose_subs` (same shape) next to the videos."""
    import zipfile
    root.mkdir(parents=True, exist_ok=True)
    for n in range(1, count + 1):
        ts = list(tracks or [])
        if n in swapped and len(ts) >= 2:
            (t1, l1, x1), (t2, l2, x2) = ts[0], ts[1]
            ts[0], ts[1] = (t1, l1, x2), (t2, l2, x1)   # the titles stay, the text is the other one's
        make_video(root / f"[Test] {show} - {n:02d} [1080p].mkv", tracks=ts, **video)
        for suffix, lines in (loose_subs or {}).items():
            write_ass(root / f"[Test] {show} - {n:02d}{suffix}.ass", lines)
    if zip_subs:
        with zipfile.ZipFile(root / f"[Test] {show} - Subtitles.zip", "w") as z:
            for n in range(1, count + 1):
                for suffix, lines in zip_subs.items():
                    z.writestr(f"Subtitles/[Test] {show} - {n:02d}{suffix}.ass", ass_text(lines))
    return root
