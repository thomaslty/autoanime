import subprocess
import zipfile

import pytest

from app.services import media
from tests.media_helpers import (LAZY_LINES, LAZY_SPEECH, SIMPLIFIED, TRADITIONAL, ass_text, make_rar, make_rar4,
                                 make_rar5_with_stream, make_video, write_ass)


@pytest.fixture(scope="module")
def mkv(tmp_path_factory):
    d = tmp_path_factory.mktemp("media")
    return make_video(d / "ep01.mkv", tracks=[("简体中文", "chi", SIMPLIFIED), ("繁體中文", "chi", TRADITIONAL)])


def test_probe_reads_codec_bit_depth_audio_and_subtitle_tracks(mkv):
    p = media.probe(mkv)
    assert (p.video_codec, p.bit_depth, p.audio_codec) == ("hevc", 10, "aac")
    assert [(t.index, t.title, t.codec) for t in p.subtitles] == [(2, "简体中文", "ass"), (3, "繁體中文", "ass")]
    assert 8 < p.duration < 9


def test_code_tells_simplified_from_traditional_by_the_text_of_each_track(mkv):
    p = media.probe(mkv)
    langs = [media.language_of(" ".join(l.text for l in media.track_lines(mkv, t.index))) for t in p.subtitles]
    assert langs == ["zh-Hans", "zh-Hant"]
    assert media.sample_line(media.track_lines(mkv, 3)) == TRADITIONAL[1]


def test_text_with_no_chinese_is_other():
    assert media.language_of("Hello there, this is English only.") == "other"


def test_a_japanese_track_is_not_read_as_chinese():
    # the head of a real BD pack's Japanese track (死亡遊戯で飯を食う, Netflix captions): 6 of its 14 kanji are
    # Traditional-only, so it once read as Traditional and was suggested for burning in
    lines = ["♪～", "（言葉(コトハ)）どうして 私の名前 詩織(しおり)っていうの？ ♪～", "（言葉(コトハ)）どうして 私の名前 詩織(しおり)っていうの？"]
    assert media.language_of(" ".join(lines)) == "other"


@pytest.mark.parametrize("chinese, language", [("我的名字  為什麼是叫詩織呢？", "zh-Hant"), ("我的名字  为什么是叫诗织呢？", "zh-Hans")])
def test_the_chinese_lines_of_a_bilingual_track_decide_its_language(chinese, language):
    # SweetSub's tracks in the same pack: each Chinese line is followed by the Japanese one
    assert media.language_of(" ".join([chinese, "どうして　私の名前　詩織っていうの？"])) == language


def test_a_file_that_is_not_a_video_is_unreadable(tmp_path):
    bad = tmp_path / "bad.mkv"
    bad.write_bytes(b"not a video")
    with pytest.raises(media.MediaError) as e:
        media.probe(bad)
    assert e.value.code == "media_unreadable"


