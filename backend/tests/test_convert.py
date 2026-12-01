import pytest

from app.config import get_settings
from app.services import convert, media
from tests.media_helpers import SIMPLIFIED, TRADITIONAL, make_video
from tests.zhconvert_server import ZhconvertServer


@pytest.fixture
def zh(monkeypatch):
    s = ZhconvertServer()
    monkeypatch.setattr(get_settings(), "zhconvert_url", s.url)
    yield s
    s.close()


@pytest.fixture(scope="module")
def mkv(tmp_path_factory):
    d = tmp_path_factory.mktemp("convert")
    return make_video(d / "ep01.mkv", seconds=4, tracks=[("简体中文", "chi", SIMPLIFIED)])


async def test_a_simplified_track_is_converted_by_zhconvert_and_burned_into_an_h264_mp4(mkv, zh, tmp_path):
    steps = []

    async def note(step):
        steps.append(step)

    ass = await convert.prepare_subtitle(mkv, convert.SubtitleInput("zh-Hans", track_index=2), tmp_path, note)
    assert steps == ["extract", "zhconvert"]
    assert [l.text for l in media.read_subtitle_file(ass)][:2] == TRADITIONAL[:2]
    progress = []
    out = convert.encode(mkv, tmp_path / "out.mp4", ass, duration=4.0, audio_codec="aac", on_progress=lambda p, fps: progress.append(p))
    convert.verify(out, 4.0)
    p = media.probe(out)
    assert (p.video_codec, p.pix_fmt, p.audio_codec, p.subtitles) == ("h264", "yuv420p", "aac", [])
    assert progress[-1] == 1.0


def test_the_command_forces_the_prepared_font(tmp_path):
    cmd = convert.encode_command(tmp_path / "a.mkv", tmp_path / "a.mp4", tmp_path / "sub.ass", "flac")
    vf = cmd[cmd.index("-vf") + 1]
    assert vf.startswith("subtitles=sub.ass") and vf.endswith(":force_style='FontName=GenSenRounded2 TW R'")
    assert cmd[cmd.index("-c:a") + 1] == "aac" and "+faststart" in cmd


def test_a_transcode_has_no_subtitle_filter(tmp_path):
    cmd = convert.encode_command(tmp_path / "a.mkv", tmp_path / "a.mp4", None, "aac")
    assert "-vf" not in cmd and cmd[cmd.index("-c:a") + 1] == "copy"


def test_a_broken_video_fails_with_ffmpegs_last_line(tmp_path):
    bad = tmp_path / "bad.mkv"
    bad.write_bytes(b"\x1a\x45\xdf\xa3 not really")
    with pytest.raises(convert.ConvertError) as e:
        convert.encode(bad, tmp_path / "out.mp4", None, duration=4.0, audio_codec=None, on_progress=lambda p, f: None)
    assert e.value.code == "convert_failed" and e.value.message


async def nothing(step):
    pass


async def test_zhconvert_down_stops_the_convert_with_its_code(mkv, zh, tmp_path):
    zh.answer = 503
    with pytest.raises(Exception) as e:
        await convert.prepare_subtitle(mkv, convert.SubtitleInput("zh-Hans", track_index=2), tmp_path, nothing)
    assert getattr(e.value, "code", None) == "zhconvert_unreachable"
