"""The built-in torrent engine: one libtorrent session in a thread of the app process.

The engine knows torrents by the `torrent.id` of their row and reports back through callbacks; it never
touches the database itself. Writes go with pwrite (`disk_write_mode = 0`): libtorrent's default memory
maps files, which is slow and memory hungry on the CIFS share behind /downloads.
"""
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import libtorrent as lt

log = logging.getLogger(__name__)

ALWAYS_PWRITE = 0


@dataclass
class TorrentStatus:
    torrent_id: int
    state: str  # metadata | queued | downloading | paused | seeding | error
    progress: float
    size_bytes: int
    down_rate: int
    up_rate: int
    uploaded_bytes: int
    peers: int
    seeds: int
    error: str | None
    name: str


@dataclass
class AddRequest:
    torrent_id: int
    save_path: str
    magnet: str | None = None
    torrent_file: bytes | None = None
    fastresume: bytes | None = None
    paused: bool = False
    file_priorities: list[int] | None = None
    # A collection being read: given the file list (index, path, size) once the metadata arrives, says which byte ranges
    # of which files to fetch ({index: [(start, end)]}) and which files whole ([index]); nothing else downloads. Applied in the engine's own
    # thread the moment the metadata lands; until then the torrent is in upload mode, so no piece is asked for. Not all
    # files at 0 instead: the torrent would count as finished as the metadata lands and drop its seeds, which
    # libtorrent then waits about a minute to call again.
    parts_of: Callable[[list[tuple[int, str, int]]], tuple[dict[int, list[tuple[int, int]]], list[int]]] | None = None