def test_subtitle_files_in_a_zip_a_7z_and_a_rar_are_read(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    write_ass(src / "ep01.tc.ass", TRADITIONAL)
    write_ass(src / "ep01.sc.ass", SIMPLIFIED)
    with zipfile.ZipFile(tmp_path / "Subtitles.zip", "w") as z:
        for f in src.iterdir():
            z.write(f, f"subs/{f.name}")
    subprocess.run(["7z", "a", "-bd", str(tmp_path / "Subtitles.7z"), *map(str, src.iterdir())], check=True, capture_output=True)
    make_rar(tmp_path / "Subtitles.rar", src)
    make_rar4(tmp_path / "Subtitles4.rar", {f"subs/{f.name}": f.read_bytes() for f in src.iterdir()}, ["subs"])
    for archive in ("Subtitles.zip", "Subtitles.7z", "Subtitles.rar", "Subtitles4.rar"):
        files = media.extract_archive(tmp_path / archive, tmp_path / f"out-{archive}")
        by_name = {f.name: media.language_of(" ".join(l.text for l in media.read_subtitle_file(f))) for f in files}
        assert by_name == {"ep01.tc.ass": "zh-Hant", "ep01.sc.ass": "zh-Hans"}, archive


def test_an_archive_gives_only_its_subtitle_files_and_is_refused_when_they_list_more_than_the_cap(tmp_path, monkeypatch):
    # a pasted torrent's archive is unpacked while the pack is only being read: a small one that unpacks to gigabytes
    # must not fill memory or /downloads
    monkeypatch.setattr(media, "ARCHIVE_SUBTITLES_MAX", 1_000_000)
    src = tmp_path / "src"
    (src / "fonts").mkdir(parents=True)
    (src / "fonts" / "big.ttf").write_bytes(b"\0" * 3_000_000)
    write_ass(src / "ep01.tc.ass", TRADITIONAL)
    with zipfile.ZipFile(tmp_path / "subs.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in src.rglob("*.*"):
            z.write(f, str(f.relative_to(src)))
    subprocess.run(["7z", "a", "-bd", str(tmp_path / "subs.7z"), f"{src}/*"], check=True, capture_output=True)
    make_rar(tmp_path / "subs.rar", src)
    make_rar4(tmp_path / "subs4.rar", {"fonts/big.ttf": b"\0" * 3_000_000, "ep01.tc.ass": ass_text(TRADITIONAL).encode()}, ["fonts"])
    for archive in ("subs.zip", "subs.7z", "subs.rar", "subs4.rar"):
        files = media.extract_archive(tmp_path / archive, tmp_path / f"out-{archive}")
        assert [f.name for f in files] == ["ep01.tc.ass"], archive
    with zipfile.ZipFile(tmp_path / "bomb.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("ep01.ass", b"\0" * 3_000_000)
    (tmp_path / "big").mkdir()
    (tmp_path / "big" / "ep01.ass").write_bytes(b"\0" * 3_000_000)
    subprocess.run(["7z", "a", "-bd", str(tmp_path / "bomb.7z"), str(tmp_path / "big" / "ep01.ass")], check=True, capture_output=True)
    make_rar(tmp_path / "bomb.rar", tmp_path / "big")
    make_rar4(tmp_path / "bomb4.rar", {"ep01.ass": b"\0" * 3_000_000})
    for archive in ("bomb.zip", "bomb.7z", "bomb.rar", "bomb4.rar"):
        with pytest.raises(media.MediaError):
            media.extract_archive(tmp_path / archive, tmp_path / f"out-{archive}")
        assert not list((tmp_path / f"out-{archive}").rglob("*.ass")), archive


@pytest.mark.parametrize("archive", ["7z", "rar"])
@pytest.mark.parametrize("name", ["x.ass/big.bin", "big.aſs", "big\u2028Folder = +\u2028x.ass", "big\rFolder = +\rx.ass"])
def test_an_entry_that_7z_would_unpack_counts_toward_the_cap_whatever_its_name(tmp_path, monkeypatch, name, archive):
    # 7z's own match (-i!*.ass) also takes the files of a folder named x.ass, and names Python's lower() does not match
    monkeypatch.setattr(media, "ARCHIVE_SUBTITLES_MAX", 1_000_000)
    src = tmp_path / "src"
    (src / name).parent.mkdir(parents=True, exist_ok=True)
    (src / name).write_bytes(b"\0" * 3_000_000)
    if archive == "7z":
        subprocess.run(["7z", "a", "-bd", str(tmp_path / "subs.7z"), f"{src}/*"], check=True, capture_output=True)
    else:
        make_rar(tmp_path / "subs.rar", src)
    with pytest.raises(media.MediaError):
        media.extract_archive(tmp_path / f"subs.{archive}", tmp_path / "out")
    assert not [p for p in (tmp_path / "out").rglob("*") if p.is_file()]


@pytest.mark.parametrize("archive", ["zip", "7z", "rar", "rar4"])
def test_many_empty_entries_count_toward_the_cap_by_the_disk_blocks_they_take(tmp_path, monkeypatch, archive):
    # an empty file or folder lists 0 bytes but takes a 4 KB block on disk, each folder of its path too
    monkeypatch.setattr(media, "ARCHIVE_SUBTITLES_MAX", 1_000_000)
    src = tmp_path / "src"
    for n in range(300):
        (src / f"{n:04d}.ass" / "a").mkdir(parents=True)        # folders named like subtitles, for 7z
        (src / f"{n:04d}.ass" / "a" / "ep.ass").write_bytes(b"")  # empty subtitle files, for zip
    if archive == "zip":
        with zipfile.ZipFile(tmp_path / "subs.zip", "w") as z:
            for f in sorted(src.rglob("ep.ass")):
                z.write(f, str(f.relative_to(src)))
    elif archive == "7z":
        subprocess.run(["7z", "a", "-bd", str(tmp_path / "subs.7z"), f"{src}/*"], check=True, capture_output=True)
    elif archive == "rar":
        make_rar(tmp_path / "subs.rar", src)
    else:
        make_rar4(tmp_path / "subs.rar", {}, [f"{n:04d}.ass/a" for n in range(300)])
    with pytest.raises(media.MediaError):
        media.extract_archive(tmp_path / f"subs.{archive.rstrip('4')}", tmp_path / "out")
    assert not (tmp_path / "out").exists() or not any((tmp_path / "out").iterdir())


@pytest.mark.parametrize("on", ["ep01.ass", "font.ttf"])
def test_a_hidden_stream_in_a_rar_is_never_written(tmp_path, monkeypatch, on):
    # a RAR 5 file can carry alternate streams: 7z's listing leaves them out, so they would never count toward the cap
    monkeypatch.setattr(media, "ARCHIVE_SUBTITLES_MAX", 1_000_000)
    make_rar5_with_stream(tmp_path / "subs.rar", on, b"x", ":big.ass", 3_000_000)
    files = media.extract_archive(tmp_path / "subs.rar", tmp_path / "out")
    written = [p for p in (tmp_path / "out").rglob("*") if p.is_file()]
    assert [p.name for p in written] == [p.name for p in files] == (["ep01.ass"] if on == "ep01.ass" else [])
    assert sum(p.stat().st_size for p in written) < 1_000


@pytest.mark.parametrize("ext", ["7z", "rar"])
@pytest.mark.parametrize("pack", ["bzip2", "gzip"])
def test_a_file_named_7z_or_rar_that_is_another_format_is_refused(tmp_path, pack, ext):
    # 7z opens a file by its bytes: a bzip2 or gzip stream named .7z or .rar lists no size (or a false one) and unpacks whole
    import bz2
    import gzip
    data = (bz2 if pack == "bzip2" else gzip).compress(b"\0" * 5_000_000)
    (tmp_path / f"ep01.ass.{ext}").write_bytes(data)
    with pytest.raises(media.MediaError):
        media.extract_archive(tmp_path / f"ep01.ass.{ext}", tmp_path / "out")
    assert not [p for p in (tmp_path / "out").rglob("*") if p.is_file()]


def test_a_zip_entry_cannot_write_outside_its_folder(tmp_path):
    with zipfile.ZipFile(tmp_path / "evil.zip", "w") as z:
        z.writestr("../../escape.ass", "x")
        z.writestr("ok.ass", "x")
    files = media.extract_archive(tmp_path / "evil.zip", tmp_path / "out")
    assert [f.name for f in files] == ["ok.ass"]
    assert not (tmp_path.parent / "escape.ass").exists()


@pytest.mark.parametrize("codec,depth,source,lang,plan", [
    ("h264", 8, "burned_in", "zh-Hant", "none"),
    ("hevc", 10, "burned_in", "zh-Hant", "transcode"),
    ("h264", 8, "burned_in", "zh-Hans", "hold"),
    ("hevc", 10, "track", "zh-Hant", "burn_in"),
    ("av1", 10, "file", "zh-Hans", "convert_burn_in"),
    ("h264", 8, None, None, "hold"),
])
def test_plan_for(codec, depth, source, lang, plan):
    assert media.plan_for(codec, depth, source, lang) == plan


@pytest.mark.parametrize("title,hint", [
    ("[ANi] 轉生哥布林 - 08 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]", ("burned_in", "zh-Hant")),
    ("[Ohys-Raws] Goblin Tensei - 08 (BS11 1280x720 x264 AAC).mp4", (None, None)),
    ("[Ohys-Raws] Goblin Tensei - 08 (1.2 GB) TC.mp4", (None, None)),
    # a preset group named Raws that does add Traditional subtitles (seed.sql's sample title)
    ("[Skymoon-Raws] 怒火雞頭 / Rooster Fighter - 12 [ViuTV][WEB-DL][CHT][1080p][AVC AAC]", ("burned_in", "zh-Hant")),
    ("[Himejoshi] Shibou Yuugi S01 (BD 1080p HEVC FLAC 简繁内封)", ("track", "zh-Hant")),
    ("[LoliHouse] BLEACH [27-50 合集][WebRip 1080p HEVC-10bit AAC][简繁外挂字幕][Fin]", ("file", "zh-Hant")),
    ("【喵萌奶茶屋】[Girumasu][01-12][BDRip][1080p][繁日雙語]", ("burned_in", "zh-Hant")),
])
def test_title_hint(title, hint):
    assert media.title_hint(title) == hint


BLACK_CLOVER = "[沸班亚马制作组] 黑色五叶草 第二季 - 09 [CR WebRip 1080p H265 Veryslow AAC][简繁内封字幕]"


def test_jianfan_neifeng_is_two_tracks_inside_the_file():
    read = media.title_subtitles(BLACK_CLOVER)
    assert (read.source, read.languages, read.hint) == ("track", ["zh-Hans", "zh-Hant"], "简繁内封字幕")


@pytest.mark.parametrize("title,source,languages", [
    ("【喵萌奶茶屋】[Girumasu][01][1080p][繁日内封]", "track", ["zh-Hant"]),
    ("[Nekomoe kissaten][Girumasu][01][1080p][简日内封]", "track", ["zh-Hans"]),
    ("[LoliHouse] BLEACH [27-50 合集][WebRip 1080p HEVC-10bit AAC][简繁外挂字幕][Fin]", "file", ["zh-Hans", "zh-Hant"]),
    ("[ANi] Black Clover /  黑色五葉草 Season 2 - 180 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]", "burned_in", ["zh-Hant"]),
    ("[NEO·QSW]黑色五叶草 2nd Season 第179页 ブラッククローバー Black Clover 2nd Season 179[WEBRIP AVC 1080P]", None, []),
])
def test_title_subtitles(title, source, languages):
    read = media.title_subtitles(title)
    assert (read.source, read.languages) == (source, languages)


def test_keep_puts_a_track_file_in_untouched():
    assert media.plan_for("hevc", 10, "track", "zh-Hant", keep=True) == "none"
    assert media.plan_for("hevc", 10, "track", "zh-Hans", keep=True) == "none"
    # Keep is about tracks inside the file: a separate file is still burned in, the picture planned as before
    assert media.plan_for("hevc", 10, "file", "zh-Hant", keep=True) == "burn_in"
    assert media.plan_for("hevc", 10, "burned_in", "zh-Hant", keep=True) == "transcode"


def test_frames_are_jpegs(mkv):
    shots = media.frames(mkv, [1.5, 4.0, 6.5])
    assert len(shots) == 3 and all(s[:2] == b"\xff\xd8" for s in shots)


def test_the_length_is_the_videos_not_the_last_subtitle_lines(tmp_path):
    from tests.media_helpers import SIMPLIFIED, make_video
    from app.services import media
    p = media.probe(make_video(tmp_path / "short.mkv", seconds=4, tracks=[("简体中文", "chi", SIMPLIFIED)]))
    assert abs(p.duration - 4.0) < 0.2   # the last line ends at 7.4 s


def test_a_simplified_opening_does_not_make_a_traditional_track_simplified(tmp_path):
    video = make_video(tmp_path / "lazy.mkv", seconds=60, codec="h264", ten_bit=False, tracks=[("繁體中文", "chi", LAZY_LINES)],
                       speech=LAZY_SPEECH)
    lines = media.track_lines(video, 2)
    assert media.language_of(" ".join(l.text for l in lines)) == "zh-Hans"   # the whole track, opening included
    assert media.language_of_lines(lines, media.probe(video).duration) == "zh-Hant"


@pytest.mark.parametrize("font_bytes", [0, 1_000_000])   # fonts in front fill the start: no video before the middle
def test_frames_for_a_read_come_from_the_middle_part_on_disk(tmp_path, font_bytes):
    whole = make_video(tmp_path / "ep.mkv", seconds=60, codec="h264", ten_bit=False, font_bytes=font_bytes)
    size = whole.stat().st_size
    a, b = size // 2 - size // 8, size // 2 + size // 8
    sample = tmp_path / "sample.mkv"   # the start and the middle part, at their own places; nothing else came
    with open(whole, "rb") as fin, open(sample, "wb") as fout:
        fout.write(fin.read(64 * 1024))
        fin.seek(a)
        fout.seek(a)
        fout.write(fin.read(b - a))
    at = media.frame_times_after(sample, a)
    assert len(at) == 3 and 15 < at[0] < at[1] < at[2] < 45
    assert media.frames(sample, at, real_times=True) == media.frames(whole, at, real_times=True) != []
