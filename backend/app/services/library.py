"""The library on /media, named exactly the way Sonarr names it.

  <Title> (<Year>) [tvdb-<id>]/Season 01/<Title> - S01E05 - <Episode Title> <Quality>.<ext>

A missing or empty library root is "unknown", never "gone": nothing is marked removed while it is away.
"""
import functools
import hashlib
import os
import re
import stat
from pathlib import Path

from app.config import get_settings
from app.services import titles
from app.services.storage import StorageUnreachable

VIDEO = {".mkv", ".mp4", ".avi", ".ts", ".m2ts", ".webm", ".mov", ".wmv", ".flv"}
FOLDER_SUFFIX = re.compile(r" \(\d{4}\)(?: \[(?:tvdb|tmdb)-\d+\])?$")


class LibraryUnreachable(StorageUnreachable):
    """/media is away: nothing is copied, deleted or marked removed."""
    code = "library_unreachable"

    def __init__(self, message: str = "not reachable"):
        super().__init__("media", message)


# The names below are Sonarr 4.0.17's own rules (FileNameBuilder.cs), with sonarr-anime's settings: Smart colons, "Prefixed
# Range" for several episodes. Each was checked against its rename preview: 0 of 6,474 files differ.
BAD_CHARACTERS = [("\\", "+"), ("/", "+"), ("<", ""), (">", ""), ("?", "!"), ("*", "-"), ("|", ""), ('"', "")]
PART = re.compile(r"(?::?\s?(?:\(\d+\)|(?:Part|Pt\.?)\s?\d+))$", re.I)  # "The War (1)" + "The War (2)" → "The War"
DEVICE_NAME = re.compile(r"^(aux|com[1-9]|con|lpt[1-9]|nul|prn)\.", re.I)  # names Windows keeps for itself
ELLIPSIS = "\0"  # stands for "..." until the dots around it are trimmed


def sonarr_clean(text: str) -> str:
    text = text.replace(": ", " - ").replace(":", "-")
    for bad, good in BAD_CHARACTERS:
        text = text.replace(bad, good)
    return text.lstrip(" .").rstrip(" ")


def _no_repeats(text: str) -> str:
    """Two or more of the same separator in a row become one: "  " → " ", "..." → "."."""
    return re.sub(r"([- ._])\1+", r"\1", text)


def _size(text: str) -> int:
    return len(text.encode())


def _episode_title(titles_: list[str], room: int) -> str:
    """The title part in at most `room` bytes: every title, else the first and the last, else the first one cut."""
    names = [t.rstrip(" .?") for t in titles_]
    if len(names) > 1:
        names = list(dict.fromkeys(PART.sub("", n).strip() for n in names))
        if not any(names):
            names = list(dict.fromkeys(t.rstrip(" .?") for t in titles_))
    joined = " + ".join(names)
    if _size(joined) <= room:
        return joined
    first = names[0].rstrip(" .")
    if len(names) > 1 and _size(names[0]) + _size(names[-1]) + 3 <= room:
        return first + ELLIPSIS + names[-1]
    if len(names) > 1 and _size(names[0]) + 3 <= room:
        return first + ELLIPSIS
    return names[0].encode()[: max(room - 3, 0)].decode(errors="ignore").rstrip(" .") + ELLIPSIS


def season_folder(n: int) -> str:
    return "Specials" if n == 0 else f"Season {n:02d}"


def quality_of(release_title: str) -> str:
    return titles.quality(release_title)


# Latin letters, digits and punctuation (accents and signs like × too): what a folder name may be written in.
LATIN = re.compile(r"[\x00-\u024f\u1e00-\u1eff\u2000-\u206f]+")


def is_latin(name: str | None) -> bool:
    return bool(name and LATIN.fullmatch(name.strip()) and re.search(r"[A-Za-z]", name))


@functools.cache
def _romaji_maker():
    import cutlet  # its dictionary takes a second to load, so only a show with no name in Latin letters pays for it
    return cutlet.Cutlet()


def romaji(japanese: str) -> str:
    """勇者パーティーの会計士 → Yuusha Party no Kaikeishi (Hepburn, loanwords back in English)."""
    return _romaji_maker().romaji(japanese, title=True).strip()


def folder_title(name_en: str | None, other_names: list[str], name_original: str) -> str:
    """A show folder's name, always English or romaji, never Japanese: the English name (TheTVDB, then TMDB), the original
    title when it is already in Latin letters, an other name in Latin letters, and last romaji made from the Japanese title."""
    for name in (name_en, name_original, *other_names):
        if is_latin(name):
            return name.strip()
    return romaji(name_original)


def folder_name(name: str, year: int | None, tvdb_id: int | None, tmdb_id: int) -> str:
    tag = f"[tvdb-{tvdb_id}]" if tvdb_id else f"[tmdb-{tmdb_id}]"
    if year and not re.search(r"\(\d{4}\)$", name):  # "Another World (2019)" has its year already
        name = f"{name} ({year})"
    return DEVICE_NAME.sub(r"\1_", _no_repeats(f"{sonarr_clean(name)} {tag}").strip(" ."))


