#!/usr/bin/env python3
"""Focused runtime regression tests for Alis-Companion Wave-2 daemon, socket, CDP, MCP, sandbox, DB, and TTS fixes."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
from unittest import mock

COMP_ROOT = Path(__file__).resolve().parents[1]
AQUA_DIR = COMP_ROOT / "scripts/aqua"
sys.path.insert(0, str(AQUA_DIR))

import cdp_client
import companion_daemon
import desktop_control
import history_store
import learning_store
import mcp_transport
import memory_store
import sandbox_runner
import thinking_router


def test_companion_daemon_inode_and_mcp_lifecycle() -> None:
    with tempfile.TemporaryDirectory(prefix="wave2-daemon-") as tmp:
        sock_path = Path(tmp) / "daemon.sock"
        companion_daemon._SHUTDOWN_EVENT.clear()

        evict_calls = []
        close_calls = []

        orig_evict = mcp_transport.evict_idle_sessions
        orig_close = mcp_transport.close_all_sessions
        mcp_transport.evict_idle_sessions = lambda: (evict_calls.append(1) or 0)
        mcp_transport.close_all_sessions = lambda: close_calls.append(1)

        try:
            t = threading.Thread(
                target=companion_daemon.run_daemon,
                kwargs={"sock_path": sock_path, "idle_sec": 3, "parent_pid": os.getpid()},
                daemon=True,
            )
            t.start()

            # Wait for socket to appear and at least one idle TimeoutError tick (~1s)
            deadline = time.monotonic() + 5.0
            while not sock_path.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            assert sock_path.exists(), "daemon socket was not created"
            orig_ino = sock_path.stat().st_ino

            # Wait for idle TimeoutError tick to invoke evict_idle_sessions
            tick_deadline = time.monotonic() + 3.0
            while not evict_calls and time.monotonic() < tick_deadline:
                time.sleep(0.05)
            assert len(evict_calls) >= 1, "TimeoutError tick did not call mcp_transport.evict_idle_sessions()"

            # Replace socket path with a newer socket (different inode) before stopping old server
            replacement = Path(tmp) / "replacement.sock"
            replacement.write_text("newer-daemon-placeholder", encoding="utf-8")
            os.replace(replacement, sock_path)
            new_ino = sock_path.stat().st_ino
            assert new_ino != orig_ino

            companion_daemon._SHUTDOWN_EVENT.set()
            t.join(timeout=5.0)
            assert not t.is_alive(), "daemon thread failed to stop"
            assert sock_path.exists() and sock_path.stat().st_ino == new_ino, "old daemon unlinked replacement socket inode!"
            assert len(close_calls) >= 1, "daemon finally did not call mcp_transport.close_all_sessions()"
        finally:
            companion_daemon._SHUTDOWN_EVENT.clear()
            mcp_transport.evict_idle_sessions = orig_evict
            mcp_transport.close_all_sessions = orig_close

    print("PASS: companion_daemon inode-guarded unlink + MCP evict/close lifecycle")


def test_thinking_router_peercred_and_bounded_read() -> None:
    class FakePeerSock:
        def __init__(self, uid: int):
            self._uid = uid

        def getsockopt(self, level: int, opt: int, buflen: int) -> bytes:
            return struct.pack("3i", 1234, self._uid, 1000)

    if hasattr(socket, "SO_PEERCRED"):
        assert thinking_router._verify_router_peer_uid(FakePeerSock(os.getuid())) is True
        assert thinking_router._verify_router_peer_uid(FakePeerSock(os.getuid() + 999)) is False

    # Bounded read: valid short line passes; > 65536 bytes rejected cleanly
    s_srv, s_cli = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s_cli.sendall(b'{"action":"ping"}\n')
        line = thinking_router._read_router_line(s_srv, 65536)
        assert line == b'{"action":"ping"}\n'
    finally:
        s_srv.close()
        s_cli.close()

    s_srv, s_cli = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        def _sender():
            try:
                s_cli.sendall(b"x" * 70000)
                s_cli.shutdown(socket.SHUT_WR)
            except OSError:
                pass
        sender = threading.Thread(target=_sender, daemon=True)
        sender.start()
        raised = False
        try:
            thinking_router._read_router_line(s_srv, 65536)
        except ValueError as exc:
            raised = "request_too_large" in str(exc)
        assert raised, "oversized router line was not rejected with request_too_large"
        sender.join(timeout=2.0)
    finally:
        s_srv.close()
        s_cli.close()

    print("PASS: thinking_router SO_PEERCRED + bounded 64KiB socket read")


def _build_unmasked_ws_text_frame(payload: bytes) -> bytes:
    hdr = bytearray([0x81])
    n = len(payload)
    if n < 126:
        hdr.append(n)
    elif n <= 0xFFFF:
        hdr.append(126)
        hdr.extend(struct.pack("!H", n))
    else:
        hdr.append(127)
        hdr.extend(struct.pack("!Q", n))
    return bytes(hdr) + payload


def test_cdp_wall_clock_timeout_under_event_flood() -> None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    port = srv.getsockname()[1]
    srv.listen(4)
    stop_flag = threading.Event()

    def _ws_flood_server() -> None:
        try:
            srv.settimeout(3.0)
            conn, _ = srv.accept()
        except OSError:
            return
        with conn:
            conn.settimeout(2.0)
            req = b""
            while b"\r\n\r\n" not in req:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                req += chunk
            key = ""
            for line in req.decode("latin-1").split("\r\n"):
                if line.lower().startswith("sec-websocket-key:"):
                    key = line.split(":", 1)[1].strip()
            accept = base64.b64encode(
                hashlib.sha1((key + cdp_client._WS_MAGIC).encode("ascii")).digest()
            ).decode("ascii")
            resp = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            ).encode("ascii")
            conn.sendall(resp)
            # Drain incoming client command frame
            try:
                conn.recv(4096)
            except OSError:
                return
            # Continuously flood unrelated CDP events every 25ms (never answering msg_id)
            event_frame = _build_unmasked_ws_text_frame(
                json.dumps({"method": "Network.requestWillBeSent", "params": {"n": 1}}).encode("utf-8")
            )
            while not stop_flag.is_set():
                try:
                    conn.sendall(event_frame)
                except OSError:
                    break
                time.sleep(0.025)

    t = threading.Thread(target=_ws_flood_server, daemon=True)
    t.start()
    started = time.monotonic()
    try:
        try:
            cdp_client.cdp_send_command(f"ws://127.0.0.1:{port}/devtools/page/1", "Runtime.evaluate", {"expression": "1"}, timeout=0.45)
            raise AssertionError("cdp_send_command should have timed out under event flood")
        except cdp_client.CdpError as exc:
            elapsed = time.monotonic() - started
            assert exc.code == "cdp_timeout", f"Unexpected CdpError code: {exc.code}"
            assert elapsed < 1.5, f"CDP timeout took too long under flood: {elapsed:.2f}s"
    finally:
        stop_flag.set()
        srv.close()
        t.join(timeout=2.0)

    # Also verify WebSocket Ping flood inside _recv_ws_message respects the same wall-clock deadline
    srv2 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv2.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv2.bind(("127.0.0.1", 0))
    port2 = srv2.getsockname()[1]
    srv2.listen(4)
    stop_ping = threading.Event()

    def _ws_ping_server() -> None:
        try:
            srv2.settimeout(3.0)
            conn, _ = srv2.accept()
        except OSError:
            return
        with conn:
            conn.settimeout(2.0)
            req = b""
            while b"\r\n\r\n" not in req:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                req += chunk
            key = ""
            for line in req.decode("latin-1").split("\r\n"):
                if line.lower().startswith("sec-websocket-key:"):
                    key = line.split(":", 1)[1].strip()
            accept = base64.b64encode(
                hashlib.sha1((key + cdp_client._WS_MAGIC).encode("ascii")).digest()
            ).decode("ascii")
            conn.sendall((
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            ).encode("ascii"))
            try:
                conn.recv(4096)
            except OSError:
                return
            ping_frame = bytes([0x89, 0x02]) + b"hi"
            while not stop_ping.is_set():
                try:
                    conn.sendall(ping_frame)
                except OSError:
                    break
                time.sleep(0.03)

    t2 = threading.Thread(target=_ws_ping_server, daemon=True)
    t2.start()
    started2 = time.monotonic()
    try:
        try:
            cdp_client.cdp_send_command(f"ws://127.0.0.1:{port2}/devtools/page/1", "Runtime.evaluate", {}, timeout=0.4)
            raise AssertionError("cdp_send_command should have timed out under Ping flood")
        except cdp_client.CdpError as exc:
            elapsed2 = time.monotonic() - started2
            assert exc.code == "cdp_timeout", f"Unexpected CdpError code under Ping flood: {exc.code}"
            assert elapsed2 < 1.2, f"CDP Ping-flood timeout took too long: {elapsed2:.2f}s"
    finally:
        stop_ping.set()
        srv2.close()
        t2.join(timeout=2.0)

    print("PASS: cdp_client enforces wall-clock deadline across noisy CDP event & Ping floods")


def test_sandbox_output_cap_and_reap() -> None:
    # Runaway stdout > 256 KiB should be capped and process group killed/reaped
    res = sandbox_runner.run_user_command(
        [sys.executable, "-c", "import sys; sys.stdout.write('A' * 600000); sys.stdout.flush()"],
        shell=False,
        timeout_sec=5.0,
    )
    assert res["timedOut"] is False
    assert "256 KiB" in res["stderr"], f"Expected truncation notice in stderr, got: {res['stderr'][:200]}"

    # Runaway stderr > 256 KiB must STILL preserve the 256 KiB cap notice within the 8000-char return slice
    res_err = sandbox_runner.run_user_command(
        [sys.executable, "-c", "import sys; sys.stderr.write('E' * 400000); sys.stderr.flush()"],
        shell=False,
        timeout_sec=5.0,
    )
    assert res_err["timedOut"] is False
    assert "256 KiB" in res_err["stderr"], f"Stderr cap notice sliced off! len={len(res_err['stderr'])}"

    # Timeout path reaps cleanly without raising TimeoutExpired
    res_to = sandbox_runner.run_user_command(
        [sys.executable, "-c", "import time; time.sleep(5)"],
        shell=False,
        timeout_sec=0.5,
    )
    assert res_to["timedOut"] is True
    assert res_to["status"] == "timed_out"

    # Background grandchild holding stdout open after direct child exits MUST be killed on timeout
    res_gc = sandbox_runner.run_user_command(
        "sleep 30 & echo $!; exit 0",
        shell=True,
        timeout_sec=0.5,
    )
    assert res_gc["timedOut"] is True
    gc_pid = int(res_gc["stdout"].strip().splitlines()[0])
    time.sleep(0.1)
    still_alive = True
    try:
        os.kill(gc_pid, 0)
    except ProcessLookupError:
        still_alive = False
    if still_alive:
        try:
            os.kill(gc_pid, 9)
        except OSError:
            pass
    assert not still_alive, f"Grandchild pid={gc_pid} survived sandbox_runner timeout!"
    print("PASS: sandbox_runner caps stdout/stderr at 256 KiB and reaps timed-out process groups + grandchildren")


def test_mcp_sigkill_reap_and_evict() -> None:
    # Spawn a subprocess that ignores SIGTERM so close() must escalate to SIGKILL + wait()
    script = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)"
    sess = mcp_transport._StdioSession(("stub",), "stub", [sys.executable, "-c", script], dict(os.environ))
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    sess.proc = proc
    sess.initialized = True
    time.sleep(0.1)  # allow SIGTERM ignore handler to install
    sess.close()
    assert proc.poll() is not None, "MCP SIGKILL child was not reaped (zombie leaked!)"

    # Verify evict_idle_sessions evicts expired pooled sessions
    stale = mcp_transport._StdioSession(("idle_test",), "idle_test", ["true"], {})
    stale.last_used = time.monotonic() - (mcp_transport._IDLE_TTL_SEC + 10.0)
    with mcp_transport._POOL_LOCK:
        mcp_transport._STDIO_POOL[("idle_test",)] = stale
    evicted = mcp_transport.evict_idle_sessions()
    assert evicted >= 1, f"Expected >= 1 idle session evicted, got {evicted}"
    print("PASS: mcp_transport reaps SIGKILL children and evicts idle sessions")


def test_sqlite_connection_closing() -> None:
    with tempfile.TemporaryDirectory(prefix="wave2-sql-") as tmp:
        base = Path(tmp)
        mem_db = base / "memory.sqlite3"
        # Seed a database with an incompatible user_version so connect() raises MemoryError
        raw_conn = sqlite3.connect(mem_db)
        raw_conn.execute("PRAGMA user_version=99")
        raw_conn.commit()
        raw_conn.close()

        closed_flags: list[bool] = []
        real_connect = sqlite3.connect

        class TrackedConn:
            def __init__(self, inner):
                self._inner = inner
                self.closed = False

            def close(self):
                self.closed = True
                closed_flags.append(True)
                return self._inner.close()

            def __getattr__(self, name):
                return getattr(self._inner, name)

        def spy_connect(*args, **kwargs):
            return TrackedConn(real_connect(*args, **kwargs))

        with mock.patch.dict(os.environ, {"ALIS_AQUA_MEMORY_DB": str(mem_db)}):
            with mock.patch.object(memory_store.sqlite3, "connect", side_effect=spy_connect):
                try:
                    memory_store.connect(create=True)
                    raise AssertionError("Expected unknown_schema_version")
                except memory_store.MemoryError as exc:
                    assert "unknown_schema_version" in str(exc)
        assert len(closed_flags) == 1, "memory_store.connect leaked sqlite connection on error"

        # Test history_store closes connection when schema migration raises sqlite3.Error
        hist_db = base / "history.sqlite3"
        closed_flags.clear()
        with mock.patch.dict(os.environ, {"ALIS_AQUA_HISTORY_DB": str(hist_db)}):
            with mock.patch.object(history_store.sqlite3, "connect", side_effect=spy_connect):
                with mock.patch.object(history_store, "_ensure_schema_and_migrate", side_effect=sqlite3.OperationalError("boom")):
                    try:
                        history_store._connect()
                        raise AssertionError("Expected HistoryError")
                    except history_store.HistoryError:
                        pass
        assert len(closed_flags) == 1, "history_store._connect leaked sqlite connection on error"

        # Test learning_store closes connections via contextlib.closing
        closed_flags.clear()
        with mock.patch.object(learning_store.history_store, "path", return_value=mem_db):
            with mock.patch.object(learning_store.sqlite3, "connect", side_effect=spy_connect):
                learning_store._collect_history_trajectories()
        assert len(closed_flags) == 1, "learning_store did not close sqlite connection"

    print("PASS: learning_store, memory_store, and history_store close SQLite connections cleanly")


def test_single_chunk_tts_cleanup_and_wl_copy_timeout() -> None:
    with tempfile.TemporaryDirectory(prefix="wave2-tts-") as tmp:
        state_dir = Path(tmp) / "state"
        bin_dir = Path(tmp) / "bin"
        state_dir.mkdir()
        bin_dir.mkdir()

        # Fake fast player and fake slow wl-copy
        fake_play = bin_dir / "pw-play"
        fake_play.write_text("#!/bin/sh\nsleep 0.05\nexit 0\n", encoding="utf-8")
        fake_play.chmod(0o755)

        fake_espeak = bin_dir / "espeak-ng"
        fake_espeak.write_text(
            "#!/usr/bin/env python3\n"
            "import pathlib, sys\n"
            "out = sys.argv[sys.argv.index('-w') + 1]\n"
            "pathlib.Path(out).write_bytes(b'RIFF' + b'0'*128)\n",
            encoding="utf-8",
        )
        fake_espeak.chmod(0o755)

        with mock.patch.dict(
            os.environ,
            {
                "XDG_STATE_HOME": str(state_dir),
                "ALIS_AQUA_FORCE_REAL_OFFLINE_TTS": "1",
                "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
            },
        ):
            # Test wait=False single-chunk offline TTS cleans up tts_run_* dir after player exits
            res = desktop_control.voice_tts("Hello single chunk.", local_only=True, wait=False)
            assert res["ok"] is True and res["spoken"] is True, res
            run_dir = Path(res["audioPath"]).parent
            assert run_dir.name.startswith("tts_run_"), run_dir
            deadline = time.monotonic() + 3.0
            while run_dir.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            assert not run_dir.exists(), f"Single-chunk TTS temp dir lingered: {run_dir}"

            # Also verify no-player fallback (spawned_proc is None) cleans up tts_run_* immediately
            orig_which = shutil.which
            def _no_players(name, *a, **kw):
                if name in ("pw-play", "paplay", "aplay", "ffplay"):
                    return None
                return orig_which(name, *a, **kw)
            with mock.patch.object(desktop_control.shutil, "which", side_effect=_no_players):
                with mock.patch.object(desktop_control, "_resolve_safe_session_binary", return_value=""):
                    res_np = desktop_control.voice_tts("Hello no player.", local_only=True, wait=False)
                    assert res_np["ok"] is True and res_np["pid"] == 0, res_np
                    run_dir_np = Path(res_np["audioPath"]).parent
                    assert run_dir_np.name.startswith("tts_run_"), run_dir_np
                    assert not run_dir_np.exists(), f"No-player TTS temp dir leaked: {run_dir_np}"

        # Also test wl-copy timeout kills & reaps the hanging child cleanly
        fake_wl_copy = bin_dir / "wl-copy"
        fake_wl_copy.write_text("#!/bin/sh\nsleep 30\n", encoding="utf-8")
        fake_wl_copy.chmod(0o755)
        real_popen = subprocess.Popen
        spawned_wl: list[subprocess.Popen] = []

        def spy_popen(cmd, *args, **kwargs):
            p = real_popen(cmd, *args, **kwargs)
            if isinstance(cmd, list) and cmd and str(cmd[0]).endswith("wl-copy"):
                spawned_wl.append(p)
            return p

        with mock.patch.dict(
            os.environ,
            {
                "WAYLAND_DISPLAY": "wayland-test-only",
                "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
            },
        ):
            with mock.patch.object(desktop_control.subprocess, "Popen", side_effect=spy_popen):
                with mock.patch.object(desktop_control, "_resolve_safe_session_binary", side_effect=lambda n: str(fake_wl_copy) if n == "wl-copy" else None):
                    orig_comm = subprocess.Popen.communicate

                    def fast_timeout_comm(self, input=None, timeout=None):
                        return orig_comm(self, input=input, timeout=min(0.2, timeout or 0.2))

                    with mock.patch.object(subprocess.Popen, "communicate", fast_timeout_comm):
                        desktop_control.manage_desktop("clipboard_set", value="hello")
        assert len(spawned_wl) == 1, "wl-copy test stub was not invoked"
        assert spawned_wl[0].poll() is not None, "timed-out wl-copy child was not killed and reaped!"

    print("PASS: single-chunk TTS tts_run_* cleanup + wl-copy timeout kill/reap")


if __name__ == "__main__":
    test_companion_daemon_inode_and_mcp_lifecycle()
    test_thinking_router_peercred_and_bounded_read()
    test_cdp_wall_clock_timeout_under_event_flood()
    test_sandbox_output_cap_and_reap()
    test_mcp_sigkill_reap_and_evict()
    test_sqlite_connection_closing()
    test_single_chunk_tts_cleanup_and_wl_copy_timeout()
    print("ALL COMPANION WAVE-2 HARDENING CHECKS PASSED")
