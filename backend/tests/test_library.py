import errno
import hashlib
import os
from pathlib import Path

import pytest

from app.config import get_settings
from app.services import library


@pytest.fixture
def media(tmp_path, monkeypatch):
    root = tmp_path / "media"
    root.mkdir()
    monkeypatch.setattr(get_settings(), "library_dir", root)
    return root


def test_frieren_name_matches_the_server_library_byte_for_byte():
    folder = "/media/" + library.folder_name("Frieren: Beyond Journey's End", 2023, 424536, 209867)
    path = library.episode_path(folder, 1, [1], ["The Journey's End"], "HDTV-1080p", ".mp4")
    assert str(path) == ("/media/Frieren - Beyond Journey's End (2023) [tvdb-424536]/Season 01/"
                         "Frieren - Beyond Journey's End - S01E01 - The Journey's End HDTV-1080p.mp4")


def test_sonarr_character_rules():
    assert library.sonarr_clean("So What's Wrong with Getting Reborn as a Goblin?") == "So What's Wrong with Getting Reborn as a Goblin!"
    assert library.sonarr_clean('Fate/Zero: A*B <x> "y" |z\\w') == "Fate+Zero - A-B x y z+w"


def test_specials_multi_episode_and_missing_title():
    folder = "/media/Oshi no Ko (2023) [tvdb-421069]"
    assert library.episode_path(folder, 0, [8, 9], ["Part 1", "Part 2"], "WEBDL-1080p", ".MKV").name == \
        "Oshi no Ko - S00E08-E09 - Part 1 + Part 2 WEBDL-1080p.mkv"
    assert library.episode_path(folder, 2, [3], [None], "WEBDL-1080p", ".mp4").parent.name == "Season 02"
    assert library.episode_path(folder, 2, [3], [None], "WEBDL-1080p", ".mp4").name == "Oshi no Ko - S02E03 - TBA WEBDL-1080p.mp4"


def test_quality_from_release_titles():
    assert library.quality_of("[ANi]  轉生哥布林有問題嗎？ - 08 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]") == "WEBDL-1080p"
    assert library.quality_of("[LoliHouse] Kusuriya no Hitorigoto - 37v2 [WebRip 1080p HEVC-10bit AAC]") == "WEBRip-1080p v2"
    assert library.quality_of("[桜都字幕组] 无职转生 第三季 [12][1080P][繁体内嵌]") == "HDTV-1080p"


def test_imported_folder_keeps_its_name():
    assert library.series_title("/media/Re ZERO, Starting Life in Another World (2016) [tvdb-305089]") == "Re ZERO, Starting Life in Another World"
    assert library.series_title("/media/Orb (2024) {tvdb-421583}") == library.series_title("/media/Orb (2024) [tvdbid-421583]") == "Orb"


def test_copy_in_writes_the_file_with_its_size_even_at_255_bytes(media, tmp_path):
    src = tmp_path / "dl.mp4"
    src.write_bytes(b"x" * 4096)
    name = library.episode_path("/media/Show (2026) [tvdb-1]", 1, [1], ["x" * 300], "WEBDL-1080p", ".mp4").name
    assert len(name.encode()) == 255
    dest = media / "Show (2026) [tvdb-1]" / "Season 01" / name
    assert library.copy_in(src, dest) == 4096
    assert dest.read_bytes() == src.read_bytes()
    assert list(dest.parent.iterdir()) == [dest]


def test_missing_root_is_unknown_not_gone(media, monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "library_dir", tmp_path / "unmounted")
    assert library.root_reachable(expect_files=True) is False
    with pytest.raises(library.LibraryUnreachable):
        library.delete_file("/media/x.mp4")


def test_empty_root_with_files_expected_is_unreachable(media):
    assert library.root_reachable(expect_files=True) is False
    assert library.root_reachable(expect_files=False) is True
    (media / "Show (2026) [tvdb-1]").mkdir()
    assert library.root_reachable(expect_files=True) is True


def test_pick_video_takes_the_largest_video():
    files = [("Show/readme.txt", 10), ("Show/ep.mkv", 900), ("Show/sample.mkv", 20), ("Show/font.ttf", 5000)]
    assert library.pick_video(files) == ("Show/ep.mkv", 900)


