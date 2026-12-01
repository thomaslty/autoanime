"""Small real video files for the media tests, made with ffmpeg: a test picture, a 1 kHz tone where people "speak",
and ASS subtitle tracks or files whose lines sit on those tones (or late, to fail the in-sync check)."""
import subprocess
from pathlib import Path

SIMPLIFIED = ["这一战，由我来结束。", "规则很简单，活下来就行。", "这就是魔法吗？我们一起走吧。"]
TRADITIONAL = ["這一戰，由我來結束。", "規則很簡單，活下來就行。", "這就是魔法嗎？我們一起走吧。"]
# Where the tone sounds, in seconds: the "speech" the in-sync check hears.
SPEECH = [(1.0, 2.2), (3.6, 4.8), (6.2, 7.4)]
# A lazy group's 60 s episode: the opening sung in Simplified (30 lines in its first 13 s), the episode itself in
# Traditional (13 lines from 20 s to the end). All of it counted together reads as Simplified.
LAZY_SPEECH = [(1.0 + i * 0.4, 1.3 + i * 0.4) for i in range(30)] + [(20.0 + i * 3, 21.5 + i * 3) for i in range(13)]
LAZY_LINES = [SIMPLIFIED[i % 3] for i in range(30)] + [TRADITIONAL[i % 3] for i in range(13)]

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


def write_ass(path: Path, lines: list[str], late: float = 0.0, speech=SPEECH) -> Path:
    path.write_text(ass_text(lines, late, speech), encoding="utf-8")
    return path


def make_video(path: Path, *, seconds: float = 8.5, codec: str = "hevc", ten_bit: bool = True,
               tracks: list[tuple[str, str, list[str]]] = (), late: float = 0.0, audio: str = "aac", speech=SPEECH,
               font_bytes: int = 0) -> Path:
    """tracks: (title, language tag, lines) per subtitle track, in order (#2, #3, … after video #0 and audio #1), each
    line on the `speech` times where the tone sounds. font_bytes: a font of that size attached, which an mkv keeps in
    front of the video, as fan-sub packs do."""
    work = path.parent
    tone = "+".join(f"between(t\\,{a}\\,{b})" for a, b in speech)
    cmd = ["ffmpeg", "-v", "error", "-y",
           "-f", "lavfi", "-i", f"testsrc2=size=320x240:rate=24:duration={seconds}",
           "-f", "lavfi", "-i", f"aevalsrc=0.5*sin(2*PI*1000*t)*({tone})+0.01*(random(0)-0.5):s=48000:d={seconds}"]
    subs = []
    for i, (_, _, lines) in enumerate(tracks):
        subs.append(write_ass(work / f".{path.stem}.{i}.ass", lines, late, speech))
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
    if font_bytes:
        import os
        font = work / f".{path.stem}.ttf"
        font.write_bytes(os.urandom(font_bytes))
        subs.append(font)
        cmd += ["-attach", str(font), "-metadata:s:t", "mimetype=application/x-truetype-font"]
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


def make_rar(path: Path, src: Path) -> Path:
    """A RAR5 archive of everything in `src`, named from inside it (the rar tool: RAR 7 makes RAR5 only)."""
    subprocess.run(["rar", "a", "-r", "-ep1", "-idq", str(path), f"{src}/*"], check=True, capture_output=True)
    return path


def make_rar4(path: Path, files: dict[str, bytes], folders: list[str] = ()) -> Path:
    """A RAR 4 archive, which older subtitle packs are and RAR 7 no longer makes, written by hand: each file stored as
    is (method 0x30), each folder its own entry, names with / (host Unix)."""
    import struct
    import zlib

    def block(kind: int, flags: int, body: bytes, data: bytes = b"") -> bytes:
        head = struct.pack("<BHH", kind, flags, 7 + len(body)) + body
        return struct.pack("<H", zlib.crc32(head) & 0xFFFF) + head + data

    def entry(name: str, data: bytes, folder: bool) -> bytes:
        n = name.encode()
        body = struct.pack("<IIBIIBBHI", len(data), len(data), 3, zlib.crc32(data), 0x00210000, 20, 0x30, len(n),
                           0o40755 if folder else 0o100644) + n
        return block(0x74, 0x8000 | (0x00E0 if folder else 0), body, data)

    out = b"Rar!\x1a\x07\x00" + block(0x73, 0, b"\0" * 6)
    out += b"".join(entry(name, b"", True) for name in folders)
    out += b"".join(entry(name, data, False) for name, data in files.items())
    path.write_bytes(out + block(0x7B, 0x4000, b""))
    return path


def make_rar5_with_stream(path: Path, name: str, data: bytes, stream: str, stream_bytes: int) -> Path:
    """A RAR 5 archive written by hand: one stored file and an alternate stream on it (a service header named STM),
    which 7z's listing leaves out but its extract writes as a file of its own unless told -sns-."""
    import struct
    import zlib

    def v(n: int) -> bytes:   # RAR 5's variable-length number
        out = bytearray()
        while True:
            c, n = n & 0x7F, n >> 7
            out.append(c | (0x80 if n else 0))
            if not n:
                return bytes(out)

    def header(kind: int, body: bytes, extra: bytes = b"", payload: bytes = b"") -> bytes:
        fields = v(kind) + v((1 if extra else 0) | (2 if payload else 0))
        fields += (v(len(extra)) if extra else b"") + (v(len(payload)) if payload else b"")
        h = fields + body + extra
        h = v(len(h)) + h
        return struct.pack("<I", zlib.crc32(h)) + h + payload

    def entry(kind: int, n: bytes, payload: bytes, extra: bytes = b"") -> bytes:
        body = v(0x0004) + v(len(payload)) + v(0o100644) + struct.pack("<I", zlib.crc32(payload)) + v(0) + v(1) + v(len(n)) + n
        return header(kind, body, extra, payload)

    stream_name = v(7) + stream.encode()
    arc = b"Rar!\x1a\x07\x01\x00" + header(1, v(0))
    arc += entry(2, name.encode(), data)
    arc += entry(3, b"STM", b"\0" * stream_bytes, v(len(stream_name)) + stream_name)
    path.write_bytes(arc + header(5, v(0)))
    return path
