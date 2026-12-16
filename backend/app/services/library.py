"""The library on /media, named exactly the way Sonarr names it.

  <Title> (<Year>) [tvdb-<id>]/Season 01/<Title> - S01E05 - <Episode Title> <Quality>.<ext>

A missing or empty library root is "unknown", never "gone": nothing is marked removed while it is away.
"""
import functools
import hashlib
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from app.config import get_settings
from app.services import titles
from app.services.storage import StorageUnreachable

VIDEO = {".mkv", ".mp4", ".avi", ".ts", ".m2ts", ".webm", ".mov", ".wmv", ".flv"}
FOLDER_SUFFIX = re.compile(r" \(\d{4}\)(?: \[(?:tvdb|tmdb)-\d+\])?$")
# The id in a show folder's name: [tvdb-N] as this app and Sonarr write it, [tvdbid-N] as Jellyfin's guide does.
FOLDER_ID = re.compile(r"[\[{](tvdb|tmdb)(?:id)?[-=](\d+)[\]}]", re.I)
SEASON_FOLDER = re.compile(r"(?:Season|S)\s*(\d{1,2})", re.I)
EPISODE_CODE = re.compile(r"(?<![A-Za-z0-9])S(\d{1,2})[ ._]?((?:-?E\d{1,4})+)", re.I)


class LibraryUnreachable(StorageUnreachable):
    """/media is away: nothing is copied, deleted or marked removed."""
    code = "library_unreachable"

    def __init__(self, message: str = "not reachable"):
        super().__init__("media", message)


def sonarr_clean(text: str) -> str:
    text = re.sub(r"\s*:\s*", " - ", text)
    text = text.replace("?", "!")
    text = re.sub(r"[\\/]", "+", text)
    text = text.replace("*", "-")
    text = re.sub(r'[<>|"]', "", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def season_folder(n: int) -> str:
    return "Specials" if n == 0 else f"Season {n:02d}"


def quality_of(release_title: str) -> str:
    p = titles.parse(release_title)
    resolution = p.resolution or "1080p"
    return f"{titles.quality_source(release_title)}-{resolution}{' v2' if p.version >= 2 else ''}"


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
    return f"{sonarr_clean(name)} ({year}) {tag}" if year else f"{sonarr_clean(name)} {tag}"


def series_title(library_folder: str) -> str:
    """The title part of a show folder, as Sonarr puts it in every file name."""
    return FOLDER_SUFFIX.sub("", Path(library_folder).name)


def episode_file_name(series: str, season: int, numbers: list[int], episode_titles: list[str | None], quality: str, ext: str) -> str:
    code = f"S{season:02d}" + "-".join(f"E{n:02d}" for n in numbers)
    names = [t for t in episode_titles if t]
    title = sonarr_clean(" + ".join(names)) if names else "TBA"
    name = f"{series} - {code} - {title} {quality}{ext}"
    over = len(name.encode()) - 255  # Linux's limit for one file name; Sonarr shortens the episode title to fit
    if over > 0:
        title = title.encode()[: max(len(title.encode()) - over - 3, 0)].decode(errors="ignore").rstrip(" .") + "..."
        name = f"{series} - {code} - {title} {quality}{ext}"
    return name


def episode_path(library_folder: str, season: int, numbers: list[int], episode_titles: list[str | None], quality: str, ext: str) -> Path:
    name = episode_file_name(series_title(library_folder), season, numbers, episode_titles, quality, ext.lower())
    return Path(library_folder) / season_folder(season) / name


@dataclass(frozen=True)
class FoundFile:
    """A video in a show's folder, read from its name: S01E05, else its season folder and the number a release name has."""
    path: Path
    season: int | None            # None: neither the name nor the folder says it
    episodes: tuple[int, ...]     # empty: no number code can read
    coded: bool                   # named S01E05, so its number counts inside the season


def folder_id(name: str) -> tuple[str, int] | None:
    """`… [tvdb-421583]` → ("tvdb", 421583)."""
    m = FOLDER_ID.search(name)
    return (m.group(1).lower(), int(m.group(2))) if m else None


def name_and_year(name: str) -> tuple[str, int | None]:
    """`Orb (2024) [tvdb-421583]` → ("Orb", 2024)."""
    m = re.search(r" \((\d{4})\)$", FOLDER_ID.sub("", name).strip())
    title = FOLDER_ID.sub("", name).strip()
    return (title[:m.start()].strip(), int(m.group(1))) if m else (title, None)


def _found(path: Path, season: int | None) -> FoundFile:
    m = EPISODE_CODE.search(path.name)
    if m:
        numbers = [int(n) for n in re.findall(r"\d+", m.group(2))]
        if len(numbers) == 2 and "-" in m.group(2) and numbers[0] < numbers[1]:
            numbers = range(numbers[0], numbers[1] + 1)  # S02E01-E03 holds 1, 2 and 3
        return FoundFile(path, int(m.group(1)), tuple(numbers), True)
    p = titles.parse(path.stem)
    return FoundFile(path, season if season is not None else p.season, (p.episode,) if p.episode is not None else (), False)


def show_files(folder: Path) -> list[FoundFile]:
    """The videos of a show's folder: in it, in its season folders and in Specials. A folder that is not there has none;
    any other error, like a lost share, is raised: never read as "no files"."""
    found = []

    def look(directory: Path, season: int | None, top: bool) -> None:
        try:
            with os.scandir(directory) as it:
                entries = sorted(it, key=lambda e: e.name)
        except (FileNotFoundError, NotADirectoryError):
            return
        for e in entries:
            if e.name.startswith("."):
                continue
            if Path(e.name).suffix.lower() in VIDEO:
                if e.is_file():
                    found.append(_found(Path(e.path), season))
            elif top and e.is_dir():
                m = SEASON_FOLDER.fullmatch(e.name.strip())
                if m or e.name.strip().lower() == "specials":
                    look(Path(e.path), int(m.group(1)) if m else 0, False)

    look(folder, None, True)
    return found


def folder_in_media(path: str) -> Path | None:
    """The folder of /media a file is in, whatever is below it; None for a file outside /media."""
    root = get_settings().library_dir
    p = Path(path)
    return root / p.relative_to(root).parts[0] if p.is_relative_to(root) else None


def show_folders() -> list[Path]:
    """Every folder in /media, by name."""
    root = get_settings().library_dir
    with os.scandir(root) as it:
        return sorted((root / e.name for e in it if not e.name.startswith(".") and e.is_dir()), key=lambda p: p.name)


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


def size_of(path: Path) -> int | None:
    """A file's bytes, None only when the file is not there. Any other error, like a lost share, is raised: never read as
    gone."""
    try:
        st = os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    return st.st_size if stat.S_ISREG(st.st_mode) else None
