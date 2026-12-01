"""Seeds test media for the phase 2 walk on the Docker stack, and prints each magnet.

    uv run python -m tests.seed_collection <folder> [--host 172.19.0.1] [--port 6893]

<folder> gets three torrents, all seeded until Ctrl-C from one libtorrent session that the container reaches at --host
(the compose network's gateway, `docker network inspect autoanime_default`):
- one HEVC episode of 轉生哥布林有問題嗎？ with only a Simplified track, to paste on an episode;
- 戀上換裝娃娃 第二季 01-03 with a Simplified and a Traditional track, ep 03's tracks 1.5 s late and a loose
  Simplified .ass in sync next to it, for Backfill and "Use #N";
- 戀上換裝娃娃 第二季 04-05 with Traditional subtitles already on the picture and no track, for the no-AI path."""
import argparse
import subprocess
import time
from pathlib import Path
from urllib.parse import quote

import libtorrent as lt

from tests.media_helpers import SIMPLIFIED, TRADITIONAL, make_video, write_ass
from tests.torrent_helpers import make_folder_torrent, make_torrent

TRACKS = [("简体中文", "chi", SIMPLIFIED), ("繁體中文", "chi", TRADITIONAL)]


def episode(root: Path) -> tuple[str, bytes, str]:
    """A single-file torrent, like a weekly release."""
    name = "[Test] 轉生哥布林有問題嗎？ - 02 [1080p][简体内嵌].mkv"
    video = make_video(root / ".episode.mkv", tracks=[TRACKS[0]])
    torrent, info_hash = make_torrent(root, name, content=video)
    video.unlink()
    return name, torrent, info_hash


def folder_torrent(folder: Path) -> tuple[str, bytes, str]:
    return (folder.name, *make_folder_torrent(folder))


def pack(root: Path) -> Path:
    folder = root / "[Test] 戀上換裝娃娃 第二季 [01-03]"
    folder.mkdir(parents=True, exist_ok=True)
    for n in (1, 2, 3):
        name = f"[Test] 戀上換裝娃娃 第二季 - {n:02d} [1080p]"
        make_video(folder / f"{name}.mkv", tracks=TRACKS, late=1.5 if n == 3 else 0.0)
    write_ass(folder / "[Test] 戀上換裝娃娃 第二季 - 03 [1080p].sc.ass", SIMPLIFIED)
    return folder


def burned(root: Path) -> Path:
    folder = root / "[Test] 戀上換裝娃娃 第二季 [04-05]"
    folder.mkdir(parents=True, exist_ok=True)
    for n in (4, 5):
        plain = make_video(root / f".plain-{n}.mkv", codec="h264", ten_bit=False)
        ass = write_ass(root / f".lines-{n}.ass", TRADITIONAL)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(plain), "-vf", f"subtitles={ass}",
                        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "copy",
                        str(folder / f"[Test] 戀上換裝娃娃 第二季 - {n:02d} [1080p].mkv")], check=True)
        plain.unlink()
        ass.unlink()
    return folder


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--host", default="172.19.0.1")
    parser.add_argument("--port", type=int, default=6893)  # fixed: with port 0, each interface gets its own port
    args = parser.parse_args()
    root = args.folder.resolve()
    session = lt.session({"listen_interfaces": f"0.0.0.0:{args.port}", "enable_dht": False, "enable_lsd": False,
                          "enable_upnp": False, "enable_natpmp": False, "allow_multiple_connections_per_ip": True})
    root.mkdir(parents=True, exist_ok=True)
    seeded = []
    for name, torrent, info_hash in (episode(root), folder_torrent(pack(root)), folder_torrent(burned(root))):
        p = lt.add_torrent_params()
        p.ti = lt.torrent_info(lt.bdecode(torrent))
        p.save_path = str(root)
        p.flags |= lt.torrent_flags.seed_mode
        session.add_torrent(p)
        seeded.append((name, info_hash))
    for name, info_hash in seeded:
        print(f"{name}\n  magnet:?xt=urn:btih:{info_hash}&dn={quote(name)}&x.pe={args.host}:{args.port}", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        session.pause()


if __name__ == "__main__":
    main()
