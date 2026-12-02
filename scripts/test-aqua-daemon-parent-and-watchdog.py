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
import daemon_call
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

    def test_daemon_call_source_mtime_matches_daemon_and_avoids_cold_fallback(self) -> None:
        self.assertEqual(
            daemon_call._CORE_MTIME_FILES,
            companion_daemon._CORE_MTIME_FILES,
            "daemon_call._CORE_MTIME_FILES drifted from companion_daemon._CORE_MTIME_FILES",
        )
        source_root = Path(os.environ.get("ALIS_COMPANION_SOURCE") or ROOT)
        rust_client_rs = source_root / "native/alis-companiond/src/daemon_client.rs"
        if rust_client_rs.is_file():
            import re as _re
            txt = rust_client_rs.read_text(encoding="utf-8")
            m = _re.search(r"pub const CORE_MTIME_FILES:\s*&\[&str\]\s*=\s*&\[(.*?)\];", txt, _re.S)
            self.assertIsNotNone(m, "CORE_MTIME_FILES constant not found in daemon_client.rs")
            rust_files = tuple(_re.findall(r'"([^"]+)"', m.group(1)))
            self.assertEqual(
                rust_files,
                companion_daemon._CORE_MTIME_FILES,
                "daemon_client.rs CORE_MTIME_FILES drifted from companion_daemon._CORE_MTIME_FILES",
            )
        self.assertEqual(
            daemon_call._compute_core_source_mtime(),
            companion_daemon._compute_core_source_mtime(),
            "daemon_call and companion_daemon computed different source mtimes",
        )

        # Verify warm daemon_call hits the Unix socket directly with ZERO fallback to local_mind.py.
        with tempfile.TemporaryDirectory(prefix="aqua-warm-hit-") as tmp:
            tmp_path = Path(tmp)
            rt_dir = tmp_path / "run"
            rt_dir.mkdir(parents=True, exist_ok=True)
            sock_path = rt_dir / f"alis-companion-ai-warm-{os.getpid()}.sock"
            for sub in ("home", "cfg", "state", "cache"):
                (tmp_path / sub).mkdir(parents=True, exist_ok=True)

            env_patch = {
                "HOME": str(tmp_path / "home"),
                "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
                "XDG_STATE_HOME": str(tmp_path / "state"),
                "XDG_CACHE_HOME": str(tmp_path / "cache"),
                "XDG_RUNTIME_DIR": str(rt_dir),
                "ALIS_COMPANION_DAEMON_SOCK": str(sock_path),
                "ALIS_COMPANION_DAEMON_IDLE_SEC": "30",
            }
            with mock.patch.dict(os.environ, env_patch, clear=False):
                os.environ.pop("ALIS_COMPANION_NO_DAEMON", None)
                try:
                    started = companion_daemon.ensure_daemon_running(sock_path, host_root=str(ALIS_ROOT), timeout=6.0)
                    self.assertTrue(started, "companion_daemon failed to start for warm hit test")

                    import io

                    req_bytes = (json.dumps({"action": "chat_threads", "subaction": "list"}) + "\n").encode("utf-8")
                    fake_stdin = mock.MagicMock()
                    fake_stdin.buffer = io.BytesIO(req_bytes)
                    fake_stdout = io.StringIO()
                    with mock.patch.object(
                        daemon_call,
                        "_fallback_to_local_mind",
                        side_effect=AssertionError("warm daemon_call unexpectedly fell back to cold local_mind.py"),
                    ), mock.patch.object(daemon_call.sys, "stdin", fake_stdin), mock.patch.object(
                        daemon_call.sys, "stdout", fake_stdout
                    ):
                        rc = daemon_call.main(["--host-root", str(ALIS_ROOT), "--use-daemon"])
                    self.assertEqual(rc, 0)
                    payload = json.loads(fake_stdout.getvalue().strip())
                    self.assertTrue(payload.get("ok"), payload)
                finally:
                    companion_daemon.shutdown_daemon(sock_path, timeout=1.5)

    def test_aqua_mind_schedule_rule_guard_stops_idle_polling_runtime(self) -> None:
        qs_bin = shutil.which("qs") or shutil.which("quickshell")
        if not qs_bin:
            self.skipTest("qs binary not installed")
        if not (ALIS_ROOT / "shell.qml").is_file():
            self.skipTest(f"Alis host not found at {ALIS_ROOT}")

        import importlib.util

        spec = importlib.util.spec_from_file_location("val_mod_rules", ROOT / "scripts/validate.py")
        val_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(val_mod)

        with tempfile.TemporaryDirectory(prefix="aqua-schedule-guard-") as tmp:
            tmp_path = Path(tmp)
            if os.environ.get("ALIS_COMPANION_TEST_HOST"):
                staged = Path(os.environ["ALIS_COMPANION_TEST_HOST"]).resolve()
            else:
                staged = val_mod.stage(ALIS_ROOT, tmp_path / "host")
            for sub in ("home", "cfg", "state", "cache", "run"):
                (tmp_path / sub).mkdir(parents=True, exist_ok=True)
            (tmp_path / "run").chmod(0o700)

            shell_qml = staged / "test_schedule_rule_guard.qml"
            shell_qml.write_text(
                """import QtQuick
import Quickshell
import "services"
import "optional/alis-companion/services"
import "modules/common"

ShellRoot {
    id: root
    function fail(msg) {
        console.error("FAIL:", msg)
        Qt.exit(2)
    }
    Timer {
        interval: 80
        running: true
        repeat: false
        onTriggered: {
            try {
            // Bypass the 15s startup delay in evaluateAgentRules so the guard is genuinely exercised
            AquaMind.startedAt = Date.now() - 60000
            AquaMind._startupGraceMarked = true
            AquaMind._agentRulesLoaded = true
            AquaMind.agentRules = []

            if (AquaMind._hasEnabledScheduleRules)
                fail("empty rules reported _hasEnabledScheduleRules=true")
            if (AquaMind._ruleScheduleTimerRunning)
                fail("ruleScheduleTickTimer remained running with zero schedule_time rules")

            // Calling evaluateAgentRules (as offerAutomatic() does every 60s) must NOT spawn agentRuleWorker
            AquaMind.evaluateAgentRules("schedule_time", "", "12:00", "schedule:2026-11-29:12:00")
            if (AquaMind._agentRuleWorkerRunning)
                fail("evaluateAgentRules spawned agentRuleWorker when zero schedule_time rules are enabled")

            // Non-matching enabled rule (focus_end) must keep schedule_time quiet
            AquaMind.agentRules = [{ ruleId: "rule_f1", triggerType: "focus_end", enabled: true }]
            if (AquaMind._hasEnabledScheduleRules)
                fail("focus_end rule incorrectly set _hasEnabledScheduleRules=true")
            if (!AquaMind._hasEnabledRulesForType("focus_end"))
                fail("focus_end rule not matched by _hasEnabledRulesForType")
            AquaMind.evaluateAgentRules("schedule_time", "", "12:01", "schedule:2026-11-29:12:01")
            if (AquaMind._agentRuleWorkerRunning)
                fail("evaluateAgentRules spawned worker for schedule_time when only focus_end rule exists")

            // Disabled schedule_time rule must NOT arm timer or spawn worker
            AquaMind.agentRules = [{ ruleId: "rule_s1", triggerType: "schedule_time", enabled: false }]
            if (AquaMind._hasEnabledScheduleRules)
                fail("disabled schedule_time rule incorrectly set _hasEnabledScheduleRules=true")
            if (AquaMind._ruleScheduleTimerRunning)
                fail("ruleScheduleTickTimer started for disabled schedule_time rule")

            // Enabled schedule_time rule must re-arm _hasEnabledScheduleRules
            AquaMind.agentRules = [{ ruleId: "rule_s1", triggerType: "schedule_time", enabled: true }]
            if (!AquaMind._hasEnabledScheduleRules)
                fail("enabled schedule_time rule did not set _hasEnabledScheduleRules=true")
            if (!AquaMind._hasEnabledRulesForType("schedule_time"))
                fail("enabled schedule_time rule not matched by _hasEnabledRulesForType")

            // If _startupGraceMarked is false, timer stays eligible to run startup_grace
            AquaMind.agentRules = []
            AquaMind._startupGraceMarked = false
            if (AquaMind._hasEnabledScheduleRules)
                fail("cleared rules still reported _hasEnabledScheduleRules=true")

            console.log("PASS: AquaMind schedule rule guard verified")
            Qt.quit()
            } catch (err) {
                fail("uncaught exception: " + err)
            }
        }
    }
}
""",
                encoding="utf-8",
            )

            env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("WAYLAND_DISPLAY", "DISPLAY", "NIRI_SOCKET", "DBUS_SESSION_BUS_ADDRESS")
            }
            env.update({
                "HOME": str(tmp_path / "home"),
                "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
                "XDG_STATE_HOME": str(tmp_path / "state"),
                "XDG_CACHE_HOME": str(tmp_path / "cache"),
                "XDG_RUNTIME_DIR": str(tmp_path / "run"),
                "QT_QPA_PLATFORM": "offscreen",
                "QT_QUICK_BACKEND": "software",
                "QT_NO_XDG_DESKTOP_PORTAL": "1",
                "ALIS_COMPANION_NO_DAEMON": "1",
            })
            proc = subprocess.run(
                [qs_bin, "-p", str(shell_qml), "--no-color"],
                env=env,
                capture_output=True,
                text=True,
                timeout=25,
                check=False,
            )
            output = f"{proc.stdout}\n{proc.stderr}"
            self.assertEqual(proc.returncode, 0, f"qs failed (rc={proc.returncode}):\n{output[-4000:]}")
            self.assertIn("PASS: AquaMind schedule rule guard verified", output)
            for err in ("TypeError:", "ReferenceError:", "SyntaxError:"):
                self.assertNotIn(err, output)

    def test_code_tools_rg_and_screen_context_tesseract_cap_cpu_threads(self) -> None:
        import code_tools
        import screen_context

        captured_rg: list[list[str]] = []

        def fake_rg_run(cmd, *args, **kwargs):
            captured_rg.append(list(cmd))
            res = mock.MagicMock()
            res.stdout = b""
            res.returncode = 1
            return res

        with tempfile.TemporaryDirectory(prefix="aqua-rg-cap-") as tmp:
            sample = Path(tmp) / "hello.py"
            sample.write_text("needle = 1\n", encoding="utf-8")
            with mock.patch.object(code_tools.shutil, "which", return_value="/usr/bin/rg"), mock.patch.object(
                code_tools.subprocess, "run", side_effect=fake_rg_run
            ):
                code_tools.search_code(tmp, "needle")
            self.assertEqual(len(captured_rg), 1)
            self.assertIn("-j", captured_rg[0])
            j_val = int(captured_rg[0][captured_rg[0].index("-j") + 1])
            self.assertTrue(1 <= j_val <= 4, f"expected 1..4 rg workers, got {j_val}")

        captured_ocr_envs: list[dict[str, str]] = []

        def fake_ocr_run(cmd, *args, **kwargs):
            captured_ocr_envs.append(dict(kwargs.get("env") or {}))
            res = mock.MagicMock()
            res.stdout = b"Hello world\n"
            res.returncode = 0
            return res

        with tempfile.TemporaryDirectory(prefix="aqua-ocr-cap-") as tmp:
            img = Path(tmp) / "frame.png"
            img.write_bytes(b"fake")
            clean_env = {k: v for k, v in os.environ.items() if k != "OMP_THREAD_LIMIT"}
            with mock.patch.dict(os.environ, clean_env, clear=True), mock.patch.object(
                screen_context.shutil, "which", return_value="/usr/bin/tesseract"
            ), mock.patch.object(screen_context.subprocess, "run", side_effect=fake_ocr_run):
                lines = screen_context._ocr_image_tesseract(str(img))
            self.assertEqual(lines, ["Hello world"])
            self.assertEqual(len(captured_ocr_envs), 1)
            omp_limit = int(captured_ocr_envs[0].get("OMP_THREAD_LIMIT", "0"))
            self.assertTrue(1 <= omp_limit <= 2, f"expected 1..2 OMP_THREAD_LIMIT, got {omp_limit}")

    def test_daemon_sigterm_exits_immediately_and_mcp_next_eviction_delay(self) -> None:
        import mcp_transport

        # 1. mcp_transport.next_eviction_delay_sec() returns None when empty, finite delay when live, 0.0 when expired
        mcp_transport.close_all_sessions()
        self.assertIsNone(mcp_transport.next_eviction_delay_sec())

        fake_sess = mock.MagicMock()
        fake_sess.is_alive.return_value = True
        fake_sess.last_used = time.monotonic() - 10.0
        with mcp_transport._POOL_LOCK:
            mcp_transport._STDIO_POOL[("test", "cmd", (), "sig")] = fake_sess
        try:
            rem = mcp_transport.next_eviction_delay_sec()
            self.assertIsNotNone(rem)
            assert rem is not None
            self.assertTrue(100.0 <= rem <= 115.0, f"unexpected eviction delay: {rem}")

            fake_sess.last_used = time.monotonic() - (mcp_transport._IDLE_TTL_SEC + 5.0)
            self.assertEqual(mcp_transport.next_eviction_delay_sec(), 0.0)

            # Exact TTL boundary: next_eviction_delay_sec() == 0.0 must agree with evict_idle_sessions()
            fixed_now = 1000.0
            fake_sess.last_used = fixed_now - mcp_transport._IDLE_TTL_SEC
            with mock.patch.object(mcp_transport.time, "monotonic", return_value=fixed_now):
                self.assertEqual(mcp_transport.next_eviction_delay_sec(), 0.0)
                self.assertEqual(mcp_transport.evict_idle_sessions(), 1)
                self.assertIsNone(mcp_transport.next_eviction_delay_sec())
        finally:
            with mcp_transport._POOL_LOCK:
                mcp_transport._STDIO_POOL.clear()

        # 2. SIGTERM while sleeping in select.select with 300s idle timeout must exit in < 1.0s (PEP 475 self-pipe)
        with tempfile.TemporaryDirectory(prefix="aqua-sigterm-") as tmp:
            tmp_path = Path(tmp)
            rt_dir = tmp_path / "run"
            rt_dir.mkdir(parents=True, exist_ok=True)
            sock_path = rt_dir / f"alis-companion-sigterm-{os.getpid()}.sock"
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
                "ALIS_COMPANION_DAEMON_IDLE_SEC": "300",
            })
            proc = subprocess.Popen(
                [
                    sys.executable,
                    str(AQUA_DIR / "companion_daemon.py"),
                    "serve",
                    "--socket",
                    str(sock_path),
                    "--idle",
                    "300",
                    "--host-root",
                    str(ALIS_ROOT),
                ],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
            try:
                deadline = time.monotonic() + 8.0
                while time.monotonic() < deadline and not sock_path.exists():
                    time.sleep(0.05)
                self.assertTrue(sock_path.exists(), "companion_daemon socket failed to bind")
                time.sleep(0.25)
                t0 = time.monotonic()
                proc.send_signal(signal.SIGTERM)
                rc = proc.wait(timeout=2.0)
                elapsed = time.monotonic() - t0
                self.assertEqual(rc, 0, f"expected clean exit 0 on SIGTERM, got {rc}")
                self.assertLess(elapsed, 0.8, f"SIGTERM exit stalled ({elapsed:.3f}s)")
                self.assertFalse(sock_path.exists(), "stale socket remained after SIGTERM")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
                if proc.stdout is not None:
                    proc.stdout.close()
                if proc.stderr is not None:
                    proc.stderr.close()

    def test_reclaim_idle_memory_evicts_loaded_caches_without_importing_unloaded(self) -> None:
        import types

        with tempfile.TemporaryDirectory(prefix="aqua-idle-evict-") as tmp:
            tmp_path = Path(tmp)
            state_dir = tmp_path / "state"
            cache_file = state_dir / "quickshell" / "user" / "nexus_vault_cache.json"
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps({"vaultPath": "", "notes": [{"title": "Alpha"}]}), encoding="utf-8")

            env_patch = {
                "XDG_STATE_HOME": str(state_dir),
                "ALIS_NEXUS_VAULT": "__DISABLED__",
            }
            with mock.patch.dict(os.environ, env_patch, clear=False):
                nexus_rag.clear_caches()
                first = nexus_rag.load_nexus_cache()
                self.assertEqual(first.get("notes"), [{"title": "Alpha"}])
                self.assertIsNotNone(nexus_rag._NEXUS_CACHE_MEMO)

                # Unloaded optional modules must NOT be imported during idle reclaim.
                unloaded = [
                    name for name in ("code_tools", "agent_runtime", "knowledge_index")
                    if name not in sys.modules
                ]
                with lmstudio_watchdog._LOG_CACHE_LOCK:
                    lmstudio_watchdog._LOG_CACHE["/tmp/fake"] = {"pos": 1}

                companion_daemon._reclaim_idle_memory()
                self.assertIsNone(nexus_rag._NEXUS_CACHE_MEMO)
                with lmstudio_watchdog._LOG_CACHE_LOCK:
                    self.assertEqual(lmstudio_watchdog._LOG_CACHE, {})
                for name in unloaded:
                    self.assertNotIn(name, sys.modules, f"{name} must not be imported during idle trim")

                # Subsequent access reloads transparently from disk after eviction.
                reloaded = nexus_rag.load_nexus_cache()
                self.assertEqual(reloaded.get("notes"), [{"title": "Alpha"}])
                self.assertIsNotNone(nexus_rag._NEXUS_CACHE_MEMO)

                # Already-loaded cache dicts are cleared safely (using temporary stub if absent).
                fake_ct = types.ModuleType("code_tools")
                fake_ct._DOC_CHUNK_CACHE = {"k": (1, ())}
                fake_ar = types.ModuleType("agent_runtime")
                fake_ar._ATTACHMENT_CACHE = {("a",): {"ok": True}}
                fake_ki = types.ModuleType("knowledge_index")
                fake_ki._WARM_EMBED_CACHE = {("x", "y", "z"): (1.0, ("", ""))}
                inject = {}
                if "code_tools" not in sys.modules:
                    inject["code_tools"] = fake_ct
                if "agent_runtime" not in sys.modules:
                    inject["agent_runtime"] = fake_ar
                if "knowledge_index" not in sys.modules:
                    inject["knowledge_index"] = fake_ki
                with mock.patch.dict(sys.modules, inject, clear=False):
                    companion_daemon._reclaim_idle_memory()
                for name, mod_obj, attr in (
                    ("code_tools", fake_ct, "_DOC_CHUNK_CACHE"),
                    ("agent_runtime", fake_ar, "_ATTACHMENT_CACHE"),
                    ("knowledge_index", fake_ki, "_WARM_EMBED_CACHE"),
                ):
                    target_mod = sys.modules.get(name, mod_obj)
                    if target_mod is mod_obj:
                        self.assertEqual(getattr(target_mod, attr), {})
                nexus_rag.clear_caches()

    def test_ambient_commentary_never_spawns_or_pins_idle_daemon(self) -> None:
        """PERF-1: ambient_commentary runs directly when daemon is cold and never resets idle timer when warm."""
        with tempfile.TemporaryDirectory(prefix="aqua-ambient-idle-") as tmp:
            tmp_path = Path(tmp)
            rt_dir = tmp_path / "run"
            rt_dir.mkdir(parents=True, exist_ok=True)
            sock_path = rt_dir / f"alis-companion-ai-amb-{os.getpid()}.sock"
            for sub in ("home", "cfg", "state", "cache"):
                (tmp_path / sub).mkdir(parents=True, exist_ok=True)

            env_patch = {
                "HOME": str(tmp_path / "home"),
                "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
                "XDG_STATE_HOME": str(tmp_path / "state"),
                "XDG_CACHE_HOME": str(tmp_path / "cache"),
                "XDG_RUNTIME_DIR": str(rt_dir),
                "ALIS_COMPANION_DAEMON_SOCK": str(sock_path),
                "ALIS_COMPANION_DAEMON_IDLE_SEC": "2",
            }
            amb_req = {
                "action": "ambient_commentary",
                "character": "aqua",
                "allowContextualFallback": True,
                "localOnly": True,
                "desktopContext": {"focusedApp": "alacritty", "focusedTitle": "shell"},
            }
            with mock.patch.dict(os.environ, env_patch, clear=False):
                os.environ.pop("ALIS_COMPANION_NO_DAEMON", None)
                # 1) Cold daemon: daemon_call runs ambient_commentary directly without spawning daemon
                import io

                fake_stdin = mock.MagicMock()
                fake_stdin.buffer = io.BytesIO((json.dumps(amb_req) + "\n").encode("utf-8"))
                fake_stdout = io.StringIO()
                with mock.patch.object(
                    daemon_call,
                    "_fallback_to_local_mind",
                    side_effect=AssertionError("ambient_commentary must not fall back to spawning daemon"),
                ), mock.patch.object(daemon_call.sys, "stdin", fake_stdin), mock.patch.object(
                    daemon_call.sys, "stdout", fake_stdout
                ):
                    rc = daemon_call.main(["--host-root", str(ALIS_ROOT), "--use-daemon"])
                self.assertEqual(rc, 0)
                cold_resp = json.loads(fake_stdout.getvalue().strip())
                self.assertTrue(cold_resp.get("ok"), cold_resp)
                self.assertFalse(sock_path.exists(), "ambient_commentary unexpectedly spawned companion_daemon")

                # 1b) Cold daemon via native Rust alis-companiond --call-daemon & direct local_mind --use-daemon
                sub_env = dict(os.environ)
                sub_env.pop("ALIS_COMPANION_NO_DAEMON", None)
                native_bin = ROOT / "native/target/release/alis-companiond"
                if native_bin.is_file() and os.access(native_bin, os.X_OK):
                    for bg_req in (
                        amb_req,
                        {"action": "scheduler_action", "op": "poll_due"},
                        {"action": "agent_rules", "op": "startup_grace", "nowMs": int(time.time() * 1000), "currentKeys": []},
                    ):
                        proc = subprocess.run(
                            [
                                str(native_bin),
                                "--call-daemon",
                                "--script-dir",
                                str(AQUA_DIR),
                                "--host-root",
                                str(ALIS_ROOT),
                                "--use-daemon",
                            ],
                            input=json.dumps(bg_req) + "\n",
                            text=True,
                            capture_output=True,
                            env=sub_env,
                            timeout=15,
                        )
                        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
                        parsed_bg = json.loads(proc.stdout.strip().splitlines()[-1])
                        self.assertTrue(parsed_bg.get("ok"), f"{bg_req}: {parsed_bg}")
                        self.assertFalse(
                            sock_path.exists(),
                            f"native alis-companiond --call-daemon spawned daemon for non-keepalive request: {bg_req}",
                        )
                lm_proc = subprocess.run(
                    [sys.executable, str(AQUA_DIR / "local_mind.py"), "--host-root", str(ALIS_ROOT), "--use-daemon"],
                    input=json.dumps(amb_req) + "\n",
                    text=True,
                    capture_output=True,
                    env=sub_env,
                    timeout=15,
                )
                self.assertEqual(lm_proc.returncode, 0, lm_proc.stderr + lm_proc.stdout)
                self.assertTrue(json.loads(lm_proc.stdout.strip().splitlines()[-1]).get("ok"))
                self.assertFalse(sock_path.exists(), "local_mind.py --use-daemon spawned daemon for ambient_commentary")

                # 2) Warm daemon with idle_sec=2: repeated ambient_commentary must NOT prevent idle exit
                try:
                    started = companion_daemon.ensure_daemon_running(sock_path, host_root=str(ALIS_ROOT), timeout=6.0)
                    self.assertTrue(started, "companion_daemon failed to start")
                    t0 = time.monotonic()
                    hits = 0
                    while time.monotonic() - t0 < 4.5 and sock_path.exists():
                        fake_in2 = mock.MagicMock()
                        fake_in2.buffer = io.BytesIO((json.dumps(amb_req) + "\n").encode("utf-8"))
                        fake_out2 = io.StringIO()
                        with mock.patch.object(daemon_call.sys, "stdin", fake_in2), mock.patch.object(
                            daemon_call.sys, "stdout", fake_out2
                        ):
                            rc2 = daemon_call.main(["--host-root", str(ALIS_ROOT), "--use-daemon"])
                        self.assertEqual(rc2, 0)
                        warm_resp = json.loads(fake_out2.getvalue().strip())
                        self.assertTrue(warm_resp.get("ok"), warm_resp)
                        hits += 1
                        time.sleep(0.55)
                    self.assertGreaterEqual(hits, 2)
                    self.assertFalse(
                        companion_daemon.is_daemon_running(sock_path, timeout=0.4),
                        "ambient_commentary pinned companion_daemon alive past idle_sec=2",
                    )
                finally:
                    companion_daemon.shutdown_daemon(sock_path, timeout=1.0)

    def test_accept_race_slow_client_served_and_daemon_exits_after_close(self) -> None:
        """Accepted clients that have not yet sent a request must prevent premature idle exit."""
        import socket as _socket

        with tempfile.TemporaryDirectory(prefix="aqua-accept-race-") as tmp:
            tmp_path = Path(tmp)
            rt_dir = tmp_path / "run"
            rt_dir.mkdir(parents=True, exist_ok=True)
            sock_path = rt_dir / f"alis-companion-ai-race-{os.getpid()}.sock"
            for sub in ("home", "cfg", "state", "cache"):
                (tmp_path / sub).mkdir(parents=True, exist_ok=True)

            env_patch = {
                "HOME": str(tmp_path / "home"),
                "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
                "XDG_STATE_HOME": str(tmp_path / "state"),
                "XDG_CACHE_HOME": str(tmp_path / "cache"),
                "XDG_RUNTIME_DIR": str(rt_dir),
                "ALIS_COMPANION_DAEMON_SOCK": str(sock_path),
                "ALIS_COMPANION_DAEMON_IDLE_SEC": "1",
            }
            with mock.patch.dict(os.environ, env_patch):
                try:
                    started = companion_daemon.ensure_daemon_running(sock_path, host_root=str(ALIS_ROOT), timeout=6.0)
                    self.assertTrue(started, "companion_daemon failed to start")

                    # Connect and hold open past idle_sec=1 BEFORE sending any request payload
                    # (and BEFORE _ACTIVE_REQUESTS has any registered req_id).
                    conn = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
                    try:
                        conn.settimeout(5.0)
                        conn.connect(str(sock_path))
                        time.sleep(1.35)
                        conn.sendall((json.dumps({"action": "chat_threads", "subaction": "list"}) + "\n").encode("utf-8"))
                        chunks: list[bytes] = []
                        while True:
                            part = conn.recv(4096)
                            if not part:
                                break
                            chunks.append(part)
                            if b"\n" in part:
                                break
                    finally:
                        conn.close()

                    lines = b"".join(chunks).decode("utf-8", errors="replace").splitlines()
                    result_obj = None
                    for ln in lines:
                        if not ln.strip():
                            continue
                        obj = json.loads(ln)
                        if obj.get("type") == "result":
                            result_obj = obj.get("payload")
                    self.assertIsNotNone(result_obj, f"Missing daemon result frame: {lines}")
                    self.assertTrue(result_obj.get("ok"), result_obj)

                    # Once the client finishes and closes, idle_sec=1 exit must still trigger cleanly.
                    deadline = time.monotonic() + 3.5
                    while time.monotonic() < deadline and sock_path.exists():
                        time.sleep(0.1)
                    self.assertFalse(
                        companion_daemon.is_daemon_running(sock_path, timeout=0.25),
                        "daemon remained alive after in-flight client disconnected past idle_sec=1",
                    )
                finally:
                    companion_daemon.shutdown_daemon(sock_path, timeout=1.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