def series_title(library_folder: str) -> str:
    """The title part of a show folder."""
    return FOLDER_SUFFIX.sub("", Path(library_folder).name)


def show_title(name_en: str | None, library_folder: str) -> str:
    """The show's title in a file name: the English name, which is Sonarr's title, also when the folder has an older one."""
    return name_en if name_en and is_latin(name_en) else series_title(library_folder)


def episode_file_name(show: str, season: int, numbers: list[int], episode_titles: list[str | None], quality: str, ext: str) -> str:
    code = f"S{season:02d}E{numbers[0]:02d}" + (f"-E{numbers[-1]:02d}" if len(numbers) > 1 else "")
    head = f"{sonarr_clean(show)} - {code} - "
    room = 255 - _size(f"{head} {quality}{ext}")  # Linux's limit for one file name
    while True:
        title = sonarr_clean(_episode_title([t for t in episode_titles if t] or ["TBA"], room))
        name = re.sub(r"[- ._]+$", "", _no_repeats(f"{head}{title} {quality}")).replace(ELLIPSIS, "...")
        name = DEVICE_NAME.sub(r"\1_", name) + ext
        over = _size(name) - 255  # cleaning made a cut title longer (": " → " - "): cut that much more
        if over <= 0 or room <= 0:
            return name
        room -= over


def episode_path(library_folder: str, name_en: str | None, season: int, numbers: list[int], episode_titles: list[str | None],
                 quality: str, ext: str) -> Path:
    name = episode_file_name(show_title(name_en, library_folder), season, numbers, episode_titles, quality, ext)
    return Path(library_folder) / season_folder(season) / name


def pick_video(files: list[tuple[str, int]]) -> tuple[str, int] | None:
    """The largest video file in a torrent: (relative path, size)."""
    videos = [f for f in files if Path(f[0]).suffix.lower() in VIDEO]
    return max(videos, key=lambda f: f[1]) if videos else None


def root_reachable(expect_files: bool) -> bool:
    """False when /media is missing, unreadable, or empty while the database says files are there (an unmounted share)."""
    root = get_settings().library_dir
    try:
        if not root.is_dir():
            return False
        with os.scandir(root) as it:
            has_entries = any(True for _ in it)
    except OSError:
        return False
    return has_entries or not expect_files


CHUNK = 8 * 1024 * 1024


class CopyMismatch(Exception):
    """The copy read back from /media is not the download: it is deleted and never named as the episode."""
    code = "copy_failed"


def _drop_cache(fd: int) -> None:
    try:
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    except (AttributeError, OSError):
        pass


def _read_back(path: Path) -> bytes:
    """sha256 of the file as the share holds it: its cached pages are dropped first, so the read goes to the NAS."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        _drop_cache(f.fileno())
        while block := f.read(CHUNK):
            h.update(block)
    return h.digest()


def copy_in(source: Path, dest: Path) -> int:
    """Copy a finished download into the library: hash the download while writing a short hidden `.partial` file,
    flush it to the share, read it back from the share and hash it again, and only an equal copy is renamed to the
    episode's name. Anything else deletes the `.partial`. The name is a hash, so it fits even when the episode's name
    uses all 255 bytes."""
    if not root_reachable(expect_files=False):
        raise LibraryUnreachable(str(get_settings().library_dir))
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(f".{hashlib.sha1(dest.name.encode()).hexdigest()}.partial")
    try:
        written, size = hashlib.sha256(), 0
        with open(source, "rb") as src, open(partial, "wb") as out:
            while block := src.read(CHUNK):
                written.update(block)
                out.write(block)
                size += len(block)
            out.flush()
            os.fsync(out.fileno())
        if partial.stat().st_size != size or _read_back(partial) != written.digest():
            raise CopyMismatch(f"the copy in /media differs from the download: {dest.name}")
        os.replace(partial, dest)
    except BaseException:
        try:
            partial.unlink(missing_ok=True)
        except OSError:
            pass  # the share is away: the next try overwrites it, its name is the same
        raise
    return size


def delete_file(path: str | None) -> None:
    """Remove an episode's library file. Refused while the library root is away."""
    if not root_reachable(expect_files=True):
        raise LibraryUnreachable(str(get_settings().library_dir))
    if path:
        Path(path).unlink(missing_ok=True)


def rename_episode_file(old: str, new: Path) -> bool:
    """Rename a library file inside its own folder. Refused while the library root is away; False when the file is gone,
    the new name is taken, or the new name is in another folder."""
    if not root_reachable(expect_files=True):
        raise LibraryUnreachable(str(get_settings().library_dir))
    src = Path(old)
    if src.parent != new.parent or not src.is_file() or new.exists():
        return False
    os.rename(src, new)
    return True


def file_present(path: str) -> bool:
    """False only when the file is not there. Any other error, like a lost share, is raised: never read as gone."""
    try:
        st = os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    return stat.S_ISREG(st.st_mode)