class Engine:
    def __init__(self) -> None:
        self.session: lt.session | None = None
        self._ids: dict[str, int] = {}          # info hash (hex) → torrent id
        self._handles: dict[int, lt.torrent_handle] = {}
        self._status: dict[int, TorrentStatus] = {}
        self._parts_of: dict[int, Callable] = {}
        self._flushing: dict[int, list[Callable[[], None]]] = {}  # torrent id → the reports waiting on each flush_cache(), in order
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.on_status: Callable[[list[TorrentStatus]], None] = lambda statuses: None
        self.on_finished: Callable[[int], None] = lambda torrent_id: None
        self.on_resume_data: Callable[[int, bytes], None] = lambda torrent_id, data: None
        self.on_error: Callable[[int, str], None] = lambda torrent_id, message: None
        self.on_file_finished: Callable[[int, int], None] = lambda torrent_id, file_index: None

    # --- lifecycle ---------------------------------------------------------------

    @property
    def version(self) -> str:
        return f"libtorrent {lt.__version__.rsplit('.', 1)[0]}"

    @property
    def running(self) -> bool:
        return self.session is not None and self._thread is not None and self._thread.is_alive()

    def start(self, listen_port: int = 6881, interface: str = "0.0.0.0", max_active_downloads: int = 3,
              download_limit_kbps: int = 0, upload_limit_kbps: int = 0, dht: bool = True) -> None:
        settings = {
            "listen_interfaces": f"{interface}:{listen_port}",
            "user_agent": "AutoAnime/2.0 libtorrent/" + lt.__version__,
            "alert_mask": lt.alert_category.error | lt.alert_category.status | lt.alert_category.storage
            | lt.alert_category.file_progress,
            "disk_write_mode": ALWAYS_PWRITE,
            "enable_dht": dht,
            "enable_lsd": dht,
            "enable_upnp": False,
            "enable_natpmp": False,
            "allow_multiple_connections_per_ip": True,
        }
        self.session = lt.session(settings)
        self.apply_limits(max_active_downloads, download_limit_kbps, upload_limit_kbps)
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="libtorrent", daemon=True)
        self._thread.start()

    def apply_limits(self, max_active_downloads: int, download_limit_kbps: int, upload_limit_kbps: int) -> None:
        if not self.session:
            return
        self.session.apply_settings({
            "active_downloads": max(1, max_active_downloads),
            "active_seeds": 200,
            "active_limit": 250,
            "download_rate_limit": download_limit_kbps * 1024,
            "upload_rate_limit": upload_limit_kbps * 1024,
        })

    @property
    def listen_port(self) -> int | None:
        return self.session.listen_port() if self.session else None

    def stop(self) -> None:
        """Save resume data for every torrent, then close the session."""
        if not self.session:
            return
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        with self._lock:
            handles = [h for h in self._handles.values() if h.is_valid()]
        self.session.pause()
        waiting = 0
        for h in handles:
            if h.status().has_metadata:
                h.save_resume_data(lt.torrent_handle.save_info_dict)
                waiting += 1
        deadline = time.time() + 10
        while waiting > 0 and time.time() < deadline:
            self.session.wait_for_alert(500)
            for a in self.session.pop_alerts():
                if isinstance(a, (lt.save_resume_data_alert, lt.save_resume_data_failed_alert)):
                    waiting -= 1
                    self._handle_alert(a)
        self.session = None
        self._handles.clear()
        self._ids.clear()

    # --- torrents ----------------------------------------------------------------

    def add(self, req: AddRequest) -> str:
        """Add a torrent (from resume data, a .torrent file or a magnet). Returns its info hash."""
        assert self.session, "engine not started"
        if req.fastresume:
            params = lt.read_resume_data(req.fastresume)
        elif req.torrent_file:
            params = lt.add_torrent_params()
            params.ti = lt.torrent_info(lt.bdecode(req.torrent_file))
        elif req.magnet:
            params = lt.parse_magnet_uri(req.magnet)
        else:
            raise ValueError("nothing to add")
        params.save_path = req.save_path
        if req.file_priorities is not None and not req.fastresume:
            params.file_priorities = req.file_priorities
        flags = lt.torrent_flags.auto_managed | lt.torrent_flags.duplicate_is_error
        params.flags = (params.flags | flags) & ~lt.torrent_flags.paused
        if req.paused:
            params.flags = (params.flags | lt.torrent_flags.paused) & ~lt.torrent_flags.auto_managed
        if req.parts_of is not None and not req.fastresume:
            params.flags |= lt.torrent_flags.upload_mode  # the metadata comes, no piece is asked for until the parts are set
        handle = self.session.add_torrent(params)
        info_hash = str(handle.info_hashes().v1)
        with self._lock:
            self._ids[info_hash] = req.torrent_id
            self._handles[req.torrent_id] = handle
            if req.parts_of is not None:
                self._parts_of[req.torrent_id] = req.parts_of
        if req.parts_of is not None and handle.status().has_metadata:
            self._apply_parts(req.torrent_id)
        return info_hash

    def _apply_parts(self, torrent_id: int) -> None:
        with self._lock:
            plan = self._parts_of.pop(torrent_id, None)
        if plan:
            parts, whole = plan(self.file_list(torrent_id))
            self.fetch_parts(torrent_id, parts, whole)
            h = self._handle(torrent_id)
            if h:
                h.unset_flags(lt.torrent_flags.upload_mode)

    def _handle(self, torrent_id: int) -> lt.torrent_handle | None:
        with self._lock:
            h = self._handles.get(torrent_id)
        return h if h is not None and h.is_valid() else None

    def has(self, torrent_id: int) -> bool:
        return self._handle(torrent_id) is not None

    def pause(self, torrent_id: int) -> None:
        h = self._handle(torrent_id)
        if h:
            h.unset_flags(lt.torrent_flags.auto_managed)
            h.pause()
            h.save_resume_data(lt.torrent_handle.save_info_dict)

    def resume(self, torrent_id: int) -> None:
        h = self._handle(torrent_id)
        if h:
            h.set_flags(lt.torrent_flags.auto_managed)
            h.resume()

    def remove(self, torrent_id: int, delete_files: bool) -> None:
        h = self._handle(torrent_id)
        if not h or not self.session:
            return
        with self._lock:
            self._handles.pop(torrent_id, None)
            self._status.pop(torrent_id, None)
            self._flushing.pop(torrent_id, None)
            for k, v in list(self._ids.items()):
                if v == torrent_id:
                    del self._ids[k]
        self.session.remove_torrent(h, lt.session.delete_files if delete_files else 0)

    def files(self, torrent_id: int) -> list[tuple[str, int]]:
        h = self._handle(torrent_id)
        if not h:
            return []
        ti = h.torrent_file()
        if ti is None:
            return []
        fs = ti.layout() if hasattr(ti, "layout") else ti.files()
        return [(fs.file_path(i), fs.file_size(i)) for i in range(fs.num_files())]

    def file_list(self, torrent_id: int) -> list[tuple[int, str, int]]:
        """(libtorrent's file index, path, size) of every real file: the padding files some torrents carry are left out."""
        h = self._handle(torrent_id)
        ti = h.torrent_file() if h else None
        if ti is None:
            return []
        fs = ti.files()
        return [(i, fs.file_path(i), fs.file_size(i)) for i in range(fs.num_files())
                if not fs.file_flags(i) & lt.file_storage.flag_pad_file]

    def has_metadata(self, torrent_id: int) -> bool:
        h = self._handle(torrent_id)
        return bool(h and h.status().has_metadata)

    def metadata(self, torrent_id: int) -> bytes | None:
        """The .torrent of a torrent added from a magnet, once its metadata arrived."""
        h = self._handle(torrent_id)
        ti = h.torrent_file() if h else None
        return bytes(lt.bencode(lt.create_torrent(ti).generate())) if ti else None

    def set_file_priorities(self, torrent_id: int, priorities: list[int]) -> None:
        """0 skips a file, 4 is normal, 7 first. Resets the piece priorities to follow the files."""
        h = self._handle(torrent_id)
        if h:
            h.prioritize_files(priorities)
            h.save_resume_data(lt.torrent_handle.save_info_dict)
            h.force_reannounce()  # peers that left while nothing was wanted come back sooner

    def fetch_parts(self, torrent_id: int, parts: dict[int, list[tuple[int, int]]], whole: list[int]) -> list[int]:
        """Download only the byte ranges `parts[index]` ([start, end)) of those files and the `whole` files, nothing else, by piece
        priorities alone: file priorities stay as they are (not 0), so the pieces land in the files themselves and not
        in libtorrent's hidden .parts file, and no file-priority change (applied later, on the disk thread) resets them.
        Returns the pieces to wait for; calling it again changes nothing."""
        h = self._handle(torrent_id)
        ti = h.torrent_file() if h else None
        if not ti:
            return []
        fs = ti.files()
        wanted: set[int] = set()
        spans = [(i, a, min(b, fs.file_size(i))) for i, ranges in parts.items() for a, b in ranges] + \
            [(i, 0, fs.file_size(i)) for i in whole]
        for i, a, b in spans:
            if b > a:
                wanted.update(range(ti.map_file(i, a, 1).piece, ti.map_file(i, b - 1, 1).piece + 1))
        h.prioritize_pieces([7 if p in wanted else 0 for p in range(ti.num_pieces())])
        return sorted(wanted)

    def file_fraction(self, torrent_id: int, index: int) -> float:
        """How much of one file is on disk, 0–1."""
        h = self._handle(torrent_id)
        ti = h.torrent_file() if h else None
        if not ti or index >= ti.files().num_files() or not ti.files().file_size(index):
            return 0.0
        return h.file_progress()[index] / ti.files().file_size(index)

    def complete_files(self, torrent_id: int) -> list[int]:
        """The indexes of the files already whole on disk."""
        h = self._handle(torrent_id)
        ti = h.torrent_file() if h else None
        if not ti:
            return []
        fs, done = ti.files(), h.file_progress()
        return [i for i in range(fs.num_files()) if fs.file_size(i) > 0 and done[i] >= fs.file_size(i)]

    def have_pieces(self, torrent_id: int, pieces: list[int]) -> bool:
        h = self._handle(torrent_id)
        return bool(h) and all(h.have_piece(p) for p in pieces)

    def save_path(self, torrent_id: int) -> str | None:
        h = self._handle(torrent_id)
        return h.status().save_path if h else None

    def status(self, torrent_id: int) -> TorrentStatus | None:
        with self._lock:
            return self._status.get(torrent_id)

    def statuses(self) -> list[TorrentStatus]:
        with self._lock:
            return list(self._status.values())

    def save_resume(self, torrent_id: int) -> None:
        h = self._handle(torrent_id)
        if h and h.status().has_metadata:
            h.save_resume_data(lt.torrent_handle.save_info_dict)

    # --- alert loop --------------------------------------------------------------

    def _loop(self) -> None:
        last_update = last_save = 0.0
        while not self._stop.is_set() and self.session:
            try:
                self.session.wait_for_alert(500)
                for a in self.session.pop_alerts():
                    self._handle_alert(a)
                now = time.time()
                if now - last_update >= 1:
                    self.session.post_torrent_updates()
                    last_update = now
                if now - last_save >= 60:
                    with self._lock:
                        handles = list(self._handles.values())
                    for h in handles:
                        if h.is_valid() and h.need_save_resume_data():
                            h.save_resume_data(lt.torrent_handle.save_info_dict)
                    last_save = now
            except Exception:  # the loop must survive one bad alert
                log.exception("libtorrent alert loop")

    def _after_writes(self, tid: int, handle: lt.torrent_handle, report: Callable[[], None]) -> None:
        """libtorrent says a torrent or a file is done once its pieces pass the hash check, while its disk thread may
        still be writing them: on the CIFS share behind /downloads the file then reads as zeros, or is not there yet.
        flush_cache() waits for those writes and answers with one cache_flushed_alert per call, in order; the report
        goes then."""
        with self._lock:
            self._flushing.setdefault(tid, []).append(report)
        handle.flush_cache()

    def _id_of(self, handle: lt.torrent_handle) -> int | None:
        try:
            return self._ids.get(str(handle.info_hashes().v1))
        except RuntimeError:
            return None

    def _handle_alert(self, a) -> None:
        if isinstance(a, lt.state_update_alert):
            changed = []
            for st in a.status:
                tid = self._id_of(st.handle)
                if tid is None:
                    continue
                s = self._to_status(tid, st)
                with self._lock:
                    self._status[tid] = s
                changed.append(s)
            if changed:
                self.on_status(changed)
        elif isinstance(a, lt.torrent_finished_alert):
            tid = self._id_of(a.handle)
            if tid is not None:
                a.handle.save_resume_data(lt.torrent_handle.save_info_dict)
                self._after_writes(tid, a.handle, lambda: self.on_finished(tid))
        elif isinstance(a, lt.file_completed_alert):
            tid = self._id_of(a.handle)
            if tid is not None:
                index = int(a.index)
                self._after_writes(tid, a.handle, lambda: self.on_file_finished(tid, index))
        elif isinstance(a, lt.cache_flushed_alert):
            tid = self._id_of(a.handle)
            with self._lock:
                waiting = self._flushing.get(tid) if tid is not None else None
                report = waiting.pop(0) if waiting else None
            if report:
                report()
        elif isinstance(a, lt.metadata_received_alert):
            tid = self._id_of(a.handle)
            if tid is not None:
                self._apply_parts(tid)
            a.handle.save_resume_data(lt.torrent_handle.save_info_dict)
        elif isinstance(a, lt.save_resume_data_alert):
            tid = self._id_of(a.handle)
            if tid is not None:
                self.on_resume_data(tid, bytes(lt.write_resume_data_buf(a.params)))
        elif isinstance(a, (lt.torrent_error_alert, lt.file_error_alert)):
            tid = self._id_of(a.handle)
            if tid is not None:
                self.on_error(tid, a.message())

    def _to_status(self, tid: int, st) -> TorrentStatus:
        S = lt.torrent_status
        paused = bool(st.flags & lt.torrent_flags.paused)
        auto = bool(st.flags & lt.torrent_flags.auto_managed)
        if st.errc.value() != 0:
            state = "error"
        elif paused and not auto:
            state = "paused"
        elif paused and auto:
            state = "seeding" if st.is_seeding or st.is_finished else "queued"
        elif st.state == S.downloading_metadata:
            state = "metadata"
        elif st.is_seeding or st.is_finished or st.state in (S.finished, S.seeding):
            state = "seeding"
        else:
            state = "downloading"
        size = st.total_wanted or (st.handle.torrent_file().total_size() if st.has_metadata and st.handle.torrent_file() else 0)
        return TorrentStatus(
            torrent_id=tid, state=state, progress=float(st.progress), size_bytes=int(size),
            down_rate=int(st.download_payload_rate), up_rate=int(st.upload_payload_rate),
            uploaded_bytes=int(st.all_time_upload),
            peers=int(st.num_peers), seeds=int(st.num_seeds), error=st.errc.message() if st.errc.value() else None,
            name=st.name,
        )


engine = Engine()
