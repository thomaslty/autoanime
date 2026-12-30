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
    path = library.episode_path(folder, None, 1, [1], ["The Journey's End"], "HDTV-1080p", ".mp4")
    assert str(path) == ("/media/Frieren - Beyond Journey's End (2023) [tvdb-424536]/Season 01/"
                         "Frieren - Beyond Journey's End - S01E01 - The Journey's End HDTV-1080p.mp4")


def test_sonarr_character_rules():
    assert library.sonarr_clean("So What's Wrong with Getting Reborn as a Goblin?") == "So What's Wrong with Getting Reborn as a Goblin!"
    assert library.sonarr_clean('Fate/Zero: A*B <x> "y" |z\\w') == "Fate+Zero - A-B x y z+w"


def test_specials_multi_episode_and_missing_title():
    folder = "/media/Oshi no Ko (2023) [tvdb-421069]"
    assert library.episode_path(folder, None, 0, [8, 9], ["Part 1", "Part 2"], "WEBDL-1080p", ".MKV").name == \
        "Oshi no Ko - S00E08-E09 - Part 1 + Part 2 WEBDL-1080p.MKV"
    assert library.episode_path(folder, None, 2, [3], [None], "WEBDL-1080p", ".mp4").parent.name == "Season 02"
    assert library.episode_path(folder, None, 2, [3], [None], "WEBDL-1080p", ".mp4").name == "Oshi no Ko - S02E03 - TBA WEBDL-1080p.mp4"


def test_quality_from_release_titles():
    assert library.quality_of("[ANi]  轉生哥布林有問題嗎？ - 08 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]") == "WEBDL-1080p"
    assert library.quality_of("[LoliHouse] Kusuriya no Hitorigoto - 37v2 [WebRip 1080p HEVC-10bit AAC]") == "WEBRip-1080p v2"
    assert library.quality_of("[桜都字幕组] 无职转生 第三季 [12][1080P][繁体内嵌]") == "HDTV-1080p"


@pytest.mark.parametrize("title, quality", [
    ("[Group] Show - 05 [DVDRip 480p x264]", "DVD"),
    ("[Group] Show - 05 [BDRip 480p]", "Bluray-480p"),
    ("[Group] Show - 05 [BD 1080p HEVC]", "Bluray-1080p"),
    ("[Group] Show - 05 [BD 480p]", "Bluray-480p"),
    ("[Group] Show - 05 [BluRay 1080p Remux]", "Bluray-1080p Remux"),
    ("[Group] Show - 05 [BDRip 1080p Remux]", "Bluray-1080p"),
    ("[Group] Show - 05 [480p]", "SDTV"),
    ("[Group] Show - 05 [576p]", "SDTV"),
    ("[Group] Show - 05 [WebRip 480p]", "WEBRip-480p"),
    ("[Group] Show - 05 [WEB 1080p]", "WEBDL-1080p"),
    ("[Group] Show - 05 [1440p]", "HDTV-1080p"),
    ("[Group] Show - 05v3 [WebRip 1080p]", "WEBRip-1080p v3"),
    ("[Group] Show - 05 [1080p] Proper", "HDTV-1080p v2"),
    ("[Group] Show - 05v2 [1080p] Proper", "HDTV-1080p v3"),
    ("[Group] Show - 05 [WEB-DL 1080p] REPACK", "WEBDL-1080p v2"),
    ("[Group] Show - 05 (CR 1920x1080 AVC AAC MKV)", "HDTV-1080p"),
])
def test_quality_equals_the_one_sonarr_gives(title, quality):
    """What Sonarr 4.0.17's GET /api/v3/parse answers for each title."""
    assert library.quality_of(title) == quality


def test_a_title_with_no_resolution_counts_as_1080p():
    assert library.quality_of("[Group] Show - 05 [WebRip HEVC]") == "WEBRip-1080p"
    assert library.quality_of("[Group] Show - 05 [HEVC AAC]") == "HDTV-1080p"


