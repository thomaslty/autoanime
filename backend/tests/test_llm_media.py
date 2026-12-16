import pytest

from app.config import get_settings
from app.services import llm, settings_row
from tests import llm_server
from tests.llm_server import LlmServer


@pytest.fixture
def ai(monkeypatch):
    s = LlmServer()
    llm_server.use(monkeypatch, s)
    yield s
    s.close()


async def test_the_frames_go_in_one_call_as_images_and_the_answer_is_read(ai):
    ai.reply = '<think>looking</think>{"seen": true, "traditional": true, "confidence": 0.9, "reason": "畫面下方有繁體字幕"}'
    v = await llm.frames_show_subtitles([b"\xff\xd8one", b"\xff\xd8two", b"\xff\xd8three"])
    assert (v.seen, v.traditional, v.confidence, v.reason) == (True, True, 0.9, "畫面下方有繁體字幕")
    parts = ai.calls[0]["messages"][0]["content"]
    assert len(ai.calls) == 1 and [p["type"] for p in parts] == ["text", "image_url", "image_url", "image_url"]
    assert parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


async def test_the_folders_answer_gives_the_season_and_each_files_episode(ai):
    ai.reply = {"season": 17, "seasonConfidence": 0.93, "seasonNote": "27–50 集是第 17 季",
                "files": [{"index": 0, "episode": 27}, {"index": 1, "episode": 28}, {"index": 2, "episode": None}, {"index": 9, "episode": 3}],
                "confidence": 0.95, "note": "2 個 mkv 是正片，Fonts.zip 是字型"}
    v = await llm.read_folders(title="[LoliHouse] BLEACH 27-28", show="BLEACH 死神", seasons=[(16, 26, "2008-04-16"), (17, 24, "2009-03-31")],
                               files=[(0, "BLEACH/27.mkv", 1 << 30), (1, "BLEACH/28.mkv", 1 << 30), (2, "BLEACH/Fonts.zip", 1 << 20)])
    assert (v.season, v.season_confidence, v.folders_confidence) == (17, 0.93, 0.95)
    assert v.episodes == {0: 27, 1: 28, 2: None}          # index 9 is not in the torrent
    assert "BLEACH/27.mkv · 1024 MB" in ai.calls[0]["messages"][0]["content"]


async def test_the_ai_reads_subtitles_from_titles_code_cannot_read(ai):
    odd = ["[NEO·QSW]黑色五叶草 2nd Season 第179页 ブラッククローバー Black Clover 2nd Season 179[WEBRIP AVC 1080P]",
           "[Moozzi2] Test Anime - 01 (BD 1920x1080 x.264 Flac)"]
    ai.reply = {"titles": [{"index": 0, "source": "burned_in", "languages": ["zh-Hans"], "reason": "NEO·QSW 的版本是簡體字幕燒在畫面上"},
                           {"index": 1, "source": "none", "languages": [], "reason": "標題沒有提到中文字幕"},
                           {"index": 7, "source": "track", "languages": ["zh-Hant"], "reason": "不在清單"}]}
    reads = await llm.subtitles_in_titles(odd)
    assert len(ai.calls) == 1 and all(t in ai.calls[0]["messages"][0]["content"] for t in odd)
    assert (reads[odd[0]].source, reads[odd[0]].languages, reads[odd[0]].reason) == ("burned_in", ["zh-Hans"], "NEO·QSW 的版本是簡體字幕燒在畫面上")
    assert reads[odd[1]].source is None and len(reads) == 2


async def test_no_answer_or_no_json_leaves_it_to_the_code(ai):
    ai.answer = 500
    assert await llm.frames_show_subtitles([b"x"]) is None
    ai.answer, ai.reply = None, "I cannot tell."
    assert await llm.read_folders(title="t", show="s", seasons=[], files=[(0, "a.mkv", 1)]) is None


async def test_the_ai_is_off_without_an_endpoint_or_with_the_setting_off(ai, session, monkeypatch):
    assert await llm.ai_on(session) is True
    row = await settings_row.load(session)
    row.llm_enabled = False
    await session.flush()
    assert await llm.ai_on(session) is False
    row.llm_enabled = True
    monkeypatch.setattr(get_settings(), "llm_base_url", "")
    assert await llm.ai_on(session) is False
    assert await llm.frames_show_subtitles([b"x"]) is None and ai.calls == []


RAW = "[DBD-Raws][超超超超超喜欢你的100个女孩子][01-12TV全集][1080P]"
KIMI = {"name_ja": "君のことが大大大大大好きな100人の彼女", "name_en": "The 100 Girlfriends", "confidence": 0.98, "reason": "資料夾是這部的簡體中文名"}


async def test_the_ai_names_the_show_of_a_folder_and_is_asked_once(ai):
    ai.reply = KIMI
    files = [f"[DBD-Raws][100][{n:02d}].mkv" for n in range(1, 13)]
    v = await llm.folder_show(RAW + " a", files)
    assert (v.name_ja, v.name_en, v.confidence, v.reason) == (KIMI["name_ja"], KIMI["name_en"], 0.98, KIMI["reason"])
    prompt = ai.calls[0]["messages"][0]["content"]
    assert RAW in prompt and files[4] in prompt and files[5] not in prompt  # five file names are enough
    assert await llm.folder_show(RAW + " a", files) == v and len(ai.calls) == 1


async def test_a_folder_the_ai_does_not_know_is_none_and_is_asked_again(ai):
    ai.reply = {"name_ja": "", "name_en": "", "confidence": 0, "reason": "不知道"}
    assert await llm.folder_show(RAW + " b", []) is None
    ai.answer = 500
    assert await llm.folder_show(RAW + " b", []) is None
    assert len(ai.calls) == 2