def test_a_long_episode_title_is_shortened_so_the_file_name_fits_255_bytes():
    folder = "/media/I Was Reincarnated as the 7th Prince so I Can Take My Time Perfecting My Magical Ability (2024) [tvdb-433082]"
    title = "Everyone Knows What It's Like When Nothing Goes Right, but What Do I Do When That Happens! Why, It's Obvious! I Run and Scream My Head Off! (Part 1)"
    name = library.episode_path(folder, 1, [1], [title], "WEBDL-1080p", ".mp4").name
    assert len(name.encode()) <= 255
    assert name.startswith("I Was Reincarnated as the 7th Prince so I Can Take My Time Perfecting My Magical Ability - S01E01 - Everyone Knows")
    assert name.endswith("... WEBDL-1080p.mp4")


# A show folder is named in English or romaji, never in Japanese: TheTVDB's or TMDB's English name, the original
# title when it is already in Latin letters, a romaji or English other name, and last romaji made from the Japanese title.

def test_a_folder_is_named_with_the_english_name_when_there_is_one():
    assert library.folder_title("The Demon Castle's Hibernation Diary", ["Maoujou no Toumin Nikki"], "魔王城の冬眠日記") == \
        "The Demon Castle's Hibernation Diary"


def test_a_latin_original_title_names_the_folder_when_there_is_no_english_name():
    assert library.folder_title(None, ["凍結地球"], "SNOWBALL EARTH") == "SNOWBALL EARTH"


def test_an_english_name_in_japanese_is_skipped_for_a_romaji_other_name():
    # TMDB's en-US name is sometimes just the Japanese title again.
    assert library.folder_title("魔王城の冬眠日記", ["魔王城冬眠日记", "Maoujou no Toumin Nikki"], "魔王城の冬眠日記") == \
        "Maoujou no Toumin Nikki"


def test_a_show_with_no_english_or_romaji_name_gets_romaji_made_from_its_japanese_title():
    assert library.folder_title(None, ["魔王城冬眠日记"], "魔王城の冬眠日記") == "Maoujou no Toumin Nikki"
    assert library.folder_title(None, [], "勇者パーティーの会計士") == "Yuusha Party no Kaikeishi"


def test_a_copy_that_differs_from_the_download_never_gets_the_episodes_name(media, tmp_path, monkeypatch):
    source = tmp_path / "ep.mkv"
    source.write_bytes(os.urandom(3 * 1024 * 1024))
    dest = media / "Show (2026) [tvdb-1]" / "Season 01" / "Show - S01E01 - One HDTV-1080p.mkv"
    real = library._read_back

    def flipped(path):  # the NAS hands back one byte different
        data = bytearray(path.read_bytes())
        data[1_000_000] ^= 0xFF
        path.write_bytes(bytes(data))
        return real(path)

    monkeypatch.setattr(library, "_read_back", flipped)
    with pytest.raises(library.CopyMismatch):
        library.copy_in(source, dest)
    assert not dest.exists()
    assert list(dest.parent.iterdir()) == []


def test_a_failed_copy_leaves_no_partial_file(media, tmp_path, monkeypatch):
    source = tmp_path / "ep.mkv"
    source.write_bytes(os.urandom(1024 * 1024))
    dest = media / "Show (2026) [tvdb-1]" / "Season 01" / "Show - S01E02 - Two HDTV-1080p.mkv"

    def lost(fd):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(library.os, "fsync", lost)
    with pytest.raises(OSError) as e:
        library.copy_in(source, dest)
    assert e.value.errno == errno.EIO
    assert list(dest.parent.iterdir()) == []


def test_a_good_copy_has_the_downloads_bytes(media, tmp_path):
    source = tmp_path / "ep.mkv"
    source.write_bytes(os.urandom(2 * 1024 * 1024 + 7))
    dest = media / "Show (2026) [tvdb-1]" / "Season 01" / "Show - S01E03 - Three HDTV-1080p.mkv"
    assert library.copy_in(source, dest) == source.stat().st_size
    assert hashlib.sha256(dest.read_bytes()).digest() == hashlib.sha256(source.read_bytes()).digest()
    assert [p.name for p in dest.parent.iterdir()] == [dest.name]