@pytest.mark.parametrize("folder, show, season, numbers, episodes, name", [
    ("FX Fighter Kurumi-chan (2026) [tvdb-472962]", "FX Fighter Kurumi-chan", 1, [1], ["What's Forex?"],
     "FX Fighter Kurumi-chan - S01E01 - What's Forex HDTV-1080p.mp4"),
    ("The Eminence in Shadow (2022) [tvdb-415188]", "The Eminence in Shadow", 1, [5], ["I Am..."],
     "The Eminence in Shadow - S01E05 - I Am HDTV-1080p.mp4"),
    ("The Kingdoms of Ruin (2023) [tvdb-430047]", "The Kingdoms of Ruin", 1, [7], ["Stand by him. Stand by her."],
     "The Kingdoms of Ruin - S01E07 - Stand by him. Stand by her HDTV-1080p.mp4"),
    ("NieR-Automata Ver1.1a (2023) [tvdb-416998]", "NieR:Automata Ver1.1a", 1, [8], ["aji wo [K]utta ?"],
     "NieR-Automata Ver1.1a - S01E08 - aji wo [K]utta HDTV-1080p.mp4"),
    ("Bang Brave Bang Bravern (2024) [tvdb-435466]", "Brave Bang Bravern!", 1, [1], ["Pilot"],
     "Brave Bang Bravern! - S01E01 - Pilot HDTV-1080p.mp4"),
    ("The Laid-Off Cheat-Granting Mage Enjoys a Second Lease on Life (2026) [tvdb-1]",
     "The Laid-Off Cheat-Granting Mage Enjoys a Second Lease on Life", 1, [4],
     ["There’s Something I’ve Learned From Ending Up Naked Twice... When You’re Naked, You Get Bitten Twice."],
     "The Laid-Off Cheat-Granting Mage Enjoys a Second Lease on Life - S01E04 - There’s Something I’ve Learned From "
     "Ending Up Naked Twice. When You’re Naked, You Get Bitten Twice HDTV-1080p.mp4"),
    ("Show (2026) [tvdb-1]", "Show", 1, [1, 2, 3], ["The War (1)", "The War (2)", "The War (3)"],
     "Show - S01E01-E03 - The War HDTV-1080p.mp4"),
    ("Con (2026) [tvdb-1]", "con. man", 1, [1], ["Pilot"], "con_ man - S01E01 - Pilot HDTV-1080p.mp4"),
])
def test_names_equal_the_ones_sonarr_gives(folder, show, season, numbers, episodes, name):
    """Real names from sonarr-anime's own files and rename preview (4.0.17); the last two by its FileNameBuilder.cs."""
    assert library.episode_path(f"/media/{folder}", show, season, numbers, episodes, "HDTV-1080p", ".mp4").name == name


def test_a_show_with_no_name_in_latin_letters_keeps_its_folders_title():
    assert library.episode_path("/media/Yuusha Party no Kaikeishi (2026) [tvdb-1]", "勇者パーティーの会計士", 1, [1], ["Pilot"],
                                "HDTV-1080p", ".mp4").name == "Yuusha Party no Kaikeishi - S01E01 - Pilot HDTV-1080p.mp4"


def test_folder_names_equal_the_ones_sonarr_gives():
    assert library.folder_name("NieR:Automata Ver1.1a", 2023, 416998, 1) == "NieR-Automata Ver1.1a (2023) [tvdb-416998]"
    assert library.folder_name("Ikebukuro West Gate Park (2020)", 2020, 381769, 1) == "Ikebukuro West Gate Park (2020) [tvdb-381769]"


def test_imported_folder_keeps_its_name():
    assert library.series_title("/media/Re ZERO, Starting Life in Another World (2016) [tvdb-305089]") == "Re ZERO, Starting Life in Another World"


def test_copy_in_writes_the_file_with_its_size_even_at_255_bytes(media, tmp_path):
    src = tmp_path / "dl.mp4"
    src.write_bytes(b"x" * 4096)
    name = library.episode_path("/media/Show (2026) [tvdb-1]", None, 1, [1], ["x" * 300], "WEBDL-1080p", ".mp4").name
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
    name = library.episode_path(folder, None, 1, [1], [title], "WEBDL-1080p", ".mp4").name
    assert len(name.encode()) <= 255
    assert name.startswith("I Was Reincarnated as the 7th Prince so I Can Take My Time Perfecting My Magical Ability - S01E01 - Everyone Knows")
    assert name.endswith("... WEBDL-1080p.mp4")


def test_a_long_title_with_colons_still_fits_255_bytes():
    """Each ": " becomes " - ", one byte more: the title is cut again for it."""
    folder = "/media/The Laid-Off Cheat-Granting Mage Enjoys a Second Lease on Life (2026) [tvdb-473642]"
    title = "Part 2: Naked Twice: " + "There's Something I've Learned: From Ending Up Naked Twice " * 5
    name = library.episode_path(folder, None, 1, [4], [title], "WEBDL-1080p v2", ".mp4").name
    assert 245 < len(name.encode()) <= 255 and name.endswith("... WEBDL-1080p v2.mp4")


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
    assert library.file_present(str(path)) is False  # really not there

    real_stat = os.stat

    def lost(p, *a, **k):
        if str(p) == str(path):
            raise OSError(errno.EHOSTDOWN, "Host is down")
        return real_stat(p, *a, **k)

    monkeypatch.setattr(library.os, "stat", lost)
    with pytest.raises(OSError):
        library.file_present(str(path))
