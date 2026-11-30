import pytest

from app.services import dmhy


def test_base32_magnet_hash_becomes_hex():
    magnet = "magnet:?xt=urn:btih:7LOZN67XEUQNL7HIDMI7FL2ABPIZOMVB&dn=&tr=http%3A%2F%2F104.143.10.61%3A8000%2Fannounce"
    import libtorrent as lt
    assert dmhy.info_hash_of(magnet) == str(lt.parse_magnet_uri(magnet).info_hashes.v1) == "fadd96fbf72520d5fce81b11f2af400bd19732a1"


def test_search_url_by_team():
    assert dmhy.search_url("偵探大人 繁体内嵌", 619) == (
        "https://share.dmhy.org/topics/rss/rss.xml?keyword=%E5%81%B5%E6%8E%A2%E5%A4%A7%E4%BA%BA+%E7%B9%81%E4%BD%93%E5%86%85%E5%B5%8C"
        "&sort_id=0&team_id=619&order=date-desc")


def test_saved_feed_has_sizes_and_dates():
    from pathlib import Path
    items = dmhy.parse_feed((Path(__file__).parent / "data" / "feeds" / "ani_taikongchuan.xml").read_text())
    assert len(items) == 9
    assert all(len(i.info_hash) == 40 for i in items)
    assert items[0].size_bytes and 300 * 1024**2 < items[0].size_bytes < 400 * 1024**2
    assert items[0].published.year == 2026


@pytest.mark.network
async def test_live_feed():
    items = await dmhy.fetch(dmhy.search_url("ani 太空船"))
    assert len(items) >= 9


@pytest.mark.network
async def test_http_error_carries_the_status():
    with pytest.raises(dmhy.FeedError) as e:
        await dmhy.fetch("https://share.dmhy.org/no-such-page-xyz")
    assert (e.value.code, e.value.http_status) == ("feed_http_error", 404)


def test_info_hash_only_takes_a_full_hex_or_base32_hash():
    good = "fadd96fbf72520d5fce81b11f2af400bd19732a1"
    assert dmhy.info_hash_of(f"magnet:?xt=urn:btih:{good}&dn=x") == good
    assert dmhy.info_hash_of(f"magnet:?xt=urn:btih:{good[:-1]}&dn=x") is None  # one character lost
    assert dmhy.info_hash_of(f"magnet:?xt=urn:btih:{good[:-1]}g&dn=x") is None  # a typo outside hex
    assert dmhy.info_hash_of("magnet:?xt=urn:btih:7LOZN67XEUQNL7HIDMI7FL2ABPIZOMV1") is None  # 1 is not base32
