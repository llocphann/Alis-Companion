#!/usr/bin/env python3
"""Hermetic unit & contract tests for Alis-Companion Boost Wave 1 + Wave 2 upgrades."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import queue
import socket
import sqlite3
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

COMPANION_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = COMPANION_ROOT.parent
SCRIPTS_AQUA = COMPANION_ROOT / "scripts" / "aqua"
if str(SCRIPTS_AQUA) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_AQUA))

import agent_runtime
import alis_files_bridge
import alis_local_bridge
import cdp_client
import desktop_control
import native_host_bridge
import routine_store
import screen_context
import shell_session
import tts_stream_player
import zen_browser_bridge


class Wave1Wave2RegressionTests(unittest.TestCase):
    def test_alis_files_bridge_fallbacks_and_window_state(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.txt").write_text("hello world", encoding="utf-8")
            (root / "b.txt").write_text("hello world", encoding="utf-8")
            (root / "c.txt").write_text("different", encoding="utf-8")
            dups = alis_files_bridge.dispatch("find_duplicates", {"path": str(root)}, sock=root / "missing.sock")
            self.assertTrue(dups["ok"])
            self.assertEqual(dups.get("group_count"), 1)

            preview = alis_files_bridge.dispatch(
                "bulk_rename_preview",
                {"paths": [str(root / "a.txt")], "prefix": "pre_"},
                sock=root / "missing.sock",
            )
            self.assertTrue(preview["ok"])
            self.assertEqual(preview["items"][0]["new_name"], "pre_a.txt")

            rt = root / "rt"
            rt.mkdir()
            win_json = rt / "alis-files-window-current.json"
            win_json.write_text(
                json.dumps({"pid": os.getpid(), "cwd": str(root), "selected": [str(root / "a.txt")], "splitDir": None}),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(rt)}):
                st = alis_files_bridge.dispatch("get_state", sock=root / "missing.sock")
                self.assertTrue(st["ok"])
                self.assertEqual(st["via"], "gtk_window_file")
                self.assertEqual(st["activePath"], str(root))

    def test_voice_tts_stream_session_and_queue_player_logic(self) -> None:
        with mock.patch.dict(os.environ, {"ALIS_TEST_ISOLATED": "1"}):
            sess = desktop_control.VoiceTtsStreamSession(min_first_chars=12)
            sess.push_delta("<think>internal notes</think>Hello world! ")
            sess.push_delta("Here is sentence two. Tail fragment")
            self.assertTrue(sess.has_started())
            res = sess.finish()
            self.assertIsInstance(res, dict)
            self.assertTrue(res["spoken"])
            self.assertTrue(res["streamedLive"])
            self.assertEqual(res["streamingChunks"], 3)
            self.assertIn("Tail fragment", res["spokenChunks"][-1])

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            q_file = td_p / "queue.jsonl"
            q_file.write_text(json.dumps({"text": "Sentence one."}) + "\n" + json.dumps({"eof": True}) + "\n", encoding="utf-8")
            fake_audio = td_p / "chunk1.mp3"
            fake_audio.write_bytes(b"\xff\xfb" + b"\x00" * 200)
            played: list[Path] = []
            with mock.patch.object(tts_stream_player, "_prepare_chunk", return_value=(fake_audio, [fake_audio])), \
                 mock.patch.object(tts_stream_player, "_play_file", side_effect=lambda p, *_: played.append(p)):
                rc = tts_stream_player._run_stream_queue(
                    q_file, None, None, td_p, "en-US-AvaMultilingualNeural", "+4%", "", "", "", "", "mpv", True, []
                )
            self.assertEqual(rc, 0)
            self.assertEqual(played, [fake_audio])

    def test_pty_shell_session_persists_cwd_and_closes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sub = Path(td) / "nested"
            sub.mkdir()
            r1 = shell_session.dispatch("open", session_id="t_pty", cwd=td, command=f"cd {sub} && export ALIS_PTY_VAR=42")
            self.assertTrue(r1["ok"], r1)
            r2 = shell_session.dispatch("run", session_id="t_pty", command="pwd && echo $ALIS_PTY_VAR")
            self.assertTrue(r2["ok"], r2)
            self.assertIn(str(sub.resolve()), r2["output"])
            self.assertIn("42", r2["output"])
            r3 = shell_session.dispatch("close", session_id="t_pty")
            self.assertTrue(r3["closed"])

    def test_zen_browser_bridge_readonly_mock(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            zen_root = Path(td)
            prof = zen_root / "abcd1234.Default (release)"
            prof.mkdir()
            db = prof / "places.sqlite"
            with sqlite3.connect(str(db)) as conn:
                conn.execute("CREATE TABLE moz_places (id INTEGER PRIMARY KEY, url TEXT, title TEXT, hidden INTEGER, visit_count INTEGER, last_visit_date INTEGER)")
                conn.execute("CREATE TABLE moz_bookmarks (id INTEGER PRIMARY KEY, type INTEGER, fk INTEGER, title TEXT, dateAdded INTEGER)")
                conn.execute("INSERT INTO moz_places VALUES (1, 'https://example.org/docs', 'Example Docs', 0, 5, 1700000000000000)")
                conn.execute("INSERT INTO moz_bookmarks VALUES (1, 1, 1, 'Saved Doc', 1700000000000000)")
                conn.commit()
            with mock.patch.dict(os.environ, {"ALIS_AQUA_ZEN_ROOT": str(zen_root)}):
                hist = zen_browser_bridge.list_recent_history(limit=5, query="Example")
                bms = zen_browser_bridge.list_bookmarks(limit=5)
                self.assertTrue(hist["ok"])
                self.assertEqual(hist["items"][0]["url"], "https://example.org/docs")
                self.assertTrue(bms["ok"])
                self.assertEqual(bms["items"][0]["title"], "Saved Doc")

    def test_cdp_connection_pool_reuses_socket(self) -> None:
        cdp_client.close_cdp_pool()
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(4)
        port = srv.getsockname()[1]
        accept_count = 0

        def _server() -> None:
            nonlocal accept_count
            while accept_count < 1:
                try:
                    cli, _ = srv.accept()
                except OSError:
                    break
                accept_count += 1
                buf = cli.recv(4096).decode("latin-1", errors="replace")
                key_line = [ln for ln in buf.split("\r\n") if ln.lower().startswith("sec-websocket-key:")][0]
                key = key_line.split(":", 1)[1].strip()
                acc = base64.b64encode(hashlib.sha1((key + cdp_client._WS_MAGIC).encode("ascii")).digest()).decode("ascii")
                cli.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {acc}\r\n\r\n".encode("ascii"))
                for _ in range(2):
                    hdr = cli.recv(2)
                    if not hdr or len(hdr) < 2:
                        break
                    plen = hdr[1] & 0x7F
                    mask = cli.recv(4)
                    masked = cli.recv(plen)
                    raw = bytes(b ^ mask[i & 3] for i, b in enumerate(masked))
                    req = json.loads(raw.decode("utf-8"))
                    resp = json.dumps({"id": req["id"], "result": {"echo": req["method"]}}).encode("utf-8")
                    cli.sendall(bytes([0x81, len(resp)]) + resp)
                cli.close()

        t = threading.Thread(target=_server, daemon=True)
        t.start()
        try:
            ws_url = f"ws://127.0.0.1:{port}/devtools/page/1"
            r1 = cdp_client.cdp_send_command(ws_url, "Runtime.enable", timeout=2.0, use_pool=True)
            r2 = cdp_client.cdp_send_command(ws_url, "Page.reload", timeout=2.0, use_pool=True)
            self.assertEqual(r1.get("echo"), "Runtime.enable")
            self.assertEqual(r2.get("echo"), "Page.reload")
            self.assertEqual(accept_count, 1)
        finally:
            cdp_client.close_cdp_pool()
            srv.close()

    def test_routines_zero_tokens_and_slash_fastpath(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rt_path = Path(td) / "routines.json"
            with mock.patch.dict(os.environ, {"ALIS_AQUA_ROUTINES_PATH": str(rt_path), "ALIS_TEST_ISOLATED": "1"}):
                ent = routine_store.upsert_routine(
                    "Morning Desk",
                    [{"kind": "client_action", "type": "countdown_start", "seconds": 300, "label": "Warmup"}],
                )
                self.assertEqual(ent["id"], "morning_desk")
                out = agent_runtime.execute_agent_turn(
                    {"prompt": "/routine morning_desk", "persistHistory": False, "localOnly": True},
                    companion_root=COMPANION_ROOT,
                    host_root=REPO_ROOT / "Alis",
                )
                self.assertTrue(out.get("handled"))
                self.assertTrue(out.get("zeroTokens"))
                self.assertEqual(out.get("intent"), "routine_fastpath")
                self.assertEqual(out["clientActions"][0]["type"], "countdown_start")

    def test_niri_layout_and_screen_context_helpers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            layout_file = Path(td) / "niri_layouts.json"
            fake_ws = json.dumps([{"id": 10, "idx": 2}])
            fake_wins = json.dumps([{"id": 99, "app_id": "zen-alpha", "title": "Docs", "workspace_id": 10, "is_floating": False}])
            calls: list[list[str]] = []

            def _fake_cmd(argv, **_kw):
                calls.append(list(argv))
                if "workspaces" in argv:
                    return {"exitCode": 0, "lines": [fake_ws]}
                if "windows" in argv:
                    return {"exitCode": 0, "lines": [fake_wins]}
                return {"exitCode": 0, "lines": []}

            with mock.patch.dict(os.environ, {"ALIS_AQUA_NIRI_LAYOUTS_PATH": str(layout_file)}), \
                 mock.patch.object(desktop_control, "_resolve_safe_session_binary", return_value="/usr/bin/niri"), \
                 mock.patch.object(desktop_control, "run_user_command", side_effect=_fake_cmd):
                s = desktop_control.manage_desktop("niri_layout_save", target="coding")
                self.assertTrue(s["ok"])
                self.assertEqual(s["windowCount"], 1)
                r = desktop_control.manage_desktop("niri_layout_restore", target="coding")
                self.assertTrue(r["ok"])
                self.assertEqual(r["moved"], 1)
                self.assertTrue(any("move-window-to-workspace" in c for c in calls))

            # Screen context delta verification helper
            with mock.patch.object(
                screen_context,
                "observe_active_window",
                return_value={"observation": {"windowId": 2, "title": "After", "elements": [{"name": "OK"}]}},
            ):
                _after_obs, after_wid, delta_lbl = screen_context._post_action_delta_verify(
                    {"windowId": 1, "title": "Before", "elements": []},
                    live_input=True,
                    executed_ok=True,
                    current_win_id=1,
                )
                self.assertEqual(after_wid, 2)
                self.assertTrue(bool(delta_lbl))

    def test_voice_dc_blocking_and_truthful_local_only_stt(self) -> None:
        import array
        import math
        import wave

        with tempfile.TemporaryDirectory() as td:
            raw_wav = Path(td) / "dc_raw.wav"
            sr = 16000
            n = sr  # 1.0s
            # Simulate Ryzen HD Audio hardware DC bias (+0.21) + quiet 220Hz speech tone (amp ~ 0.03)
            dc = int(0.21 * 32768)
            amp = int(0.03 * 32768)
            samples = array.array(
                "h",
                (max(-32768, min(32767, dc + int(amp * math.sin(2.0 * math.pi * 220.0 * i / sr)))) for i in range(n)),
            )
            with wave.open(str(raw_wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(samples.tobytes())

            clean_wav, metrics = desktop_control._preprocess_wav_for_stt(raw_wav, Path(td))
            self.assertTrue(metrics.get("preprocessed"))
            self.assertGreater(abs(metrics.get("dcOffset", 0.0)), 0.15)
            with wave.open(str(clean_wav), "rb") as wf:
                cleaned = array.array("h")
                cleaned.frombytes(wf.readframes(wf.getnframes()))
            post_mean = abs(sum(cleaned) / max(1, len(cleaned))) / 32768.0
            post_peak = max(abs(x) for x in cleaned) / 32768.0
            self.assertLess(post_mean, 0.02)
            self.assertGreater(post_peak, 0.20)

            with mock.patch.object(desktop_control, "_is_test_or_isolated_env", return_value=False), \
                 mock.patch.object(desktop_control, "_resolve_safe_session_binary", return_value=None), \
                 mock.patch.object(desktop_control, "_load_voice_config_and_keys", return_value=({}, {"gemini": "fake-key"})):
                st = desktop_control.voice_status(local_stt_endpoint="", local_only=True)
                self.assertFalse(st["cloudSttAvailable"])
                self.assertTrue(st["cloudSttBlockedByLocalOnly"])
                self.assertEqual(st["sttBackend"], "none")
                self.assertNotEqual(st["ttsBackend"], "edge-tts")

                res = desktop_control.voice_stt(audio_path=str(raw_wav), local_only=True)
                self.assertEqual(res["status"], "stt_error")
                self.assertEqual(res["triedBackends"], [])
                self.assertIn("Allow cloud voice", res.get("error", ""))

    def test_qml_boost_contracts(self) -> None:
        mind_txt = (COMPANION_ROOT / "services" / "AquaMind.qml").read_text(encoding="utf-8")
        self.assertIn("function setSidebarChatOwner(", mind_txt)
        self.assertIn("property bool crashRecoveryVisible", mind_txt)
        self.assertIn("readonly property bool continuousVoice", mind_txt)
        self.assertIn("readonly property bool allowCloudVoice", mind_txt)
        self.assertIn("property bool _continuousVoiceFollowUpArmed", mind_txt)
        self.assertIn("Config.options?.abyss?.companion?.soundEnabled", mind_txt)
        self.assertIn("onPomodoroRunningChanged", mind_txt)

        cloud_txt = (COMPANION_ROOT / "modules" / "abyss" / "companion" / "AquaTalkCloud.qml").read_text(encoding="utf-8")
        self.assertIn('objectName: "aquaCrashRecoveryBanner"', cloud_txt)
        self.assertIn('cmd: "/routine"', cloud_txt)
        self.assertIn("mascotActionChipRow.visible ? content.spacing + mascotActionChipRow.height : 0", cloud_txt)
        # Voice HUD must use solid tonal M3 surfaces without Gradient
        v_start = cloud_txt.find('id: voiceStageBackdrop')
        v_end = cloud_txt.find('id: controlsContainer')
        self.assertGreater(v_start, 0)
        self.assertNotIn("Gradient {", cloud_txt[v_start:v_end])

        prop_txt = (COMPANION_ROOT / "modules" / "abyss" / "companion" / "AquaAmbientProp.qml").read_text(encoding="utf-8")
        hp_idx = prop_txt.find("id: headphonesProp")
        self.assertGreater(hp_idx, 0)
        self.assertNotIn("Gradient {", prop_txt[hp_idx:])
        for p in ("headphones", "folder", "terminal", "magnifying_glass", "sparkle", "umbrella", "moon", "palette"):
            self.assertIn(p, prop_txt)

        rel_plugin = Path("plugins") / "alis_files" / "modules" / "files" / "AlisFilesOverlayWorkspace.qml"
        rel_assembled = Path("modules") / "files" / "AlisFilesOverlayWorkspace.qml"
        ws_candidates: list[Path] = []
        if os.environ.get("ALIS_INTERGRATION_ROOT"):
            ig_root = Path(os.environ["ALIS_INTERGRATION_ROOT"])
            ws_candidates.extend([ig_root / rel_plugin, ig_root / rel_assembled])
        if os.environ.get("ALIS_COMPANION_SOURCE"):
            src_parent = Path(os.environ["ALIS_COMPANION_SOURCE"]).resolve().parent
            ws_candidates.append(src_parent / "Alis-Intergration" / rel_plugin)
        ws_candidates.extend([
            REPO_ROOT / "Alis-Intergration" / rel_plugin,
            COMPANION_ROOT / "optional" / "alis-intergration" / rel_assembled,
            COMPANION_ROOT / "optional" / "alis-intergration" / rel_plugin,
            COMPANION_ROOT / "optional" / "alis-intergration" / "plugins" / "alis_files" / rel_assembled,
        ])
        ws_path = next((p for p in ws_candidates if p.is_file()), None)
        self.assertIsNotNone(ws_path, f"AlisFilesOverlayWorkspace.qml not found in {ws_candidates}")
        ws_txt = ws_path.read_text(encoding="utf-8")
        self.assertIn('activePropsTab === "companion"', ws_txt)
        self.assertIn("Qt.Key_K", ws_txt)
        self.assertIn("inspectorPanel.item?.companionAsidePane", ws_txt)
        self.assertIn("asidePane.activeFocus", ws_txt)


if __name__ == "__main__":
    unittest.main()
