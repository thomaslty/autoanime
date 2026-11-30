from app.services import bangumi


def test_the_wall_cover_is_the_large_cover_path_not_the_150_px_one():
    images = {"large": "http://lain.bgm.tv/pic/cover/l/52/fe/418229_gcFij.jpg",
              "common": "http://lain.bgm.tv/pic/cover/c/52/fe/418229_gcFij.jpg"}
    entry = bangumi._entry({"id": 418229, "name": "x", "images": images})
    assert entry.cover_path == "cover/l/52/fe/418229_gcFij.jpg"


def test_a_show_without_a_cover_has_no_cover():
    assert bangumi._entry({"id": 1, "name": "x", "images": None}).cover_path is None
    assert bangumi._entry({"id": 1, "name": "x", "images": {"large": "https://example.com/pic/cover/l/a.jpg"}}).cover_path is None
