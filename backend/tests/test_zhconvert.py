import pytest

from app.config import get_settings
from app.services import zhconvert
from tests.zhconvert_server import ZhconvertServer


@pytest.fixture
def server(monkeypatch):
    s = ZhconvertServer()
    monkeypatch.setattr(get_settings(), "zhconvert_url", s.url)
    yield s
    s.close()


async def test_simplified_text_comes_back_traditional_with_the_taiwan_converter(server):
    assert await zhconvert.convert("这一战，由我来结束。") == "這一戰，由我來結束。"
    assert server.calls == [{"text": "这一战，由我来结束。", "converter": "Taiwan"}]


async def test_a_503_is_zhconvert_unreachable(server):
    server.answer = 503
    with pytest.raises(zhconvert.ZhconvertError) as e:
        await zhconvert.convert("这")
    assert e.value.code == "zhconvert_unreachable" and e.value.status == 503


async def test_ping_reports_the_dictionary_and_a_failure(server):
    ok = await zhconvert.ping()
    assert ok["ok"] and ok["dict"] == "dict-test-r1"
    server.answer = 500
    assert await zhconvert.ping() == {"ok": False, "code": "zhconvert_unreachable"}


@pytest.mark.network
async def test_the_live_site_converts():
    assert await zhconvert.convert("规则很简单") == "規則很簡單"
