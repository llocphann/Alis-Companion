#!/usr/bin/env python3
"""Focused silent regression tests for Companion daemon parent-PID lifecycle,
thinking_router daemon parent propagation, deduplicated LM Studio watchdog,
and nexus_rag legacy config fallback.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
AQUA_DIR = ROOT / "scripts" / "aqua"
ALIS_ROOT = Path(os.environ.get("ALIS_ROOT") or (ROOT.parent / "Alis")).resolve()
if str(AQUA_DIR) not in sys.path:
    sys.path.insert(0, str(AQUA_DIR))

import companion_daemon
import lmstudio_watchdog
import local_mind
import nexus_rag
import thinking_router


class TestCompanionDaemonLifecycleAndWatchdog(unittest.TestCase):
    def test_daemon_survives_ephemeral_daemon_call_and_exits_on_real_parent_death(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aqua-parent-pid-") as tmp:
            tmp_path = Path(tmp)
            rt_dir = tmp_path / "run"
            rt_dir.mkdir(parents=True, exist_ok=True)
            sock_path = rt_dir / f"alis-companion-ai-test-{os.getpid()}.sock"

            env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("ALIS_PARENT_PID", "ALIS_COMPANION_NO_DAEMON", "DISPLAY", "WAYLAND_DISPLAY")
            }
            for sub in ("home", "cfg", "state", "cache"):
                (tmp_path / sub).mkdir(parents=True, exist_ok=True)
            env.update({
                "HOME": str(tmp_path / "home"),
                "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
                "XDG_STATE_HOME": str(tmp_path / "state"),
                "XDG_CACHE_HOME": str(tmp_path / "cache"),
                "XDG_RUNTIME_DIR": str(rt_dir),
                "ALIS_COMPANION_DAEMON_SOCK": str(sock_path),
                "ALIS_COMPANION_DAEMON_IDLE_SEC": "60",
            })

            # Simulate long-lived `qs` parent invoking ephemeral `daemon_call.py`
            parent_script = (
                "import json, subprocess, sys, time\n"
                "proc = subprocess.run(\n"
                "    [sys.executable, sys.argv[1], '--host-root', sys.argv[2], '--use-daemon'],\n"
                "    input=json.dumps({'action': 'chat_threads', 'subaction': 'list'}) + '\\n',\n"
                "    text=True, capture_output=True, check=False,\n"
                ")\n"
                "print('CALL_DONE:' + str(proc.returncode) + ':' + proc.stdout.strip(), flush=True)\n"
                "time.sleep(30)\n"
            )
            parent_proc = subprocess.Popen(
                [sys.executable, "-c", parent_script, str(AQUA_DIR / "daemon_call.py"), str(ALIS_ROOT)],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
            try:
                assert parent_proc.stdout is not None
                done_line = parent_proc.stdout.readline().strip()
                self.assertTrue(done_line.startswith("CALL_DONE:0:"), f"daemon_call failed: {done_line}")
                payload = json.loads(done_line.split("CALL_DONE:0:", 1)[1])
                self.assertTrue(payload.get("ok"), payload)

                # Wait > 2.2s AFTER ephemeral daemon_call.py has already exited.
                # Previously, companion_daemon exited within <=1s because ALIS_PARENT_PID
                # pointed at daemon_call.py instead of the live shell parent.
                time.sleep(2.3)
                self.assertTrue(sock_path.exists(), "companion_daemon socket disappeared while real parent is alive")
                self.assertTrue(
                    companion_daemon.is_daemon_running(sock_path, timeout=1.0),
                    "companion_daemon died while real parent is still alive",
                )
                status = companion_daemon.daemon_status(sock_path, timeout=1.0)
                self.assertTrue(status.get("alive"), status)

                # Now kill the real parent process and verify daemon self-terminates cleanly.
                parent_proc.kill()
                parent_proc.wait(timeout=5)
                deadline = time.monotonic() + 4.0
                while time.monotonic() < deadline and sock_path.exists():
                    time.sleep(0.1)
                self.assertFalse(
                    companion_daemon.is_daemon_running(sock_path, timeout=0.4),
                    "companion_daemon stayed alive after real parent died",
                )
            finally:
                if parent_proc.poll() is None:
                    parent_proc.kill()
                    parent_proc.wait(timeout=5)
                if parent_proc.stdout is not None:
                    parent_proc.stdout.close()
                if parent_proc.stderr is not None:
                    parent_proc.stderr.close()
                companion_daemon.shutdown_daemon(sock_path, timeout=1.0)

    def test_thinking_router_daemon_respects_real_parent_pid(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aqua-router-parent-") as tmp:
            tmp_path = Path(tmp)
            rt_dir = tmp_path / "run"
            rt_dir.mkdir(parents=True, exist_ok=True)
            sock_path = rt_dir / "alis-thinking-router.sock"

            parent_proc = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                start_new_session=True,
            )
            daemon_proc = None
            try:
                # Spawn a lightweight thinking_router daemon stub using real _run_daemon loop
                runner = (
                    "import os, sys, pathlib\n"
                    "sys.path.insert(0, sys.argv[1])\n"
                    "import thinking_router as tr\n"
                    "sock = pathlib.Path(sys.argv[2])\n"
                    "tr._paths = lambda: {'socket': sock, 'venv_py': pathlib.Path(sys.executable)}\n"
                    "tr._load_onnx_runtime = lambda: None\n"
                    "tr._infer_ml_onnx_in_process = lambda prompt: {'reasoning': 0.5, 'coding': 0.5, 'tool_use': 0.1, 'creativity': 0.1, 'confidence': 0.9}\n"
                    "raise SystemExit(tr._run_daemon(parent_pid=int(sys.argv[3])))\n"
                )
                env = dict(os.environ, ALIS_THINKING_ROUTER_IDLE_SEC="60")
                daemon_proc = subprocess.Popen(
                    [sys.executable, "-c", runner, str(AQUA_DIR), str(sock_path), str(parent_proc.pid)],
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    start_new_session=True,
                )
                deadline = time.monotonic() + 4.0
                while time.monotonic() < deadline and not sock_path.exists():
                    time.sleep(0.05)
                self.assertTrue(sock_path.exists(), "thinking_router stub socket did not bind")
                self.assertTrue(thinking_router._is_daemon_alive(sock_path))

                # Wait > 2.2s (> 1 accept timeout cycle) while parent is alive
                time.sleep(2.3)
                self.assertIsNone(daemon_proc.poll(), "thinking_router exited prematurely while parent is alive")
                self.assertTrue(thinking_router._is_daemon_alive(sock_path))

                # Kill parent and ensure thinking_router exits cleanly within <= 3.5s
                parent_proc.kill()
                parent_proc.wait(timeout=5)
                rc = daemon_proc.wait(timeout=4.5)
                self.assertEqual(rc, 0)
                self.assertFalse(sock_path.exists(), "thinking_router left stale socket after parent exit")
            finally:
                if parent_proc.poll() is None:
                    parent_proc.kill()
                    parent_proc.wait(timeout=5)
                if daemon_proc is not None:
                    if daemon_proc.poll() is None:
                        daemon_proc.kill()
                        daemon_proc.wait(timeout=5)
                    if daemon_proc.stdout is not None:
                        daemon_proc.stdout.close()
                    if daemon_proc.stderr is not None:
                        daemon_proc.stderr.close()

    def test_lmstudio_watchdog_incremental_tail_and_throttling(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aqua-lms-wd-") as tmp:
            fake_home = Path(tmp)
            log_dir = fake_home / ".lmstudio" / "server-logs" / "2026-11"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_file = log_dir / "2026-11-27.1.log"
            log_file.write_text("[INFO] server starting\n", encoding="utf-8")

            old_home = os.environ.get("HOME")
            try:
                os.environ["HOME"] = str(fake_home)
                self.assertEqual(lmstudio_watchdog.check_lmstudio_log_recent_fit_or_oom_error(), "")
                # Incremental append triggers detection without full rescan
                with log_file.open("a", encoding="utf-8") as fh:
                    fh.write("[ERROR] DeviceLostError: ring gfx timeout\n")
                self.assertEqual(lmstudio_watchdog.check_lmstudio_log_recent_fit_or_oom_error(), "gpu_oom")
                # Subsequent model loaded clears error
                with log_file.open("a", encoding="utf-8") as fh:
                    fh.write("[INFO] llama_server: model loaded\n")
                self.assertEqual(lmstudio_watchdog.check_lmstudio_log_recent_fit_or_oom_error(), "")
                # Truncation / overwrite resets incremental offset cleanly
                log_file.write_text("[WARN] common_fit_params: failed to fit params to free device memory\n", encoding="utf-8")
                self.assertEqual(lmstudio_watchdog.check_lmstudio_log_recent_fit_or_oom_error(), "gpu_fit_failed")
                # In-place overwrite that grows larger on same inode must NOT mix stale "model loaded" prefix
                log_file.write_text("[INFO] llama_server: model loaded\n", encoding="utf-8")
                self.assertEqual(lmstudio_watchdog.check_lmstudio_log_recent_fit_or_oom_error(), "")
                log_file.write_text(
                    "[DEBUG] W common_fit_params: failed to fit params to free device memory\n"
                    + ("[INFO] padding line\n" * 6),
                    encoding="utf-8",
                )
                self.assertEqual(lmstudio_watchdog.check_lmstudio_log_recent_fit_or_oom_error(), "gpu_fit_failed")
            finally:
                if old_home is None:
                    os.environ.pop("HOME", None)
                else:
                    os.environ["HOME"] = old_home

        # Verify steady poll interval is throttled (~1.0s) rather than 150ms
        ticks: list[float] = []
        oom_called = {"v": False}
        ev = lmstudio_watchdog.start_lmstudio_gtt_watchdog(
            kill_fn=lambda only_gdb=False: None,
            mem_fn=lambda: (ticks.append(time.monotonic()) or (8000, 8000)),
            log_fn=lambda _since: "",
            on_oom=lambda: oom_called.__setitem__("v", True),
            poll_interval=0.5,
            initial_delay=0.1,
        )
        try:
            time.sleep(0.85)
        finally:
            ev.set()
        self.assertFalse(oom_called["v"])
        # At 0.1s initial + 0.5s steady, in 0.85s we expect ~2 ticks (not 5-6 like 150ms)
        self.assertGreaterEqual(len(ticks), 1)
        self.assertLessEqual(len(ticks), 3, f"watchdog polled too aggressively: {len(ticks)} ticks")

    def test_nexus_rag_legacy_config_fallback(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aqua-rag-legacy-") as tmp:
            cfg_home = Path(tmp) / "cfg"
            legacy = cfg_home / "illogical-impulse" / "config.json"
            legacy.parent.mkdir(parents=True, exist_ok=True)
            legacy.write_text(json.dumps({"todo": {"nexus": {"vaultPath": "/tmp/example"}}}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(cfg_home)}, clear=False):
                loaded = nexus_rag._load_alis_config()
            self.assertEqual(loaded.get("todo", {}).get("nexus", {}).get("vaultPath"), "/tmp/example")

    def test_daemon_recovers_from_stale_dead_alis_parent_pid(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aqua-stale-ppid-") as tmp:
            tmp_path = Path(tmp)
            rt_dir = tmp_path / "run"
            rt_dir.mkdir(parents=True, exist_ok=True)
            sock_path = rt_dir / f"alis-companion-ai-stale-{os.getpid()}.sock"

            env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("ALIS_COMPANION_NO_DAEMON", "DISPLAY", "WAYLAND_DISPLAY")
            }
            for sub in ("home", "cfg", "state", "cache"):
                (tmp_path / sub).mkdir(parents=True, exist_ok=True)
            env.update({
                "HOME": str(tmp_path / "home"),
                "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
                "XDG_STATE_HOME": str(tmp_path / "state"),
                "XDG_CACHE_HOME": str(tmp_path / "cache"),
                "XDG_RUNTIME_DIR": str(rt_dir),
                "ALIS_COMPANION_DAEMON_SOCK": str(sock_path),
                "ALIS_COMPANION_DAEMON_IDLE_SEC": "60",
                "ALIS_PARENT_PID": "999999",
            })

            parent_script = (
                "import json, subprocess, sys, time\n"
                "proc = subprocess.run(\n"
                "    [sys.executable, sys.argv[1], '--host-root', sys.argv[2], '--use-daemon'],\n"
                "    input=json.dumps({'action': 'chat_threads', 'subaction': 'list'}) + '\\n',\n"
                "    text=True, capture_output=True, check=False,\n"
                ")\n"
                "print('CALL_DONE:' + str(proc.returncode) + ':' + proc.stdout.strip(), flush=True)\n"
                "time.sleep(30)\n"
            )
            parent_proc = subprocess.Popen(
                [sys.executable, "-c", parent_script, str(AQUA_DIR / "daemon_call.py"), str(ALIS_ROOT)],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
            try:
                assert parent_proc.stdout is not None
                t0 = time.monotonic()
                done_line = parent_proc.stdout.readline().strip()
                elapsed = time.monotonic() - t0
                self.assertTrue(done_line.startswith("CALL_DONE:0:"), f"daemon_call failed: {done_line}")
                self.assertLess(elapsed, 4.0, f"stale ALIS_PARENT_PID caused startup stall ({elapsed:.2f}s)")
                time.sleep(2.2)
                self.assertTrue(
                    companion_daemon.is_daemon_running(sock_path, timeout=1.0),
                    "companion_daemon failed to replace stale ALIS_PARENT_PID with live parent",
                )
            finally:
                if parent_proc.poll() is None:
                    parent_proc.kill()
                    parent_proc.wait(timeout=5)
                if parent_proc.stdout is not None:
                    parent_proc.stdout.close()
                if parent_proc.stderr is not None:
                    parent_proc.stderr.close()
                companion_daemon.shutdown_daemon(sock_path, timeout=1.0)

    def test_thinking_router_ensure_daemon_filters_stale_parent_pid(self) -> None:
        captured_cmds: list[list[str]] = []
        captured_envs: list[dict[str, str]] = []

        def fake_popen(cmd, *args, **kwargs):
            captured_cmds.append(list(cmd))
            captured_envs.append(dict(kwargs.get("env") or {}))
            raise OSError("stop-after-capture")

        with tempfile.TemporaryDirectory(prefix="aqua-tr-spawn-") as tmp:
            sock = Path(tmp) / "router.sock"
            live_parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
            try:
                with mock.patch.object(
                    thinking_router,
                    "_paths",
                    return_value={"socket": sock, "venv_py": Path(sys.executable)},
                ), mock.patch.object(thinking_router, "_is_daemon_alive", return_value=False), mock.patch.object(
                    thinking_router.subprocess, "Popen", side_effect=fake_popen
                ):
                    # 1. Dead ALIS_PARENT_PID must NOT be forwarded via --parent-pid or child env
                    with mock.patch.dict(os.environ, {"ALIS_PARENT_PID": "999999"}, clear=False):
                        thinking_router._ensure_daemon_and_query("hello")
                    self.assertEqual(len(captured_cmds), 1)
                    self.assertNotIn("--parent-pid", captured_cmds[0])
                    self.assertNotIn("ALIS_PARENT_PID", captured_envs[0])

                    # 2. Live parent PID MUST be forwarded via --parent-pid and child env
                    with mock.patch.dict(os.environ, {"ALIS_PARENT_PID": str(live_parent.pid)}, clear=False):
                        thinking_router._ensure_daemon_and_query("hello")
                    self.assertEqual(len(captured_cmds), 2)
                    self.assertIn("--parent-pid", captured_cmds[1])
                    idx = captured_cmds[1].index("--parent-pid")
                    self.assertEqual(captured_cmds[1][idx + 1], str(live_parent.pid))
                    self.assertEqual(captured_envs[1].get("ALIS_PARENT_PID"), str(live_parent.pid))
            finally:
                live_parent.kill()
                live_parent.wait(timeout=5)

    def test_oom_kill_bypasses_stale_pid_cache_and_tail_tracks_actual_bytes(self) -> None:
        # Prime PID cache with stale empty lists right now
        with lmstudio_watchdog._PID_CACHE_LOCK:
            lmstudio_watchdog._PID_CACHE_TS = time.monotonic()
            lmstudio_watchdog._PID_CACHE_LLAMA = []
            lmstudio_watchdog._PID_CACHE_GDB = []

        scandir_calls: list[str] = []
        orig_scandir = os.scandir

        def spy_scandir(path):
            scandir_calls.append(str(path))
            return orig_scandir(path)

        with mock.patch("os.scandir", side_effect=spy_scandir), mock.patch("os.kill"):
            # only_gdb=False via local_mind wrapper MUST invalidate cache and rescan /proc
            local_mind._kill_runaway_lmstudio_workers(only_gdb=False)
        self.assertGreaterEqual(
            len(scandir_calls),
            1,
            "OOM abort (only_gdb=False) used stale cached PID list instead of rescanning /proc",
        )

        # Verify _read_tail_incremental advances tail_offset to actual bytes read even if file grows after stat
        with tempfile.TemporaryDirectory(prefix="aqua-tail-race-") as tmp:
            lf = Path(tmp) / "test.log"
            lf.write_bytes(b"A" * 128)
            state: dict = {}
            st1 = lf.stat()
            lmstudio_watchdog._read_tail_incremental(lf, st1, state)
            self.assertEqual(state["tail_offset"], 128)

            # Append 64 bytes, stat (size=192), then append another 48 bytes BEFORE _read_tail_incremental reads
            with lf.open("ab") as fh:
                fh.write(b"B" * 64)
            stale_st = lf.stat()
            self.assertEqual(stale_st.st_size, 192)
            with lf.open("ab") as fh:
                fh.write(b"C" * 48)

            tail = lmstudio_watchdog._read_tail_incremental(lf, stale_st, state)
            self.assertTrue(tail.endswith("C" * 48))
            self.assertEqual(state["tail_offset"], 240)


if __name__ == "__main__":
    unittest.main(verbosity=2)
