import pytest

from app.services import checks, media
from tests import llm_server
from tests.llm_server import LlmServer
from tests.media_helpers import LAZY_LINES, LAZY_SPEECH, SIMPLIFIED, SPEECH, TRADITIONAL, ass_text, make_video, write_ass


def lines_at(late: float = 0.0, texts=TRADITIONAL):
    return [media.Line(a + late, b + late, t) for (a, b), t in zip(SPEECH, texts)]


@pytest.fixture(scope="module")
def mp4(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("checks") / "ep.mp4", codec="h264", ten_bit=False)


@pytest.fixture(scope="module")
def loud(mp4):
    return checks.loudness(mp4)


def test_lines_on_the_speech_pass_with_no_move(loud):
    offset, match = checks.measure(loud, lines_at())
    c = checks.sync_check(offset, match)
    assert (c.passed, c.offset, c.match) == (True, 0.0, 1.0)


def test_lines_one_and_a_half_seconds_late_fail_with_that_offset(loud):
    offset, match = checks.measure(loud, lines_at(late=1.5))
    c = checks.sync_check(offset, match)
    assert c.passed is False and c.offset == pytest.approx(1.5, abs=0.11) and c.match < 0.6
    assert "1.5 s late" in c.note


async def test_in_sync_reads_the_audio_and_hands_it_back_for_the_other_options(mp4, tmp_path):
    c, loud = await checks.in_sync(mp4, lines_at())
    assert c.passed and len(loud) == pytest.approx(8.5 / checks.FRAME, abs=2)
    other = media.read_subtitle_file(write_ass(tmp_path / "late.ass", TRADITIONAL, late=1.5))
    measured = checks.measure_options(loud, {"7": other, "8": lines_at()})
    assert measured["7"][0] == pytest.approx(1.5, abs=0.11) and measured["8"] == (0.0, 1.0)


def test_a_simplified_opening_does_not_fail_the_traditional_check():
    lines = media.parse_ass(ass_text(LAZY_LINES, speech=LAZY_SPEECH))
    assert checks.traditional(lines, 60).passed is True


def test_simplified_text_fails_the_traditional_check():
    assert checks.traditional(lines_at()).passed is True
    c = checks.traditional(lines_at(texts=SIMPLIFIED))
    assert c.passed is False and "Simplified" in c.note


async def test_the_picture_check_asks_the_ai_about_3_frames(mp4, monkeypatch):
    s = LlmServer({"seen": True, "traditional": True, "confidence": 0.92, "reason": "畫面下方有繁體字幕"})
    llm_server.use(monkeypatch, s)
    try:
        c = await checks.picture(mp4, lines_at(), 8.5, ai=True)
        parts = s.calls[0]["messages"][0]["content"]
        assert (c.passed, c.decision_maker, c.confidence) == (True, "llm", 0.92)
        assert sum(p["type"] == "image_url" for p in parts) == 3
        s.reply = {"seen": False, "traditional": False, "confidence": 0.8, "reason": "看不到字幕"}
        assert (await checks.picture(mp4, None, 8.5, ai=True)).passed is False
    finally:
        s.close()


async def test_the_picture_check_is_skipped_with_the_ai_off(mp4):
    c = await checks.picture(mp4, lines_at(), 8.5, ai=False)
    assert (c.passed, c.skip_reason) == (None, "ai_off")
    assert checks.all_passed([c, checks.Check("sync", True)])
