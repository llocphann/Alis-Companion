#!/usr/bin/env python3
"""Shared, low-overhead LM Studio GTT/RAM/log watchdog helpers for Alis-Companion.

Deduplicates `/proc` worker inspection, AMD GTT/RAM queries, incremental log-tail
reading (by inode + byte offset + cached directory mtimes), and throttled OOM
protection across `local_mind.py` and `agent_runtime.py`.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import signal
import threading
import time
from typing import Callable

_TS_RE = re.compile(r"\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]")
_TAIL_WINDOW_BYTES = 24576
_PID_SCAN_TTL_SEC = 2.0
_DIR_RESCAN_TTL_SEC = 5.0

_GTT_PATHS_LOCK = threading.Lock()
_CACHED_GTT_PATHS: tuple[Path, Path] | None = None
_CACHED_GTT_PROBED = False

_PID_CACHE_LOCK = threading.Lock()
_PID_CACHE_TS = 0.0
_PID_CACHE_LLAMA: list[int] = []
_PID_CACHE_GDB: list[int] = []

_LOG_CACHE_LOCK = threading.Lock()
_LOG_CACHE: dict[str, dict] = {}


def get_system_and_gpu_memory_mb() -> tuple[int, int]:
    """Return (mem_available_mb, amdgpu_gtt_free_mb) from /proc/meminfo and /sys/class/drm."""
    global _CACHED_GTT_PATHS, _CACHED_GTT_PROBED
    mem_avail_mb = 16384
    gtt_free_mb = 16384
    try:
        with open("/proc/meminfo", "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        mem_avail_mb = int(parts[1]) // 1024
                    break
    except OSError:
        pass

    gtt_paths: tuple[Path, Path] | None = None
    with _GTT_PATHS_LOCK:
        if not _CACHED_GTT_PROBED:
            _CACHED_GTT_PROBED = True
            try:
                drm_root = Path("/sys/class/drm")
                if drm_root.is_dir():
                    for card_dir in sorted(drm_root.iterdir(), key=lambda p: p.name):
                        if not card_dir.name.startswith("card") or "-" in card_dir.name:
                            continue
                        dev_dir = card_dir / "device"
                        gtt_tot_f = dev_dir / "mem_info_gtt_total"
                        gtt_used_f = dev_dir / "mem_info_gtt_used"
                        if gtt_tot_f.is_file() and gtt_used_f.is_file():
                            _CACHED_GTT_PATHS = (gtt_tot_f, gtt_used_f)
                            break
            except OSError:
                pass
        gtt_paths = _CACHED_GTT_PATHS

    if gtt_paths is not None:
        try:
            gtt_tot = int(gtt_paths[0].read_text(encoding="utf-8").strip() or "0")
            gtt_used = int(gtt_paths[1].read_text(encoding="utf-8").strip() or "0")
            if gtt_tot > 0:
                gtt_free_mb = max(0, (gtt_tot - gtt_used) // (1024 * 1024))
        except OSError:
            with _GTT_PATHS_LOCK:
                _CACHED_GTT_PROBED = False
                _CACHED_GTT_PATHS = None
        except ValueError:
            pass
    return mem_avail_mb, gtt_free_mb


_LMSTUDIO_MARKERS = ("lmstudio", ".lmstudio", "lm-studio", "lm_studio")


def _is_lmstudio_llama_cmdline(cmdline: str, *, is_gdb: bool = False) -> bool:
    """Return True only when a llama worker executable (or gdb targeting it) clearly belongs to LM Studio."""
    raw = str(cmdline or "")
    if not raw.strip():
        return False
    low_full = raw.replace("\x00", " ").lower()
    if "ollama" in low_full:
        return False
    if is_gdb:
        return any(marker in low_full for marker in _LMSTUDIO_MARKERS)
    # Require the executable itself (argv[0]) to belong to LM Studio so standalone user
    # `llama-server -m ~/.lmstudio/models/...` is never misidentified and killed.
    argv0 = (raw.split("\x00", 1)[0] if "\x00" in raw else raw.strip().split()[0]).lower()
    return any(marker in argv0 for marker in _LMSTUDIO_MARKERS)


def find_lmstudio_worker_pids(
    cache_ttl_sec: float = _PID_SCAN_TTL_SEC,
    force_refresh: bool = False,
) -> tuple[list[int], list[int]]:
    """Return (llama_server_pids, gdb_pids) owned by current UID with short TTL caching."""
    global _PID_CACHE_TS, _PID_CACHE_LLAMA, _PID_CACHE_GDB
    now = time.monotonic()
    if not force_refresh and cache_ttl_sec > 0.0:
        with _PID_CACHE_LOCK:
            if _PID_CACHE_TS > 0.0 and (now - _PID_CACHE_TS) < cache_ttl_sec:
                return list(_PID_CACHE_LLAMA), list(_PID_CACHE_GDB)

    llama_pids: list[int] = []
    gdb_pids: list[int] = []
    uid = os.getuid()
    try:
        with os.scandir("/proc") as entries:
            for entry in entries:
                name = entry.name
                if not name.isdigit():
                    continue
                try:
                    if entry.stat(follow_symlinks=False).st_uid != uid:
                        continue
                    with open(f"/proc/{name}/comm", "rb") as cf:
                        comm = cf.read(64).decode("utf-8", errors="replace").strip().lower()
                    if "llama" in comm:
                        with open(f"/proc/{name}/cmdline", "rb") as cmdf:
                            cmdline = cmdf.read(4096).decode("utf-8", errors="replace")
                        if _is_lmstudio_llama_cmdline(cmdline, is_gdb=False):
                            llama_pids.append(int(name))
                    elif comm == "gdb":
                        with open(f"/proc/{name}/cmdline", "rb") as cmdf:
                            cmdline = cmdf.read(4096).decode("utf-8", errors="replace")
                        if _is_lmstudio_llama_cmdline(cmdline, is_gdb=True):
                            gdb_pids.append(int(name))
                except OSError:
                    continue
    except OSError:
        return llama_pids, gdb_pids

    with _PID_CACHE_LOCK:
        _PID_CACHE_TS = now
        _PID_CACHE_LLAMA = list(llama_pids)
        _PID_CACHE_GDB = list(gdb_pids)
    return llama_pids, gdb_pids


def kill_runaway_lmstudio_workers(
    only_gdb: bool = False,
    finder: Callable[[], tuple[list[int], list[int]]] | None = None,
) -> None:
    """Kill gdb backtrace processes (and optionally runaway llama_server processes) to free GTT/RAM."""
    global _PID_CACHE_TS
    if not only_gdb:
        # Never rely on a stale cached PID scan during an active OOM/GTT abort,
        # even when callers inject a wrapper `finder` for testability.
        with _PID_CACHE_LOCK:
            _PID_CACHE_TS = 0.0
    if finder is not None:
        llama_pids, gdb_pids = finder()
    else:
        llama_pids, gdb_pids = find_lmstudio_worker_pids(force_refresh=not only_gdb)
    targets = gdb_pids if only_gdb else (gdb_pids + llama_pids)
    protected_pids = {1, os.getpid(), os.getppid()}
    for pid in targets:
        if pid in protected_pids or pid <= 1:
            continue
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    if targets:
        with _PID_CACHE_LOCK:
            _PID_CACHE_TS = 0.0


def _locate_newest_log(logs_root: Path, state: dict, now_mono: float) -> tuple[Path | None, os.stat_result | None]:
    """Find the newest `.log` under `logs_root` while caching directory scans by mtime."""
    try:
        root_st = logs_root.stat()
    except OSError:
        state.clear()
        return None, None

    cached_path: Path | None = state.get("newest_path")
    cached_root_mtime = state.get("root_mtime_ns", -1)
    cached_sub_mtimes: dict[str, int] = state.get("sub_mtimes") or {}
    last_full_scan = float(state.get("last_full_scan", 0.0))

    need_full_scan = (
        cached_path is None
        or cached_root_mtime != root_st.st_mtime_ns
        or (now_mono - last_full_scan) >= _DIR_RESCAN_TTL_SEC
    )

    if not need_full_scan and cached_sub_mtimes:
        # Check whether the newest known subdirectory gained/removed files.
        newest_sub = state.get("newest_sub")
        if newest_sub:
            try:
                if os.stat(newest_sub).st_mtime_ns != cached_sub_mtimes.get(newest_sub):
                    need_full_scan = True
            except OSError:
                need_full_scan = True

    if not need_full_scan and cached_path is not None:
        try:
            cur_st = cached_path.stat()
            return cached_path, cur_st
        except OSError:
            need_full_scan = True

    newest_log: Path | None = None
    newest_st: os.stat_result | None = None
    newest_sub_str = ""
    sub_mtimes: dict[str, int] = {}
    cached_sub_newest: dict[str, tuple[int, Path | None, os.stat_result | None]] = state.get("sub_newest") or {}
    next_sub_newest: dict[str, tuple[int, Path | None, os.stat_result | None]] = {}

    try:
        with os.scandir(logs_root) as root_it:
            for sub_entry in root_it:
                if not sub_entry.is_dir():
                    continue
                try:
                    sub_st = sub_entry.stat()
                except OSError:
                    continue
                sub_path = sub_entry.path
                sub_mtimes[sub_path] = sub_st.st_mtime_ns
                prev = cached_sub_newest.get(sub_path)
                # Only re-scan subdirs whose directory mtime changed or that hold the active log.
                if (
                    prev is not None
                    and prev[0] == sub_st.st_mtime_ns
                    and sub_path != state.get("newest_sub")
                    and prev[1] is not None
                ):
                    sub_best_path, sub_best_st = prev[1], prev[2]
                else:
                    sub_best_path = None
                    sub_best_st = None
                    try:
                        with os.scandir(sub_path) as files_it:
                            for lf in files_it:
                                if not lf.name.endswith(".log"):
                                    continue
                                try:
                                    lst = lf.stat()
                                    if sub_best_st is None or lst.st_mtime_ns > sub_best_st.st_mtime_ns:
                                        sub_best_st = lst
                                        sub_best_path = Path(lf.path)
                                except OSError:
                                    continue
                    except OSError:
                        continue
                next_sub_newest[sub_path] = (sub_st.st_mtime_ns, sub_best_path, sub_best_st)
                if sub_best_path is not None and sub_best_st is not None:
                    if newest_st is None or sub_best_st.st_mtime_ns > newest_st.st_mtime_ns:
                        newest_st = sub_best_st
                        newest_log = sub_best_path
                        newest_sub_str = sub_path
    except OSError:
        return None, None

    state["root_mtime_ns"] = root_st.st_mtime_ns
    state["sub_mtimes"] = sub_mtimes
    state["sub_newest"] = next_sub_newest
    state["newest_path"] = newest_log
    state["newest_sub"] = newest_sub_str
    state["last_full_scan"] = now_mono
    return newest_log, newest_st


def _read_tail_incremental(log_path: Path, st: os.stat_result, state: dict) -> str:
    """Read only newly appended bytes when inode matches and file grew; handle truncations safely."""
    path_str = str(log_path)
    ino = st.st_ino
    size = st.st_size
    mtime_ns = st.st_mtime_ns

    if (
        state.get("tail_path") == path_str
        and state.get("tail_ino") == ino
        and state.get("tail_offset") == size
        and state.get("tail_mtime_ns") == mtime_ns
        and isinstance(state.get("tail_text"), str)
    ):
        return state["tail_text"]

    raw_tail: bytes | None = None
    actual_end = size
    prev_bytes = state.get("tail_bytes")
    prev_offset = state.get("tail_offset")
    if (
        state.get("tail_path") == path_str
        and state.get("tail_ino") == ino
        and isinstance(prev_bytes, bytes)
        and isinstance(prev_offset, int)
        and size > prev_offset
        and (size - prev_offset) <= _TAIL_WINDOW_BYTES
    ):
        # Verify the trailing 64 bytes before prev_offset still match so in-place
        # overwrites / copytruncate rotations that grow past prev_offset never mix
        # stale cached bytes with newly written file content.
        verify_len = min(64, prev_offset, len(prev_bytes))
        verify_start = prev_offset - verify_len
        with log_path.open("rb") as fh:
            fh.seek(verify_start, os.SEEK_SET)
            chunk = fh.read(verify_len + _TAIL_WINDOW_BYTES)
        if len(chunk) >= verify_len and (verify_len == 0 or chunk[:verify_len] == prev_bytes[-verify_len:]):
            combined = prev_bytes + chunk[verify_len:]
            raw_tail = combined[-_TAIL_WINDOW_BYTES:]
            actual_end = verify_start + len(chunk)

    if raw_tail is None:
        with log_path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            end_pos = fh.tell()
            read_start = max(0, end_pos - _TAIL_WINDOW_BYTES)
            fh.seek(read_start, os.SEEK_SET)
            raw_tail = fh.read(_TAIL_WINDOW_BYTES)
            actual_end = read_start + len(raw_tail)

    tail_text = raw_tail.decode("utf-8", errors="replace")
    state["tail_path"] = path_str
    state["tail_ino"] = ino
    state["tail_offset"] = actual_end
    state["tail_mtime_ns"] = mtime_ns
    state["tail_bytes"] = raw_tail
    state["tail_text"] = tail_text
    return tail_text


def _has_any_error_needle(text: str, include_load_cancelled: bool) -> bool:
    if (
        "common_fit_params: failed to fit params to free device memory" in text
        or "Not enough memory for command submission" in text
        or "DeviceLostError" in text
        or "failed to allocate buffer" in text
    ):
        return True
    if include_load_cancelled and "Model load request cancelled by client disconnect" in text:
        return True
    return False


def check_lmstudio_log_recent_fit_or_oom_error(
    since_ts: float = 0.0,
    include_load_cancelled: bool = False,
) -> str:
    """Inspect the newest LM Studio server log tail for GPU fit/OOM errors since last load."""
    try:
        logs_root = Path.home() / ".lmstudio" / "server-logs"
        if not logs_root.is_dir():
            return ""
        root_key = str(logs_root)
        now_s = time.time()
        now_mono = time.monotonic()

        with _LOG_CACHE_LOCK:
            state = _LOG_CACHE.setdefault(root_key, {})
            # Keep cache bounded if HOME changes repeatedly in tests.
            if len(_LOG_CACHE) > 16:
                for old_key in list(_LOG_CACHE.keys()):
                    if old_key != root_key:
                        _LOG_CACHE.pop(old_key, None)
                        if len(_LOG_CACHE) <= 16:
                            break
            newest_log, newest_st = _locate_newest_log(logs_root, state, now_mono)
            if newest_log is None or newest_st is None or newest_st.st_mtime < max(since_ts, now_s - 45.0):
                return ""
            tail = _read_tail_incremental(newest_log, newest_st, state)
            newest_mtime = newest_st.st_mtime

        last_loaded_idx = tail.rfind("llama_server: model loaded")
        active_slice = tail[last_loaded_idx:] if last_loaded_idx >= 0 else tail
        if not _has_any_error_needle(active_slice, include_load_cancelled):
            return ""

        if since_ts > 0.0:
            kept_lines: list[str] = []
            has_any_ts = bool(_TS_RE.search(active_slice))
            keep_current = not has_any_ts
            for line in active_slice.splitlines():
                m_ts = _TS_RE.search(line)
                if m_ts:
                    try:
                        line_ts = time.mktime(time.strptime(m_ts.group(1), "%Y-%m-%d %H:%M:%S"))
                        keep_current = line_ts >= (since_ts - 2.0)
                    except ValueError:
                        keep_current = True
                if keep_current:
                    kept_lines.append(line)
            active_slice = "\n".join(kept_lines)

        if "common_fit_params: failed to fit params to free device memory" in active_slice:
            return "gpu_fit_failed"
        if (
            "Not enough memory for command submission" in active_slice
            or "DeviceLostError" in active_slice
            or "failed to allocate buffer" in active_slice
        ):
            return "gpu_oom"
        if (
            include_load_cancelled
            and "Model load request cancelled by client disconnect" in active_slice
            and newest_mtime >= now_s - 15.0
        ):
            return "load_cancelled"
    except OSError:
        pass
    return ""


def start_lmstudio_gtt_watchdog(
    kill_fn: Callable[..., None],
    mem_fn: Callable[[], tuple[int, int]],
    log_fn: Callable[[float], str],
    on_oom: Callable[[], None],
    poll_interval: float = 1.0,
    initial_delay: float = 0.15,
) -> threading.Event:
    """Start a throttled background daemon thread guarding against amdgpu GTT/RAM OOM."""
    stop_event = threading.Event()
    start_ts = time.time()

    def _watch() -> None:
        wait_sec = max(0.05, float(initial_delay))
        steady_sec = max(0.25, float(poll_interval))
        while not stop_event.wait(wait_sec):
            wait_sec = steady_sec
            kill_fn(only_gdb=True)
            mem_avail_mb, gtt_free_mb = mem_fn()
            log_err = log_fn(start_ts - 1.0)
            if (
                gtt_free_mb < 450
                or mem_avail_mb < 512
                or log_err == "gpu_oom"
                or (log_err == "gpu_fit_failed" and gtt_free_mb < 900)
            ):
                on_oom()
                kill_fn(only_gdb=False)
                break

    t = threading.Thread(target=_watch, daemon=True)
    t.start()
    return stop_event