def test_a_share_error_on_one_file_is_not_read_as_the_file_is_gone(media, monkeypatch):
    path = media / "Show (2026) [tvdb-1]" / "Season 01" / "Show - S01E04.mkv"
    assert library.size_of(path) is None  # really not there

    real_stat = os.stat

    def lost(p, *a, **k):
        if str(p) == str(path):
            raise OSError(errno.EHOSTDOWN, "Host is down")
        return real_stat(p, *a, **k)

    monkeypatch.setattr(library.os, "stat", lost)
    with pytest.raises(OSError):
        library.size_of(path)


# --- files already in /media: found by the id in the folder's name, read, never touched -----------------------------

def touch(path, size=1):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


@pytest.mark.parametrize(("name", "found"), [
    ("Orb - On the Movements of the Earth (2024) [tvdb-421583]", ("tvdb", 421583)),
    ("Orb (2024) [tvdbid-421583]", ("tvdb", 421583)),
    ("Orb (2024) {tvdb-421583}", ("tvdb", 421583)),
    ("Orb (2024) [tvdbid=421583]", ("tvdb", 421583)),
    ("Orb (2024) [tmdb-204635]", ("tmdb", 204635)),
    ("Orb (2024) [tmdbid-204635]", ("tmdb", 204635)),
    ("[DBD-Raws][超超超超超喜欢你的100个女孩子][01-12TV全集][1080P]", None),
])
def test_a_folder_is_read_by_the_id_in_its_name(name, found):
    assert library.folder_id(name) == found


def test_a_sonarr_named_file_gives_its_season_and_episode(media):
    show = media / "Oshi no Ko (2023) [tvdb-421069]"
    one = touch(show / "Season 01" / "Oshi no Ko - S01E05 - Title WEBDL-1080p.mkv")
    two = touch(show / "Specials" / "Oshi no Ko - S00E08-E09 - Part 1 + Part 2 WEBDL-1080p.mkv")
    three = touch(show / "Season 02" / "Oshi no Ko - S02E01-E03 - Three HDTV-1080p.mp4")
    found = {f.path: (f.season, f.episodes) for f in library.show_files(show)}
    assert found == {one: (1, (5,)), two: (0, (8, 9)), three: (2, (1, 2, 3))}


def test_a_release_named_file_takes_its_season_from_the_folder(media):
    show = media / "Goblin (2026) [tvdb-475306]"
    path = touch(show / "Season 02" / "[ANi] 轉生哥布林有問題嗎？ - 05 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4].mp4")
    (f,) = library.show_files(show)
    assert (f.path, f.season, f.episodes) == (path, 2, (5,))


def test_a_file_straight_in_the_folder_has_no_season_unless_its_name_says_it(media):
    show = media / "[DBD-Raws][超超超超超喜欢你的100个女孩子][01-12TV全集][1080P]"
    for n in (1, 12):
        touch(show / f"[DBD-Raws][超超超超超喜欢你的100个女孩子][{n:02d}][1080P][BDRip][HEVC-10bit][FLAC].mkv")
    touch(show / "The.100.Girlfriends.S02E03.1080p.mkv")
    touch(show / "[DBD-Raws][超超超超超喜欢你的100个女孩子][NCOP][1080P].mkv")
    assert sorted(((f.season, f.episodes) for f in library.show_files(show)), key=str) == [(2, (3,)), (None, ()), (None, (1,)), (None, (12,))]


def test_subtitles_posters_and_hidden_partial_files_are_not_read(media):
    show = media / "Show (2026) [tvdb-1]"
    for name in ("Show - S01E01 - One.ass", "Show - S01E01 - One-thumb.jpg", ".0a1b.partial", ".Show - S01E01.mkv"):
        touch(show / "Season 01" / name)
    touch(show / "extras" / "Show - S01E02 - Trailer.mkv")
    touch(show / "folder.jpg")
    assert library.show_files(show) == []


def test_a_folder_that_is_not_there_has_no_files_but_a_lost_share_is_raised(media, monkeypatch):
    assert library.show_files(media / "gone") == []

    def lost(path):
        raise OSError(errno.EHOSTDOWN, "Host is down", str(path))

    monkeypatch.setattr(library.os, "scandir", lost)
    with pytest.raises(OSError):
        library.show_files(media)
    with pytest.raises(OSError):
        library.show_folders()


def test_every_folder_in_media_is_listed_but_not_its_files(media):
    (media / "Show (2026) [tvdb-1]").mkdir()
    (media / ".trash").mkdir()
    touch(media / "readme.txt")
    assert [f.name for f in library.show_folders()] == ["Show (2026) [tvdb-1]"]
