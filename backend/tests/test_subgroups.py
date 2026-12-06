import pytest

from app.services import llm
from tests import llm_server
from tests.llm_server import LlmServer

ADWEB = ["Kyouran Reijou Nia Liston S01E09 1080p WEB-DL AAC H264-ADWeb",
         "Kyouran Reijou Nia Liston S01E08 1080p WEB-DL AAC H264-ADWeb"]


@pytest.fixture
def ai(monkeypatch):
    s = LlmServer()
    llm_server.use(monkeypatch, s)
    yield s
    s.close()


async def test_the_ai_names_the_group_of_titles_without_brackets(ai):
    ai.reply = {"name": "ADWeb", "confidence": 0.85, "reason": "標題結尾的「-ADWeb」是發布組名"}
    assert await llm.subgroup_name(ADWEB) == llm.GroupGuess("ADWeb", 0.85, "標題結尾的「-ADWeb」是發布組名")
    assert len(ai.calls) == 1 and all(t in ai.calls[0]["messages"][0]["content"] for t in ADWEB)


async def test_an_ai_name_that_is_in_no_title_is_dropped(ai):
    ai.reply = {"name": "LoliHouse", "confidence": 0.9, "reason": "常見的發布組"}
    assert await llm.subgroup_name(ADWEB) is None


async def test_a_silent_ai_gives_no_name(ai):
    ai.answer = 500
    assert await llm.subgroup_name(ADWEB) is None
