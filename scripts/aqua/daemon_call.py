#!/usr/bin/env python3
"""Ultra-lightweight stdlib Unix-socket client shim for warm Alis-Companion daemon calls.

Avoids importing local_mind / agent_runtime / SQLite when the persistent daemon
is already warm and matches the current source mtime. Falls back transparently
to `local_mind.py --use-daemon` on cold start or version mismatch.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

SCRIPT_DIR = Path(__file__).resolve().parent
MAX_REQUEST_BYTES = 98304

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


def _resolve_socket_path() -> Path:
    explicit = str(os.environ.get("ALIS_COMPANION_DAEMON_SOCK") or "").strip()
    if explicit:
        return Path(explicit)
    runtime_dir = str(os.environ.get("XDG_RUNTIME_DIR") or "").strip()
    if runtime_dir:
        base = Path(runtime_dir)
    else:
        base = Path.home() / ".local" / "state" / "quickshell" / "user"
    return base / f"alis-companion-ai-{os.getuid()}.sock"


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


def _pid_is_alive(pid: int) -> bool:
    if pid <= 1 or pid == os.getpid():
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    try:
        stat_txt = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        rp = stat_txt.rfind(")")
        if rp >= 0:
            state = stat_txt[rp + 1 :].lstrip().split(" ", 1)[0]
            if state == "Z":
                return False
    except OSError:
        pass
    return True


def _resolve_live_parent_pid(env: dict[str, str]) -> int | None:
    raw = str(env.get("ALIS_PARENT_PID") or "").strip()
    if raw.isdigit():
        candidate = int(raw)
        if _pid_is_alive(candidate):
            return candidate
    ppid = os.getppid()
    if _pid_is_alive(ppid):
        return ppid
    return None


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


def _run_ambient_commentary_direct(parsed: dict) -> int:
    """Execute lightweight ephemeral mascot commentary directly without spawning the daemon."""
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    try:
        import ambient_commentary
        res = ambient_commentary.generate_mascot_commentary(parsed)
        envelope: dict = {"ok": True, "result": res}
    except Exception as exc:
        envelope = {
            "ok": False,
            "error": {
                "code": "ambient_commentary_error",
                "message": f"{type(exc).__name__}: {str(exc)[:140]}",
            },
        }
    sys.stdout.write(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()
    return 0


def _fallback_to_local_mind(raw_stdin: bytes, argv: list[str], *, spawn_daemon: bool = True) -> int:
    cmd = [sys.executable, str(SCRIPT_DIR / "local_mind.py")]
    if spawn_daemon:
        if "--use-daemon" not in argv:
            cmd.append("--use-daemon")
        cmd.extend(argv)
    else:
        cmd.extend(a for a in argv if a != "--use-daemon")
    env = dict(os.environ)
    live_parent = _resolve_live_parent_pid(env)
    if live_parent is not None:
        env["ALIS_PARENT_PID"] = str(live_parent)
    else:
        env.pop("ALIS_PARENT_PID", None)
    raw_timeout = str(env.get("ALIS_COMPANION_FALLBACK_TIMEOUT_SEC") or "").strip()
    timeout_sec = 240.0
    if raw_timeout:
        try:
            parsed_timeout = float(raw_timeout)
            if math.isfinite(parsed_timeout) and parsed_timeout > 0:
                timeout_sec = max(5.0, min(3600.0, parsed_timeout))
        except ValueError:
            pass
    try:
        proc = subprocess.run(cmd, input=raw_stdin, env=env, check=False, timeout=timeout_sec)
        return int(proc.returncode)
    except subprocess.TimeoutExpired:
        sys.stdout.write(
            json.dumps(
                {
                    "ok": False,
                    "error": {
                        "code": "daemon_fallback_timeout",
                        "message": f"Companion request timed out after {int(timeout_sec)}s",
                    },
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )
            + "\n"
        )
        sys.stdout.flush()
        return 124


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    raw = sys.stdin.buffer.readline(MAX_REQUEST_BYTES + 1)
    if len(raw) > MAX_REQUEST_BYTES:
        sys.stdout.write(json.dumps({"ok": False, "error": {"code": "request_too_large", "message": "Companion request exceeded the limit"}}) + "\n")
        return 0
    if not raw.strip():
        return _fallback_to_local_mind(raw, args)
    try:
        parsed = json.loads(raw)
    except Exception:
        return _fallback_to_local_mind(raw, args)
    if not isinstance(parsed, dict):
        return _fallback_to_local_mind(raw, args)

    action = str(parsed.get("action") or "").strip()
    non_keepalive = _is_non_keepalive_request(parsed)
    if "--host-root" in args:
        hr_idx = args.index("--host-root")
        if hr_idx + 1 < len(args) and args[hr_idx + 1]:
            os.environ.setdefault("ALIS_ROOT", args[hr_idx + 1])
            parsed.setdefault("_hostRoot", args[hr_idx + 1])

    def _fallback() -> int:
        if action == "ambient_commentary":
            return _run_ambient_commentary_direct(parsed)
        if non_keepalive:
            return _fallback_to_local_mind(raw, args, spawn_daemon=False)
        return _fallback_to_local_mind(raw, args)

    if os.environ.get("ALIS_COMPANION_NO_DAEMON") == "1":
        return _fallback()

    sock_path = _resolve_socket_path()
    if not sock_path.exists():
        return _fallback()

    req_id = str(parsed.get("requestId") or parsed.get("_aqua_request_id") or "").strip()
    if not req_id:
        req_id = f"cli_{int(time.time() * 1000)}_{os.getpid()}"
    parsed["requestId"] = req_id
    parsed["_aqua_request_id"] = req_id
    parsed.setdefault("_expectedSourceMtime", _compute_core_source_mtime())

    wire = (json.dumps(parsed, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    if len(wire) > MAX_REQUEST_BYTES:
        sys.stdout.write(json.dumps({"ok": False, "error": {"code": "request_too_large", "message": "Companion request exceeded the limit"}}) + "\n")
        return 0

    def _cancel_on_signal(signum: int, _frame: object) -> None:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as cs:
                cs.settimeout(1.5)
                cs.connect(str(sock_path))
                cancel_wire = json.dumps({"daemonOp": "cancel_request", "requestId": req_id, "reason": "cancelled_by_signal"}) + "\n"
                cs.sendall(cancel_wire.encode("utf-8"))
        except Exception:
            pass
        raise SystemExit(128 + int(signum))

    prev_term = signal.getsignal(signal.SIGTERM)
    prev_int = signal.getsignal(signal.SIGINT)
    try:
        signal.signal(signal.SIGTERM, _cancel_on_signal)
        signal.signal(signal.SIGINT, _cancel_on_signal)
    except Exception:
        prev_term = None
        prev_int = None

    sent_request = False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(240.0)
            s.connect(str(sock_path))
            s.sendall(wire)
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
                        sys.stderr.write(str(msg.get("line") or ""))
                        sys.stderr.flush()
                    elif mtype == "stdout":
                        sys.stdout.write(str(msg.get("line") or ""))
                        sys.stdout.flush()
                    elif mtype == "result" and isinstance(msg.get("payload"), dict):
                        payload = msg["payload"]
                        err_code = str(((payload.get("error") or {}).get("code") or ""))
                        if err_code == "daemon_version_mismatch":
                            return _fallback()
                        sys.stdout.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
                        sys.stdout.flush()
                        return 0
                    elif "ok" in msg:
                        err_code = str(((msg.get("error") or {}).get("code") or ""))
                        if err_code == "daemon_version_mismatch":
                            return _fallback()
                        sys.stdout.write(json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n")
                        sys.stdout.flush()
                        return 0
    except (ConnectionRefusedError, FileNotFoundError):
        return _fallback()
    except TimeoutError:
        if not sent_request:
            return _fallback()
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as cs:
                cs.settimeout(0.5)
                cs.connect(str(sock_path))
                cancel_wire = json.dumps({"daemonOp": "cancel_request", "requestId": req_id, "reason": "client_timeout"}) + "\n"
                cs.sendall(cancel_wire.encode("utf-8"))
        except Exception:
            pass
        sys.stdout.write(json.dumps({
            "ok": False,
            "error": {"code": "daemon_timeout", "message": "Companion daemon request timed out"},
        }, ensure_ascii=False, separators=(",", ":")) + "\n")
        sys.stdout.flush()
        return 0
    except OSError:
        if not sent_request:
            return _fallback()
        sys.stdout.write(json.dumps({
            "ok": False,
            "error": {"code": "daemon_eof", "message": "Companion daemon disconnected after request dispatch"},
        }, ensure_ascii=False, separators=(",", ":")) + "\n")
        sys.stdout.flush()
        return 0
    finally:
        try:
            if prev_term is not None:
                signal.signal(signal.SIGTERM, prev_term)
            if prev_int is not None:
                signal.signal(signal.SIGINT, prev_int)
        except Exception:
            pass
    if sent_request:
        sys.stdout.write(json.dumps({
            "ok": False,
            "error": {"code": "daemon_eof", "message": "Companion daemon closed connection before returning a final result"},
        }, ensure_ascii=False, separators=(",", ":")) + "\n")
        sys.stdout.flush()
        return 0
    return _fallback()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
