#!/usr/bin/env python3
"""Persistent per-user Unix socket AI runtime daemon for Alis-Companion.

Keeps heavyweight Python modules, SQLite helpers, FTS5/vector indexes, and MCP
session pools warm across turns while isolating each request's stdout/stderr
streams (`__AQUA_STEP__`, `__AQUA_PROGRESS__`, `__AQUA_SWARM__`, `__AQUA_CURSOR__`)
and cancellation tokens. Automatically exits after idle timeout.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
import fcntl
import gc
import json
import os
from pathlib import Path
import select
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from typing import Any, Callable


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))


def _resolve_host_root(explicit: str = "") -> Path | None:
    """Locate the Alis host directory that provides `scripts/ai`."""
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_root = str(os.environ.get("ALIS_ROOT") or "").strip()
    if env_root:
        candidates.append(Path(env_root))
    cand = SCRIPT_DIR.parents[1]
    xdg_cfg = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    candidates.extend([
        cand,
        cand.parent / "Alis",
        xdg_cfg / "quickshell" / "alis",
        Path("/usr/local/share/quickshell/alis"),
        Path("/usr/share/quickshell/alis"),
    ])
    for probe in candidates:
        try:
            if (probe / "scripts/ai").is_dir():
                return probe
        except OSError:
            continue
    return None


def _ensure_host_ai_on_syspath(explicit: str = "") -> Path | None:
    """Ensure `<alis-host>/scripts/ai` is on `sys.path` and `ALIS_ROOT` is set."""
    host = _resolve_host_root(explicit)
    if host is not None:
        os.environ.setdefault("ALIS_ROOT", str(host))
        ai_dir = str(host / "scripts/ai")
        if ai_dir not in sys.path:
            sys.path.insert(0, ai_dir)
    return host

DEFAULT_IDLE_SEC = 300
MAX_REQUEST_BYTES = 98304
_IDLE_TRIM_DELAY_SEC = 45.0

_TIER_A_MODULES = (
    "local_mind",
    "context_policy",
    "thinking_router",
    "prompt_assembler",
    "permission_store",
    "run_store",
    "agent_intent",
    "agent_clarification",
    "agent_swarm_orchestrator",
    "agent_turn_handlers",
    "agent_runtime",
)

_TIER_B_MODULES = (
    "knowledge_index",
    "nexus_rag",
    "mcp_transport",
    "mcp_client",
    "a2ui_validator",
    "a2ui_builder",
    "a2ui_actions",
    "agent_tool_schemas",
    "scheduler_store",
    "cdp_client",
    "user_profile_store",
)

_CORE_MTIME_FILES = (
    "companion_daemon.py",
    "local_mind.py",
    "agent_runtime.py",
    "context_policy.py",
    "thinking_router.py",
    "prompt_assembler.py",
    "permission_store.py",
    "run_store.py",
    "knowledge_index.py",
    "mcp_transport.py",
    "agent_tool_schemas.py",
    "domain_rag.py",
    "skill_store.py",
    "lmstudio_watchdog.py",
    "a2ui_actions.py",
    "a2ui_builder.py",
    "a2ui_validator.py",
    "desktop_control.py",
    "screen_context.py",
    "scheduler_store.py",
    "cdp_client.py",
    "mcp_client.py",
    "native_host_bridge.py",
    "alis_files_bridge.py",
    "shell_session.py",
    "zen_browser_bridge.py",
    "routine_store.py",
    "gamification_store.py",
    "swarm_store.py",
    "nexus_rag.py",
    "rag_store.py",
    "ambient_commentary.py",
    "tts_stream_player.py",
    "web_tools.py",
    "code_tools.py",
    "wardrobe_catalog.py",
    "process_scope.py",
    "viet_text.py",
    "agent_intent.py",
    "agent_clarification.py",
    "agent_swarm_orchestrator.py",
    "agent_turn_handlers.py",
    "user_profile_store.py",
)
_DAEMON_SCRIPT_PATH = str(Path(__file__).resolve())


def _compute_core_source_mtime() -> int:
    newest = 0
    for fname in _CORE_MTIME_FILES:
        try:
            st = (SCRIPT_DIR / fname).stat()
            if st.st_mtime_ns > newest:
                newest = st.st_mtime_ns
        except OSError:
            continue
    return newest


_DAEMON_SOURCE_MTIME = _compute_core_source_mtime()


def resolve_socket_path() -> Path:
    explicit = str(os.environ.get("ALIS_COMPANION_DAEMON_SOCK") or "").strip()
    if explicit:
        return Path(explicit)
    runtime_dir = str(os.environ.get("XDG_RUNTIME_DIR") or "").strip()
    if runtime_dir:
        base = Path(runtime_dir)
    else:
        base = Path.home() / ".local" / "state" / "quickshell" / "user"
    return base / f"alis-companion-ai-{os.getuid()}.sock"


_STREAM_LOCAL = threading.local()
_MUX_LOCK = threading.Lock()
_ACTIVE_REQUESTS_LOCK = threading.Lock()
_ACTIVE_REQUESTS: dict[str, threading.Event] = {}
_ACTIVE_STREAM_SINKS: dict[str, tuple[Callable[[str], None] | None, Callable[[str], None] | None]] = {}
_IN_FLIGHT_CLIENTS = 0
_TOTAL_REQUESTS = 0
_DAEMON_START_TIME = 0.0
_SHUTDOWN_EVENT = threading.Event()
_WAKEUP_WFD: int | None = None


def _signal_wakeup() -> None:
    wfd = _WAKEUP_WFD
    if wfd is not None:
        try:
            os.write(wfd, b"\x01")
        except OSError:
            pass


def _resolve_active_sink(stream_kind: str) -> Callable[[str], None] | None:
    attr = "stderr_cb" if stream_kind == "stderr" else "stdout_cb"
    cb = getattr(_STREAM_LOCAL, attr, None)
    if cb is not None:
        return cb
    req_id = str(getattr(threading.current_thread(), "_aqua_request_id", "") or "")
    if req_id:
        with _ACTIVE_REQUESTS_LOCK:
            pair = _ACTIVE_STREAM_SINKS.get(req_id)
            if pair is not None:
                return pair[0] if stream_kind == "stderr" else pair[1]
    # Fallback for child worker threads spawned inside a single active request
    with _ACTIVE_REQUESTS_LOCK:
        if len(_ACTIVE_STREAM_SINKS) == 1:
            pair = next(iter(_ACTIVE_STREAM_SINKS.values()))
            return pair[0] if stream_kind == "stderr" else pair[1]
    return None


class _ThreadAwareStreamMux:
    """Line-buffered stream proxy routing writes to the originating request socket."""

    def __init__(self, orig_stream: Any, stream_kind: str) -> None:
        self._orig = orig_stream
        self._kind = stream_kind
        self._buf_local = threading.local()

    @property
    def encoding(self) -> str:
        return getattr(self._orig, "encoding", "utf-8")

    def isatty(self) -> bool:
        return False

    def write(self, data: str | bytes) -> int:
        text = data.decode("utf-8", errors="replace") if isinstance(data, (bytes, bytearray)) else str(data)
        if not text:
            return 0
        cb = _resolve_active_sink(self._kind)
        if cb is None:
            return self._orig.write(text)
        buf = getattr(self._buf_local, "buf", "") + text
        while "\n" in buf:
            line, buf = buf.split("\n", 1)
            try:
                cb(line + "\n")
            except Exception:
                pass
        self._buf_local.buf = buf
        return len(text)

    def flush(self) -> None:
        cb = _resolve_active_sink(self._kind)
        buf = getattr(self._buf_local, "buf", "")
        if cb is not None and buf:
            self._buf_local.buf = ""
            try:
                cb(buf)
            except Exception:
                pass
        elif cb is None:
            try:
                self._orig.flush()
            except Exception:
                pass


@contextmanager
def _bind_request_stream_sinks(
    req_id: str,
    stderr_cb: Callable[[str], None] | None,
    stdout_cb: Callable[[str], None] | None,
    cancel_ev: threading.Event,
    stream_stdout: bool,
):
    prev_stderr = getattr(_STREAM_LOCAL, "stderr_cb", None)
    prev_stdout = getattr(_STREAM_LOCAL, "stdout_cb", None)
    cur_thread = threading.current_thread()
    prev_cancel = getattr(cur_thread, "_aqua_cancel_event", None)
    prev_req_id = getattr(cur_thread, "_aqua_request_id", None)
    prev_json_rpc = getattr(cur_thread, "_aqua_json_rpc_stdout", None)

    _STREAM_LOCAL.stderr_cb = stderr_cb
    _STREAM_LOCAL.stdout_cb = stdout_cb
    cur_thread._aqua_cancel_event = cancel_ev
    cur_thread._aqua_request_id = req_id
    cur_thread._aqua_json_rpc_stdout = not bool(stream_stdout)
    with _ACTIVE_REQUESTS_LOCK:
        _ACTIVE_REQUESTS[req_id] = cancel_ev
        _ACTIVE_STREAM_SINKS[req_id] = (stderr_cb, stdout_cb)
    try:
        yield
    finally:
        # Flush any buffered partial line before clearing sinks
        for stream_obj in (sys.stderr, sys.stdout):
            if isinstance(stream_obj, _ThreadAwareStreamMux):
                stream_obj.flush()
        _STREAM_LOCAL.stderr_cb = prev_stderr
        _STREAM_LOCAL.stdout_cb = prev_stdout
        cur_thread._aqua_cancel_event = prev_cancel
        cur_thread._aqua_request_id = prev_req_id
        if prev_json_rpc is None:
            try:
                delattr(cur_thread, "_aqua_json_rpc_stdout")
            except AttributeError:
                pass
        else:
            cur_thread._aqua_json_rpc_stdout = prev_json_rpc
        with _ACTIVE_REQUESTS_LOCK:
            _ACTIVE_REQUESTS.pop(req_id, None)
            _ACTIVE_STREAM_SINKS.pop(req_id, None)


def _install_stream_muxes() -> None:
    with _MUX_LOCK:
        if not isinstance(sys.stderr, _ThreadAwareStreamMux):
            sys.stderr = _ThreadAwareStreamMux(sys.stderr, "stderr")  # type: ignore[assignment]
        if not isinstance(sys.stdout, _ThreadAwareStreamMux):
            sys.stdout = _ThreadAwareStreamMux(sys.stdout, "stdout")  # type: ignore[assignment]


def _prewarm_modules(include_optional: bool = True) -> list[str]:
    loaded: list[str] = []
    targets = _TIER_A_MODULES + (_TIER_B_MODULES if include_optional else ())
    for mod_name in targets:
        try:
            __import__(mod_name)
            loaded.append(mod_name)
        except Exception:
            pass
    return loaded


def _evict_loaded_module_caches() -> None:
    """Clear read-through disk-backed and TTL caches on already-loaded modules."""
    nexus_mod = sys.modules.get("nexus_rag")
    if nexus_mod is not None:
        try:
            clear_fn = getattr(nexus_mod, "clear_caches", None)
            if callable(clear_fn):
                clear_fn()
            elif hasattr(nexus_mod, "_NEXUS_CACHE_MEMO"):
                nexus_mod._NEXUS_CACHE_MEMO = None
        except Exception:
            pass
    for mod_name, attr_name, lock_attr in (
        ("code_tools", "_DOC_CHUNK_CACHE", None),
        ("agent_runtime", "_ATTACHMENT_CACHE", None),
        ("knowledge_index", "_WARM_EMBED_CACHE", None),
        ("lmstudio_watchdog", "_LOG_CACHE", "_LOG_CACHE_LOCK"),
    ):
        mod = sys.modules.get(mod_name)
        if mod is None:
            continue
        try:
            cache = getattr(mod, attr_name, None)
            if cache is None:
                continue
            lock = getattr(mod, lock_attr, None) if lock_attr else None
            if lock is not None:
                with lock:
                    cache.clear()
            else:
                cache.clear()
        except Exception:
            pass


def _reclaim_idle_memory() -> None:
    _evict_loaded_module_caches()
    cdp_mod = sys.modules.get("cdp_client")
    if cdp_mod is not None and callable(getattr(cdp_mod, "close_cdp_pool", None)):
        try:
            cdp_mod.close_cdp_pool()
        except Exception:
            pass
    try:
        gc.collect()
    except Exception:
        pass
    try:
        libc = ctypes.CDLL("libc.so.6")
        libc.malloc_trim(0)
    except Exception:
        pass


def _verify_peer_uid(conn: socket.socket) -> bool:
    if hasattr(socket, "SO_PEERCRED"):
        try:
            creds = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
            _pid, uid, _gid = struct.unpack("3i", creds)
            return int(uid) == os.getuid()
        except Exception:
            return False
    return True


def _handle_daemon_op(op: str, payload: dict, sock_path: Path, prewarmed: list[str]) -> dict:
    if op == "ping":
        with _ACTIVE_REQUESTS_LOCK:
            active_cnt = len(_ACTIVE_REQUESTS)
        return {
            "ok": True,
            "result": {
                "alive": True,
                "pid": os.getpid(),
                "socket": str(sock_path),
                "activeRequests": active_cnt,
                "scriptPath": _DAEMON_SCRIPT_PATH,
                "sourceMtime": _DAEMON_SOURCE_MTIME,
            },
        }
    if op == "status":
        with _ACTIVE_REQUESTS_LOCK:
            active_ids = list(_ACTIVE_REQUESTS.keys())
        return {
            "ok": True,
            "result": {
                "alive": True,
                "pid": os.getpid(),
                "socket": str(sock_path),
                "uptimeSec": round(max(0.0, time.monotonic() - _DAEMON_START_TIME), 2),
                "totalRequests": _TOTAL_REQUESTS,
                "activeRequests": len(active_ids),
                "activeRequestIds": active_ids,
                "loadedModules": [
                    m for m in (*_TIER_A_MODULES, *_TIER_B_MODULES)
                    if m in sys.modules or m in prewarmed
                ],
                "scriptPath": _DAEMON_SCRIPT_PATH,
                "sourceMtime": _DAEMON_SOURCE_MTIME,
            },
        }
    if op == "cancel_request":
        target_id = str(payload.get("requestId") or "").strip()
        reason = str(payload.get("reason") or "cancelled_by_daemon_client")
        cancelled_reqs: list[str] = []
        with _ACTIVE_REQUESTS_LOCK:
            if target_id:
                ev = _ACTIVE_REQUESTS.get(target_id)
                if ev is not None:
                    ev.set()
                    cancelled_reqs.append(target_id)
            else:
                for rid, ev in _ACTIVE_REQUESTS.items():
                    ev.set()
                    cancelled_reqs.append(rid)
        cancelled_runs: list[str] = []
        try:
            import run_store
            if not target_id:
                cancelled_runs = list(run_store.cancel_active_runs(reason=reason) or [])
            else:
                run_row = run_store.get_run(target_id)
                if isinstance(run_row, dict) and run_row.get("status") in ("running", "awaiting_confirmation"):
                    run_store.finish_run(target_id, status="cancelled", stop_reason=reason, interrupted=True)
                    cancelled_runs.append(target_id)
        except Exception:
            pass
        return {
            "ok": True,
            "result": {
                "cancelled": True,
                "cancelledRequestIds": cancelled_reqs,
                "cancelledRunIds": cancelled_runs,
            },
        }
    if op == "shutdown":
        _SHUTDOWN_EVENT.set()
        _signal_wakeup()
        return {"ok": True, "result": {"shuttingDown": True, "pid": os.getpid()}}
    return {"ok": False, "error": {"code": "invalid_daemon_op", "message": f"Unknown daemonOp: {op}"}}


def _is_non_keepalive_request(parsed: dict) -> bool:
    action = str(parsed.get("action") or "").strip()
    if action == "ambient_commentary":
        return True
    op = str(parsed.get("op") or "").strip().lower()
    if action == "scheduler_action" and op in ("poll_due", "list"):
        return True
    if action == "agent_rules" and op in ("startup_grace", "evaluate", "list"):
        return True
    if action == "gamification_action" and op == "status":
        return True
    if action == "voice_action" and op == "status":
        return True
    return False


def _serve_client(conn: socket.socket, sock_path: Path, prewarmed: list[str], touch_fn: Callable[[], None]) -> None:
    global _TOTAL_REQUESTS, _IN_FLIGHT_CLIENTS
    conn_lock = threading.Lock()

    def _send_obj(obj: dict) -> None:
        line = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
        raw = line.encode("utf-8", errors="replace")
        with conn_lock:
            conn.sendall(raw)

    try:
        if not _verify_peer_uid(conn):
            _send_obj({"ok": False, "error": {"code": "permission_denied", "message": "Peer UID mismatch"}})
            return
        conn.settimeout(300.0)
        buf = bytearray()
        while len(buf) <= MAX_REQUEST_BYTES + 1:
            chunk = conn.recv(4096)
            if not chunk:
                break
            nl_idx = chunk.find(b"\n")
            if nl_idx != -1:
                buf.extend(chunk[:nl_idx])
                break
            buf.extend(chunk)
        if len(buf) > MAX_REQUEST_BYTES:
            _send_obj({"ok": False, "error": {"code": "request_too_large", "message": "Companion request exceeded the limit"}})
            return
        if not buf.strip():
            return
        try:
            parsed = json.loads(buf.decode("utf-8", errors="strict"))
        except Exception:
            _send_obj({"ok": False, "error": {"code": "invalid_request", "message": "Invalid JSON request"}})
            return
        if not isinstance(parsed, dict):
            _send_obj({"ok": False, "error": {"code": "invalid_request", "message": "Request must be a JSON object"}})
            return

        keepalive = not _is_non_keepalive_request(parsed)
        daemon_op = str(parsed.get("daemonOp") or "").strip().lower()
        if daemon_op:
            if daemon_op not in ("shutdown", "status", "ping"):
                touch_fn()
            _send_obj(_handle_daemon_op(daemon_op, parsed, sock_path, prewarmed))
            return
        if keepalive:
            touch_fn()

        exp_mtime = parsed.get("_expectedSourceMtime")
        if exp_mtime is not None:
            try:
                if int(exp_mtime) != _DAEMON_SOURCE_MTIME:
                    _send_obj({
                        "type": "result",
                        "payload": {
                            "ok": False,
                            "error": {
                                "code": "daemon_version_mismatch",
                                "message": "Daemon source version is stale and must restart.",
                            },
                        },
                    })
                    return
            except (TypeError, ValueError):
                pass

        _ensure_host_ai_on_syspath(str(parsed.get("_hostRoot") or ""))
        try:
            import local_mind
        except Exception as exc:
            _send_obj({
                "type": "result",
                "payload": {
                    "ok": False,
                    "error": {
                        "code": "daemon_import_error",
                        "message": f"{type(exc).__name__}: {str(exc)[:140]}",
                    },
                },
            })
            return

        with _ACTIVE_REQUESTS_LOCK:
            _TOTAL_REQUESTS += 1
            req_seq = _TOTAL_REQUESTS
        req_id = str(
            parsed.get("_aqua_request_id")
            or parsed.get("requestId")
            or f"req_{int(time.time() * 1000)}_{req_seq}"
        )
        cancel_ev = threading.Event()
        stream_stdout = bool(parsed.get("streamStdout"))

        def _stderr_cb(line: str) -> None:
            try:
                _send_obj({"type": "stderr", "line": line})
            except OSError:
                cancel_ev.set()

        def _stdout_cb(line: str) -> None:
            try:
                _send_obj({"type": "stdout", "line": line})
            except OSError:
                cancel_ev.set()

        with _bind_request_stream_sinks(req_id, _stderr_cb, _stdout_cb, cancel_ev, stream_stdout):
            try:
                res = local_mind.dispatch(parsed)
                envelope = {"ok": True, "result": res}
            except local_mind.journal_errors() as exc:
                envelope = {"ok": False, "error": {"code": exc.code, "message": str(exc)[:160]}}
            except OSError:
                envelope = {"ok": False, "error": {"code": "file_unavailable", "message": "Configured local file is unavailable"}}
            except (ValueError, TypeError, KeyError, UnicodeError):
                envelope = {"ok": False, "error": {"code": "invalid_request", "message": "Invalid companion data"}}
            except Exception as exc:
                envelope = {
                    "ok": False,
                    "error": {
                        "code": "daemon_dispatch_error",
                        "message": f"{type(exc).__name__}: {str(exc)[:140]}",
                    },
                }

        if keepalive:
            touch_fn()
        _send_obj({"type": "result", "payload": envelope})
    except OSError:
        pass
    finally:
        try:
            conn.close()
        except OSError:
            pass
        with _ACTIVE_REQUESTS_LOCK:
            _IN_FLIGHT_CLIENTS = max(0, _IN_FLIGHT_CLIENTS - 1)
        _signal_wakeup()


def _parent_alive(parent_pid: int | None) -> bool:
    if parent_pid is None or parent_pid <= 1:
        return True
    try:
        os.kill(parent_pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    try:
        stat_txt = Path(f"/proc/{parent_pid}/stat").read_text(encoding="utf-8", errors="replace")
        rp = stat_txt.rfind(")")
        if rp >= 0 and stat_txt[rp + 1 :].lstrip().split(" ", 1)[0] == "Z":
            return False
    except OSError:
        pass
    return True


def _install_signal_handlers() -> None:
    def _handle_term(_signum: int, _frame: Any) -> None:
        _SHUTDOWN_EVENT.set()
        _signal_wakeup()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _handle_term)
        except Exception:
            pass


def _open_wakeup_pipe() -> tuple[int, int]:
    try:
        return os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
    except AttributeError:
        rfd, wfd = os.pipe()
        os.set_blocking(rfd, False)
        os.set_blocking(wfd, False)
        return rfd, wfd


def run_daemon(
    sock_path: Path | None = None,
    idle_sec: int | None = None,
    parent_pid: int | None = None,
    host_root: str | None = None,
) -> int:
    """Start the Unix-domain companion daemon and block until idle or shutdown."""
    global _DAEMON_START_TIME, _WAKEUP_WFD, _IN_FLIGHT_CLIENTS
    _SHUTDOWN_EVENT.clear()
    _IN_FLIGHT_CLIENTS = 0
    wakeup_rfd: int | None = None
    wakeup_wfd: int | None = None
    srv: socket.socket | None = None
    bound_ino: int | None = None
    workers: list[threading.Thread] = []
    pidfd: int | None = None
    target_sock = Path(sock_path) if sock_path else resolve_socket_path()

    try:
        wakeup_rfd, wakeup_wfd = _open_wakeup_pipe()
        _WAKEUP_WFD = wakeup_wfd
        _install_signal_handlers()
        _ensure_host_ai_on_syspath(str(host_root or ""))
        _DAEMON_START_TIME = time.monotonic()
        eff_parent_pid = parent_pid
        if eff_parent_pid is None:
            raw_parent = str(os.environ.get("ALIS_PARENT_PID") or "").strip()
            if raw_parent.isdigit():
                eff_parent_pid = int(raw_parent)
        if eff_parent_pid is not None and eff_parent_pid == os.getpid():
            eff_parent_pid = None
        if eff_parent_pid is not None and eff_parent_pid > 1:
            os.environ["ALIS_PARENT_PID"] = str(eff_parent_pid)
        target_sock.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        eff_idle = max(
            1,
            int(idle_sec if idle_sec is not None else (os.environ.get("ALIS_COMPANION_DAEMON_IDLE_SEC") or DEFAULT_IDLE_SEC)),
        )

        _install_stream_muxes()
        prewarmed = _prewarm_modules(include_optional=False)

        try:
            target_sock.unlink(missing_ok=True)
        except OSError:
            pass

        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        last_active = time.monotonic()
        trimmed_since_active = False
        active_lock = threading.Lock()
        parent_already_gone = False

        if eff_parent_pid is not None and eff_parent_pid > 1:
            try:
                pidfd = os.pidfd_open(eff_parent_pid, 0)
            except ProcessLookupError:
                parent_already_gone = True
            except (AttributeError, OSError):
                pidfd = None

        def _touch() -> None:
            nonlocal last_active, trimmed_since_active
            with active_lock:
                last_active = time.monotonic()
                trimmed_since_active = False

        srv.bind(str(target_sock))
        os.chmod(target_sock, 0o600)
        try:
            bound_ino = target_sock.stat().st_ino
        except OSError:
            bound_ino = None
        srv.listen(32)
        srv.setblocking(False)

        while not parent_already_gone and not _SHUTDOWN_EVENT.is_set() and _parent_alive(eff_parent_pid):
            workers = [w for w in workers if w.is_alive()]
            mcp_next: float | None = None
            mcp_mod = sys.modules.get("mcp_transport")
            if mcp_mod is not None:
                try:
                    mcp_mod.evict_idle_sessions()
                    mcp_next = mcp_mod.next_eviction_delay_sec()
                except Exception:
                    mcp_next = None

            with _ACTIVE_REQUESTS_LOCK:
                busy = len(_ACTIVE_REQUESTS) > 0 or _IN_FLIGHT_CLIENTS > 0
            with active_lock:
                idle_elapsed = time.monotonic() - last_active
                need_idle_trim = not busy and not trimmed_since_active
            if need_idle_trim and idle_elapsed >= _IDLE_TRIM_DELAY_SEC:
                _reclaim_idle_memory()
                with active_lock:
                    trimmed_since_active = True
                    need_idle_trim = False
            remaining_idle = max(0.0, eff_idle - idle_elapsed)
            if not busy and remaining_idle <= 0.0:
                break

            if busy:
                timeout: float | None = mcp_next
            else:
                timeout = remaining_idle if mcp_next is None else min(remaining_idle, mcp_next)
                if need_idle_trim:
                    trim_wait = max(0.0, _IDLE_TRIM_DELAY_SEC - idle_elapsed)
                    timeout = min(timeout, trim_wait)
            if pidfd is None and eff_parent_pid is not None and eff_parent_pid > 1:
                timeout = 1.0 if timeout is None else min(timeout, 1.0)

            rlist: list[Any] = [srv, wakeup_rfd]
            if pidfd is not None:
                rlist.append(pidfd)
            try:
                readable, _, _ = select.select(rlist, [], [], timeout)
            except OSError:
                break

            if wakeup_rfd in readable:
                try:
                    while os.read(wakeup_rfd, 256):
                        pass
                except (BlockingIOError, OSError):
                    pass
            if pidfd is not None and pidfd in readable:
                break
            if _SHUTDOWN_EVENT.is_set():
                break
            if srv in readable:
                try:
                    conn, _ = srv.accept()
                except BlockingIOError:
                    continue
                except OSError:
                    break
                t = threading.Thread(
                    target=_serve_client,
                    args=(conn, target_sock, prewarmed, _touch),
                    daemon=True,
                )
                with _ACTIVE_REQUESTS_LOCK:
                    _IN_FLIGHT_CLIENTS += 1
                try:
                    t.start()
                except Exception:
                    with _ACTIVE_REQUESTS_LOCK:
                        _IN_FLIGHT_CLIENTS = max(0, _IN_FLIGHT_CLIENTS - 1)
                    try:
                        conn.close()
                    except OSError:
                        pass
                    raise
                workers.append(t)
    finally:
        with _ACTIVE_REQUESTS_LOCK:
            active_cancel_evs = list(_ACTIVE_REQUESTS.values())
        for cancel_ev in active_cancel_evs:
            try:
                cancel_ev.set()
            except Exception:
                pass
        for w in workers:
            if w.is_alive():
                w.join(timeout=1.5)
        mcp_mod = sys.modules.get("mcp_transport")
        if mcp_mod is not None:
            try:
                mcp_mod.close_all_sessions()
            except Exception:
                pass
        cdp_mod = sys.modules.get("cdp_client")
        if cdp_mod is not None and callable(getattr(cdp_mod, "close_cdp_pool", None)):
            try:
                cdp_mod.close_cdp_pool()
            except Exception:
                pass
        _WAKEUP_WFD = None
        if pidfd is not None:
            try:
                os.close(pidfd)
            except OSError:
                pass
        for fd in (wakeup_rfd, wakeup_wfd):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
        if srv is not None:
            try:
                srv.close()
            except OSError:
                pass
        if bound_ino is not None:
            try:
                if target_sock.stat().st_ino == bound_ino:
                    target_sock.unlink(missing_ok=True)
            except OSError:
                pass
    return 0


def _raw_socket_call(payload: dict, sock_path: Path, timeout: float = 2.0) -> dict | None:
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(str(sock_path))
        s.sendall(line.encode("utf-8"))
        with s.makefile("r", encoding="utf-8", errors="replace") as reader:
            resp_line = reader.readline()
        if not resp_line:
            return None
        return json.loads(resp_line)


def daemon_status(sock_path: Path | None = None, timeout: float = 0.6) -> dict:
    target = Path(sock_path) if sock_path else resolve_socket_path()
    if not target.exists():
        return {"alive": False, "socket": str(target)}
    try:
        resp = _raw_socket_call({"daemonOp": "status"}, target, timeout=timeout)
        if isinstance(resp, dict) and resp.get("ok") and isinstance(resp.get("result"), dict):
            return dict(resp["result"])
    except Exception:
        pass
    return {"alive": False, "socket": str(target)}


def is_daemon_running(sock_path: Path | None = None, timeout: float = 0.4) -> bool:
    target = Path(sock_path) if sock_path else resolve_socket_path()
    if not target.exists():
        return False
    try:
        resp = _raw_socket_call({"daemonOp": "ping"}, target, timeout=timeout)
        if not (isinstance(resp, dict) and resp.get("ok") and isinstance(resp.get("result"), dict)):
            return False
        res = resp["result"]
        if not res.get("alive"):
            return False
        if res.get("scriptPath") and str(res.get("scriptPath")) != _DAEMON_SCRIPT_PATH:
            return False
        if res.get("sourceMtime") is not None and int(res.get("sourceMtime")) != _compute_core_source_mtime():
            return False
        return True
    except Exception:
        return False


def shutdown_daemon(sock_path: Path | None = None, timeout: float = 1.5) -> bool:
    target = Path(sock_path) if sock_path else resolve_socket_path()
    if not target.exists():
        return False
    stopped = False
    try:
        resp = _raw_socket_call({"daemonOp": "shutdown"}, target, timeout=timeout)
        stopped = bool(isinstance(resp, dict) and resp.get("ok"))
    except Exception:
        pass
    deadline = time.monotonic() + min(1.5, timeout)
    while target.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    try:
        target.unlink(missing_ok=True)
    except OSError:
        pass
    return stopped


def cancel_daemon_request(request_id: str = "", reason: str = "cancelled_by_user", sock_path: Path | None = None) -> dict | None:
    target = Path(sock_path) if sock_path else resolve_socket_path()
    if not target.exists():
        return None
    try:
        return _raw_socket_call(
            {"daemonOp": "cancel_request", "requestId": request_id, "reason": reason},
            target,
            timeout=2.0,
        )
    except Exception:
        return None


def ensure_daemon_running(
    sock_path: Path | None = None,
    timeout: float = 5.0,
    host_root: str | None = None,
) -> bool:
    target = Path(sock_path) if sock_path else resolve_socket_path()
    if is_daemon_running(target):
        return True
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock_path = target.with_suffix(".lock")
    with open(lock_path, "a+", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        try:
            if is_daemon_running(target):
                return True
            if target.exists():
                shutdown_daemon(target, timeout=1.0)
            env = dict(os.environ)
            env["ALIS_COMPANION_DAEMON_SOCK"] = str(target)
            spawn_cmd = [sys.executable, str(Path(__file__).resolve()), "--daemon"]
            resolved_host = _resolve_host_root(str(host_root or ""))
            if resolved_host is not None:
                env["ALIS_ROOT"] = str(resolved_host)
                spawn_cmd.extend(["--host-root", str(resolved_host)])
            parent_pid_env = str(env.get("ALIS_PARENT_PID") or "").strip()
            if parent_pid_env.isdigit():
                cand_pid = int(parent_pid_env)
                if cand_pid > 1 and cand_pid != os.getpid() and _parent_alive(cand_pid):
                    spawn_cmd.extend(["--parent-pid", str(cand_pid)])
                else:
                    env.pop("ALIS_PARENT_PID", None)
            elif parent_pid_env:
                env.pop("ALIS_PARENT_PID", None)
            subprocess.Popen(
                spawn_cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                start_new_session=True,
                close_fds=True,
            )
            deadline = time.monotonic() + max(0.5, float(timeout))
            while time.monotonic() < deadline:
                if is_daemon_running(target, timeout=0.35):
                    return True
                time.sleep(0.04)
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
    return False


def _exchange_daemon_request(
    raw: bytes,
    target: Path,
    timeout: float,
    on_stderr: Callable[[str], None] | None,
    on_stdout: Callable[[str], None] | None,
) -> dict:
    sent_request = False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(str(target))
            s.sendall(raw)
            sent_request = True
            with s.makefile("r", encoding="utf-8", errors="replace") as reader:
                for line in reader:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        msg = json.loads(stripped)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(msg, dict):
                        continue
                    mtype = msg.get("type")
                    if mtype == "stderr":
                        err_line = str(msg.get("line") or "")
                        if on_stderr is not None:
                            on_stderr(err_line)
                        else:
                            sys.stderr.write(err_line)
                            sys.stderr.flush()
                    elif mtype == "stdout":
                        out_line = str(msg.get("line") or "")
                        if on_stdout is not None:
                            on_stdout(out_line)
                        else:
                            sys.stdout.write(out_line)
                            sys.stdout.flush()
                    elif mtype == "result" and isinstance(msg.get("payload"), dict):
                        return msg["payload"]
                    elif "ok" in msg:
                        return msg
    except TimeoutError as exc:
        if sent_request:
            raise RuntimeError("daemon_timeout") from exc
        raise
    except (ConnectionRefusedError, FileNotFoundError):
        raise
    except OSError as exc:
        if sent_request:
            raise RuntimeError("daemon_eof") from exc
        raise
    raise RuntimeError("daemon_eof")


def call_via_daemon(
    payload: dict,
    sock_path: Path | None = None,
    *,
    auto_start: bool = True,
    timeout: float = 240.0,
    on_stderr: Callable[[str], None] | None = None,
    on_stdout: Callable[[str], None] | None = None,
) -> dict:
    """Send a companion dispatch payload through the Unix-socket daemon and stream events."""
    target = Path(sock_path) if sock_path else resolve_socket_path()
    req_payload = dict(payload) if isinstance(payload, dict) else {}
    req_payload.setdefault("_expectedSourceMtime", _compute_core_source_mtime())
    wire = json.dumps(req_payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    raw = wire.encode("utf-8")
    if len(raw) > MAX_REQUEST_BYTES:
        return {"ok": False, "error": {"code": "request_too_large", "message": "Companion request exceeded the limit"}}

    host_arg = str(req_payload.get("_hostRoot") or "").strip() or None
    for attempt in range(2):
        try:
            resp = _exchange_daemon_request(raw, target, timeout, on_stderr, on_stdout)
            err_code = str(((resp.get("error") or {}).get("code") or "")) if isinstance(resp, dict) else ""
            if err_code in ("daemon_version_mismatch", "daemon_import_error") and auto_start and attempt == 0:
                shutdown_daemon(target, timeout=1.0)
                if ensure_daemon_running(target, host_root=host_arg):
                    continue
            return resp
        except RuntimeError as exc:
            if str(exc) in ("daemon_eof", "daemon_timeout"):
                raise RuntimeError(str(exc)) from exc
            raise
        except (ConnectionRefusedError, FileNotFoundError):
            if auto_start and attempt == 0:
                if ensure_daemon_running(target, host_root=host_arg):
                    continue
            raise
        except OSError as exc:
            raise RuntimeError("daemon_unavailable") from exc
    raise RuntimeError("daemon_unavailable")


def run_daemon_cli(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    idle_sec: int | None = None
    sock_path: Path | None = None
    parent_pid: int | None = None
    host_root: str | None = None
    if "--idle-sec" in args:
        idx = args.index("--idle-sec")
        if idx + 1 < len(args):
            try:
                idle_sec = int(args[idx + 1])
            except ValueError:
                pass
    if "--socket" in args:
        idx = args.index("--socket")
        if idx + 1 < len(args):
            sock_path = Path(args[idx + 1])
    if "--parent-pid" in args:
        idx = args.index("--parent-pid")
        if idx + 1 < len(args):
            try:
                parent_pid = int(args[idx + 1])
            except ValueError:
                pass
    if "--host-root" in args:
        idx = args.index("--host-root")
        if idx + 1 < len(args) and args[idx + 1]:
            host_root = str(args[idx + 1])
    _ensure_host_ai_on_syspath(str(host_root or ""))
    return run_daemon(sock_path=sock_path, idle_sec=idle_sec, parent_pid=parent_pid, host_root=host_root)


if __name__ == "__main__":
    raise SystemExit(run_daemon_cli(sys.argv[1:]))
