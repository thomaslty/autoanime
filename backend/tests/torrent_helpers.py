"""A real second libtorrent session on 127.0.0.1 that seeds a file made in the test."""
import os
import shutil
import time
from pathlib import Path

import libtorrent as lt


def make_torrent(folder: Path, name: str, size: int = 3 * 1024 * 1024, content: Path | None = None) -> tuple[bytes, str]:
    """A torrent of one file: random bytes, or a copy of `content` (a real video, for the media check)."""
    folder.mkdir(parents=True, exist_ok=True)
    if content is not None:
        shutil.copyfile(content, folder / name)
    else:
        (folder / name).write_bytes(os.urandom(size))
    fs = lt.file_storage()
    lt.add_files(fs, str(folder / name))
    ct = lt.create_torrent(fs, 256 * 1024)
    lt.set_piece_hashes(ct, str(folder))
    data = lt.bencode(ct.generate())
    return data, str(lt.torrent_info(lt.bdecode(data)).info_hashes().v1)


def make_folder_torrent(folder: Path, piece_size: int = 64 * 1024) -> tuple[bytes, str]:
    """A torrent of every file under `folder` (a collection), named after the folder, in sorted path order."""
    fs = lt.file_storage()
    for f in sorted(p for p in folder.rglob("*") if p.is_file()):
        fs.add_file(str(f.relative_to(folder.parent)), f.stat().st_size)
    ct = lt.create_torrent(fs, piece_size, flags=lt.create_torrent.v1_only)  # like dmhy's: v1, no padding files
    lt.set_piece_hashes(ct, str(folder.parent))
    data = lt.bencode(ct.generate())
    return data, str(lt.torrent_info(lt.bdecode(data)).info_hashes().v1)


class Seeder:
    def __init__(self, torrent: bytes, folder: Path):
        self.session = lt.session({"listen_interfaces": "127.0.0.1:0", "enable_dht": False, "enable_lsd": False,
                                   "enable_upnp": False, "enable_natpmp": False, "allow_multiple_connections_per_ip": True})
        p = lt.add_torrent_params()
        p.ti = lt.torrent_info(lt.bdecode(torrent))
        p.save_path = str(folder)
        p.flags |= lt.torrent_flags.seed_mode
        self.handle = self.session.add_torrent(p)
        deadline = time.time() + 10
        while self.session.listen_port() == 0 and time.time() < deadline:
            time.sleep(0.1)

    @property
    def port(self) -> int:
        return self.session.listen_port()

    def magnet(self, info_hash: str, name: str) -> str:
        return f"magnet:?xt=urn:btih:{info_hash}&dn={name}&x.pe=127.0.0.1:{self.port}"

    def close(self):
        if self.session is not None:
            self.session.pause()
            self.session = None
