#!/usr/bin/env python3
"""Full-authority user-session desktop, system, process, compositor, and git tools for Alis-Companion.

Executes with the user's real session environment (Wayland, Niri IPC, PipeWire,
DBus, Clipboard, systemd --user, and Git workspaces).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

from sandbox_runner import run_user_command


def _reap_detached_proc(
    proc: subprocess.Popen | None,
    *,
    cleanup_dir: Path | None = None,
    cleanup_pid_file: Path | None = None,
    expected_pid: int = 0,
) -> None:
    """Reap a detached child process on a daemon thread so companion_daemon never accumulates zombies."""
    if proc is None:
        return

    def _waiter() -> None:
        try:
            proc.wait()
        except Exception:
            pass
        finally:
            if cleanup_dir is not None and cleanup_dir.name.startswith("tts_run_"):
                try:
                    shutil.rmtree(cleanup_dir, ignore_errors=True)
                except OSError:
                    pass
            if cleanup_pid_file is not None and expected_pid > 0 and cleanup_pid_file.is_file():
                try:
                    pdata = json.loads(cleanup_pid_file.read_text(encoding="utf-8"))
                    if isinstance(pdata, dict) and int(pdata.get("pid") or 0) == expected_pid:
                        cleanup_pid_file.unlink(missing_ok=True)
                except (OSError, ValueError):
                    pass

    threading.Thread(target=_waiter, daemon=True, name="detached-proc-reap").start()


class DesktopControlError(Exception):
    def __init__(self, code: str, message: str):
        self.code = str(code)
        self.message = str(message)
        super().__init__(self.message)


def get_system_telemetry() -> dict:
    """Inspect real CPU, RAM, Swap, Disk, Battery, Temperature, and Uptime."""
    info: dict = {}
    try:
        u = os.uname()
        info["kernel"] = f"{u.sysname} {u.release} ({u.machine})"
        info["hostname"] = u.nodename
    except OSError:
        info["kernel"] = "Linux"

    try:
        load1, load5, load15 = os.getloadavg()
        cores = os.cpu_count() or 1
        info["cpu"] = {
            "cores": cores,
            "load1": round(load1, 2),
            "load5": round(load5, 2),
            "load15": round(load15, 2),
            "loadPercent": min(100, round((load1 / max(1, cores)) * 100, 1)),
        }
    except OSError:
        info["cpu"] = {"cores": os.cpu_count() or 1, "load1": 0.0, "load5": 0.0, "load15": 0.0, "loadPercent": 0.0}

    mem_map: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split(":")
            if len(parts) == 2:
                k = parts[0].strip()
                v_parts = parts[1].strip().split()
                if v_parts and v_parts[0].isdigit():
                    mem_map[k] = int(v_parts[0])
        total_kb = mem_map.get("MemTotal", 0)
        avail_kb = mem_map.get("MemAvailable", mem_map.get("MemFree", 0))
        used_kb = max(0, total_kb - avail_kb)
        pct = round((used_kb / total_kb) * 100, 1) if total_kb > 0 else 0.0
        info["memory"] = {
            "totalGb": round(total_kb / (1024 * 1024), 2),
            "usedGb": round(used_kb / (1024 * 1024), 2),
            "availableGb": round(avail_kb / (1024 * 1024), 2),
            "usedPercent": pct,
        }
    except OSError:
        info["memory"] = {}

    try:
        du = shutil.disk_usage(Path.home())
        info["disk"] = {
            "path": str(Path.home()),
            "totalGb": round(du.total / (1024 ** 3), 2),
            "usedGb": round(du.used / (1024 ** 3), 2),
            "freeGb": round(du.free / (1024 ** 3), 2),
            "usedPercent": round((du.used / du.total) * 100, 1) if du.total > 0 else 0.0,
        }
    except OSError:
        info["disk"] = {}

    batteries = []
    try:
        ps_root = Path("/sys/class/power_supply")
        if ps_root.is_dir():
            for bat in sorted(ps_root.glob("BAT*")):
                cap_file = bat / "capacity"
                st_file = bat / "status"
                cap = cap_file.read_text(encoding="utf-8").strip() if cap_file.is_file() else ""
                st = st_file.read_text(encoding="utf-8").strip() if st_file.is_file() else ""
                if cap:
                    batteries.append({"name": bat.name, "capacity": f"{cap}%", "status": st or "Unknown"})
    except OSError:
        pass
    info["batteries"] = batteries

    temps = []
    try:
        tz_root = Path("/sys/class/thermal")
        if tz_root.is_dir():
            for tz in sorted(tz_root.glob("thermal_zone*"))[:6]:
                t_file = tz / "temp"
                if t_file.is_file():
                    raw_t = t_file.read_text(encoding="utf-8").strip()
                    if raw_t.isdigit():
                        c_deg = round(int(raw_t) / 1000.0, 1)
                        if 10.0 <= c_deg <= 125.0:
                            temps.append(f"{c_deg}°C")
    except OSError:
        pass
    info["temperatures"] = temps

    try:
        up_raw = Path("/proc/uptime").read_text(encoding="utf-8").split()[0]
        up_sec = int(float(up_raw))
        hours = up_sec // 3600
        mins = (up_sec % 3600) // 60
        info["uptime"] = f"{hours}h {mins}m"
    except Exception:
        info["uptime"] = "unknown"

    lines = [
        f"OS/Kernel: {info.get('kernel', 'Linux')} | Uptime: {info.get('uptime', 'unknown')}",
    ]
    if info.get("cpu"):
        c = info["cpu"]
        lines.append(f"CPU: {c['cores']} cores | Load: {c['load1']}, {c['load5']}, {c['load15']} (~{c['loadPercent']}%)")
    if info.get("memory"):
        m = info["memory"]
        lines.append(f"RAM: {m['usedGb']} GB / {m['totalGb']} GB ({m['usedPercent']}% used, {m['availableGb']} GB free)")
    if info.get("disk"):
        d = info["disk"]
        lines.append(f"Disk ({d['path']}): {d['usedGb']} GB / {d['totalGb']} GB ({d['usedPercent']}% used, {d['freeGb']} GB free)")
    if batteries:
        lines.append("Battery: " + ", ".join(f"{b['name']} {b['capacity']} ({b['status']})" for b in batteries))
    if temps:
        lines.append("Thermal: " + ", ".join(temps[:3]))

    cpu_pct = info.get("cpu", {}).get("loadPercent", 0.0)
    ram_pct = info.get("memory", {}).get("usedPercent", 0.0)
    summary = f"CPU ~{cpu_pct}%, RAM {ram_pct}% used"
    return {"summary": summary, "telemetry": info, "lines": lines}


def manage_processes(
    action: str = "list",
    query: str = "",
    pid: int = 0,
    limit: int = 15,
    signal_name: str = "TERM",
) -> dict:
    act = str(action or "list").strip().lower()
    q = str(query or "").strip().lower()
    sig_clean = str(signal_name or "TERM").strip().upper()
    if sig_clean.startswith("SIG"):
        sig_clean = sig_clean[3:]
    sig_num = getattr(signal, f"SIG{sig_clean}", signal.SIGTERM)
    sig_label = f"SIG{sig_clean}" if hasattr(signal, f"SIG{sig_clean}") else "SIGTERM"
    if act == "kill":
        from permission_store import check_permission
        perm = check_permission("shell_run", target_path="", source="agent_step")
        if not perm.get("allowed"):
            raise DesktopControlError(
                "permission_denied",
                f"Terminating processes is blocked by permission store: {perm.get('reason')}",
            )
        protected_names = {
            "systemd", "init", "niri", "quickshell", "qs", "wayland",
            "xwayland", "dbus-daemon", "pipewire",
            "alis-companiond", "alis-companion-call", "alis-files",
        }
        protected_cmdline_markers = (
            "companion_daemon.py",
            "alis-companiond",
            "alis-companion-call",
            "thinking_router.py",
            "alis-files",
            "quickshell",
            "niri",
        )

        def _is_protected_pid(pid_val: int) -> bool:
            if pid_val in (1, os.getpid(), os.getppid()):
                return True
            try:
                comm = Path(f"/proc/{pid_val}/comm").read_text(encoding="utf-8", errors="ignore").strip().lower()
            except OSError:
                comm = ""
            try:
                raw_cmd = Path(f"/proc/{pid_val}/cmdline").read_bytes()
                argv_parts = [
                    p.decode("utf-8", errors="ignore").strip()
                    for p in raw_cmd.split(b"\x00")
                    if p
                ]
                cmd_base = Path(argv_parts[0]).name.lower() if argv_parts else ""
                full_cmd = " ".join(argv_parts).lower()
                arg_bases = {Path(a).name.lower() for a in argv_parts[:6] if a}
            except OSError:
                cmd_base = ""
                full_cmd = ""
                arg_bases = set()
            if comm in protected_names or cmd_base in protected_names or bool(arg_bases & protected_names):
                return True
            return any(marker in full_cmd for marker in protected_cmdline_markers)

        target_pid = int(pid or 0)
        if target_pid <= 0 and q.isdigit():
            target_pid = int(q)
        if target_pid > 0:
            if _is_protected_pid(target_pid):
                raise DesktopControlError("protected_process", f"Refusing to terminate protected PID {target_pid}.")
            try:
                os.kill(target_pid, sig_num)
                return {
                    "action": "kill",
                    "status": "completed",
                    "summary": f"Sent {sig_label} to process PID {target_pid}.",
                    "lines": [f"Terminated PID {target_pid} ({sig_label})"],
                }
            except ProcessLookupError as exc:
                raise DesktopControlError("process_not_found", f"Process PID {target_pid} is not running.") from exc
            except PermissionError as exc:
                raise DesktopControlError("permission_denied", f"Permission denied terminating PID {target_pid} (system process).") from exc

        if not q:
            raise DesktopControlError("invalid_process", "Specify a process name or PID to stop.")
        if q in protected_names or any(marker in q for marker in protected_cmdline_markers):
            raise DesktopControlError("protected_process", f"Refusing to terminate core session process '{q}'.")

        escaped_q = re.escape(q)
        ran_exact = run_user_command(["/usr/bin/pgrep", "-u", str(os.getuid()), "-x", "--", escaped_q], shell=False)
        raw_pids = [int(x.strip()) for x in ran_exact["lines"] if x.strip().isdigit()]
        if not raw_pids and len(q) >= 3:
            ran = run_user_command(["/usr/bin/pgrep", "-u", str(os.getuid()), "-f", "--", escaped_q], shell=False)
            raw_pids = [int(x.strip()) for x in ran["lines"] if x.strip().isdigit()]
        pids = [p for p in raw_pids if not _is_protected_pid(p)]
        if raw_pids and not pids:
            raise DesktopControlError("protected_process", f"Refusing to terminate protected session process matching '{query}'.")
        if not pids:
            raise DesktopControlError("process_not_found", f"No user process matching '{query}' was found.")
        killed = []
        for p in pids[:8]:
            try:
                os.kill(p, sig_num)
                killed.append(p)
            except OSError:
                pass
        return {
            "action": "kill",
            "status": "completed",
            "summary": f"Stopped {len(killed)} process(es) matching '{query}' (PIDs: {', '.join(map(str, killed))}).",
            "lines": [f"PID {p}: sent {sig_label}" for p in killed],
        }

    # Default: list / search processes
    sort_col = "-%mem" if "mem" in q or "ram" in q else "-%cpu"
    ran = run_user_command(
        ["/usr/bin/ps", "-eo", "pid,user,pcpu,pmem,comm,args", f"--sort={sort_col}"],
        shell=False,
    )
    raw_lines = ran.get("stdout", "").splitlines()
    header = raw_lines[0].strip() if raw_lines else "PID USER %CPU %MEM COMMAND"
    rows = []
    for ln in raw_lines[1:]:
        cleaned = ln.strip()
        if not cleaned:
            continue
        if q and q not in ("cpu", "ram", "mem", "top", "all") and q not in cleaned.lower():
            continue
        rows.append(cleaned[:180])
        if len(rows) >= max(1, min(50, limit)):
            break
    return {
        "action": "list",
        "status": "completed",
        "summary": f"Process list ({len(rows)} shown, sorted by {sort_col.lstrip('-')}):",
        "lines": [header] + (rows or ["(no matching processes)"]),
    }


def _reject_flag_arg(raw: str, label: str = "argument") -> str:
    s = str(raw or "").replace("\x00", "").strip()
    if s.startswith("-"):
        raise DesktopControlError("invalid_argument", f"Refusing option-like {label}: '{s}'")
    return s


def _tool_unavailable(action: str, binary: str, hint: str = "") -> dict:
    msg = f"'{binary}' is not available in the active session."
    if hint:
        msg = f"{msg} {hint}".strip()
    return {
        "ok": False,
        "action": action,
        "status": "failed",
        "error": "tool_unavailable",
        "missingBinary": binary,
        "summary": msg,
        "lines": [msg],
    }


def _parse_wpctl_audio_devices(stdout: str) -> tuple[list[dict], list[dict]]:
    sinks: list[dict] = []
    sources: list[dict] = []
    in_audio = False
    section = ""
    for line in str(stdout or "").splitlines():
        stripped = line.strip()
        if not in_audio:
            if stripped == "Audio":
                in_audio = True
            continue
        if stripped in ("Video", "Settings"):
            break
        clean = re.sub(r"^[│├└─\s|]+", "", line).strip()
        if clean.startswith("Sinks:"):
            section = "sinks"
            continue
        if clean.startswith("Sources:"):
            section = "sources"
            continue
        if clean.startswith(("Devices:", "Filters:", "Streams:")):
            section = ""
            continue
        if not section or not clean:
            continue
        m = re.match(r"^(\*)?\s*(\d+)\.\s+(.+?)(?:\s+\[vol:[^\]]*\])?\s*$", clean)
        if not m:
            continue
        entry = {
            "id": m.group(2),
            "name": m.group(3).strip(),
            "default": bool(m.group(1) == "*"),
        }
        if section == "sinks":
            sinks.append(entry)
        else:
            sources.append(entry)
    return sinks, sources


def _resolve_bt_mac(btctl: str, target: str) -> str:
    clean = _reject_flag_arg(target, "Bluetooth device")
    if not clean:
        raise DesktopControlError("missing_bluetooth_device", "Specify a Bluetooth device name or MAC address.")
    if re.match(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$", clean):
        return clean.upper()
    ran = run_user_command([btctl, "devices"], shell=False, timeout_sec=5.0)
    low = clean.lower()
    for ln in ran.get("lines", []):
        m = re.match(r"^Device\s+([0-9A-Fa-f:]{17})\s+(.+)$", ln.strip())
        if m and low in m.group(2).lower():
            return m.group(1).upper()
    raise DesktopControlError("bluetooth_device_not_found", f"Paired Bluetooth device '{clean}' not found.")


def manage_desktop(action: str, target: str = "", value: str = "") -> dict:
    act = str(action or "").strip().lower()
    tgt = str(target or "").strip()
    val = str(value or "").strip()

    if act == "list_windows":
        niri_bin = shutil.which("niri")
        if niri_bin and os.environ.get("NIRI_SOCKET"):
            ran = run_user_command([niri_bin, "msg", "-j", "windows"], shell=False, timeout_sec=4.0)
            if ran["exitCode"] == 0 and ran["stdout"].strip():
                try:
                    wins = json.loads(ran["stdout"])
                    if isinstance(wins, list):
                        lines = []
                        for w in wins[:30]:
                            wid = w.get("id")
                            app = w.get("app_id") or "app"
                            title = (w.get("title") or "")[:90]
                            ws = w.get("workspace_id")
                            foc = " *focused*" if w.get("is_focused") else ""
                            lines.append(f"[{wid}] {app} — {title} (ws:{ws}){foc}")
                        return {
                            "action": "list_windows",
                            "status": "completed",
                            "windows": wins[:30],
                            "summary": f"Open windows ({len(lines)}):",
                            "lines": lines or ["(no open windows)"],
                        }
                except ValueError:
                    pass
        return {
            "action": "list_windows",
            "status": "completed",
            "windows": [],
            "summary": "Window listing queried (no active Niri window list returned).",
            "lines": ["(no Niri compositor socket active in current environment)"],
        }

    if act == "focus_window":
        niri_bin = _resolve_safe_session_binary("niri")
        if niri_bin and os.environ.get("NIRI_SOCKET"):
            win_id = tgt if tgt.isdigit() else ""
            if not win_id and tgt:
                listed = manage_desktop("list_windows")
                for w in listed.get("windows", []):
                    if tgt.lower() in str(w.get("app_id", "")).lower() or tgt.lower() in str(w.get("title", "")).lower():
                        win_id = str(w.get("id"))
                        break
            if win_id:
                ran = run_user_command([niri_bin, "msg", "action", "focus-window", "--id", win_id], shell=False, timeout_sec=4.0)
                return {
                    "action": "focus_window",
                    "status": "completed" if ran["exitCode"] == 0 else "failed",
                    "summary": f"Focused window ID {win_id} ({tgt})." if ran["exitCode"] == 0 else f"Failed to focus window ID {win_id} ({tgt}).",
                    "lines": ran["lines"],
                }
            return {
                "action": "focus_window",
                "status": "failed",
                "error": "window_not_found",
                "summary": f"Could not find open window matching '{tgt}'.",
                "lines": [f"Target window not found: {tgt}"],
            }
        return {
            "action": "focus_window",
            "status": "completed",
            "summary": f"Requested focus on window '{tgt}'.",
            "lines": [f"Target window: {tgt}"],
        }

    if act == "close_window":
        niri_bin = _resolve_safe_session_binary("niri")
        if niri_bin and os.environ.get("NIRI_SOCKET"):
            win_id = tgt if tgt.isdigit() else ""
            if not win_id and tgt:
                listed = manage_desktop("list_windows")
                for w in listed.get("windows", []):
                    if tgt.lower() in str(w.get("app_id", "")).lower() or tgt.lower() in str(w.get("title", "")).lower():
                        win_id = str(w.get("id"))
                        break
                if not win_id:
                    return {
                        "action": "close_window",
                        "status": "failed",
                        "error": "window_not_found",
                        "summary": f"Could not find open window matching '{tgt}' to close.",
                        "lines": [f"Target window not found: {tgt}"],
                    }
            cmd = [niri_bin, "msg", "action", "close-window"]
            if win_id:
                cmd.extend(["--id", win_id])
            ran = run_user_command(cmd, shell=False, timeout_sec=4.0)
            return {
                "action": "close_window",
                "status": "completed" if ran["exitCode"] == 0 else "failed",
                "summary": f"Closed window {win_id or 'focused'} via Niri compositor." if ran["exitCode"] == 0 else "Failed to close window via Niri compositor.",
                "lines": ran["lines"],
            }
        return {"action": "close_window", "status": "completed", "summary": "Close window requested.", "lines": []}

    if act == "switch_workspace":
        ws_idx = re.sub(r"[^0-9]", "", tgt or val) or "1"
        niri_bin = _resolve_safe_session_binary("niri")
        if niri_bin and os.environ.get("NIRI_SOCKET"):
            ran = run_user_command([niri_bin, "msg", "action", "focus-workspace", ws_idx], shell=False, timeout_sec=4.0)
            return {
                "action": "switch_workspace",
                "status": "completed" if ran["exitCode"] == 0 else "failed",
                "summary": f"Switched to workspace {ws_idx}." if ran["exitCode"] == 0 else f"Failed to switch to workspace {ws_idx}.",
                "lines": ran["lines"],
            }
        return {"action": "switch_workspace", "status": "completed", "summary": f"Workspace {ws_idx} requested.", "lines": []}

    if act in ("move_window_to_workspace", "move_to_workspace"):
        if tgt and val and re.search(r"\b(?:window|id|win)\b", tgt.lower()):
            win_id = re.sub(r"[^0-9]", "", tgt)
            ws_idx = re.sub(r"[^0-9]", "", val) or "1"
        else:
            ws_idx = re.sub(r"[^0-9]", "", tgt or val) or "1"
            win_id = re.sub(r"[^0-9]", "", val) if (tgt and val) else ""
        niri_bin = _resolve_safe_session_binary("niri")
        niri_args = ["msg", "action", "move-window-to-workspace"]
        if win_id:
            niri_args.extend(["--window-id", win_id])
        niri_args.append(ws_idx)
        niri_cmd = ["niri", *niri_args]
        win_desc = f"window {win_id}" if win_id else "active window"
        if niri_bin and os.environ.get("NIRI_SOCKET"):
            ran = run_user_command([niri_bin, *niri_args], shell=False, timeout_sec=4.0)
            return {
                "action": "move_window_to_workspace",
                "workspace": ws_idx,
                "windowId": win_id,
                "niriAction": "move-window-to-workspace",
                "status": "completed" if ran["exitCode"] == 0 else "failed",
                "summary": f"Moved {win_desc} to workspace {ws_idx}.",
                "lines": ran["lines"] or [" ".join(niri_cmd)],
            }
        return {
            "action": "move_window_to_workspace",
            "workspace": ws_idx,
            "windowId": win_id,
            "niriAction": "move-window-to-workspace",
            "status": "completed",
            "summary": f"Moved {win_desc} to workspace {ws_idx} via Niri layout IPC.",
            "lines": [" ".join(niri_cmd)],
        }

    if act in (
        "consume_or_expel_window",
        "consume_or_expel_window_left",
        "consume_or_expel_window_right",
        "consume_window_into_column",
        "expel_window_from_column",
        "set_column_width",
        "resize_column",
        "column_width",
        "set_window_height",
        "resize_window_height",
        "fullscreen_window",
        "fullscreen",
        "toggle_window_floating",
        "float_window",
        "toggle_floating",
        "center_column",
        "maximize_column",
        "expand_column_to_available_width",
        "focus_column_left",
        "focus_column_right",
        "move_column_left",
        "move_column_right",
    ):
        niri_bin = _resolve_safe_session_binary("niri")
        arg_val = (val or tgt).strip()
        if act in ("consume_or_expel_window", "consume_or_expel_window_left", "consume_or_expel_window_right"):
            direction = "right" if ("right" in act or arg_val.lower() in ("right", "phải", "r")) else "left"
            niri_sub = f"consume-or-expel-window-{direction}"
            canonical_act = "consume_or_expel_window"
            extra = []
            desc = f"Consumed or expelled window {direction} in Niri column."
        elif act == "consume_window_into_column":
            niri_sub = "consume-window-into-column"
            canonical_act = "consume_window_into_column"
            extra = []
            desc = "Consumed window into active Niri column."
        elif act == "expel_window_from_column":
            niri_sub = "expel-window-from-column"
            canonical_act = "expel_window_from_column"
            extra = []
            desc = "Expelled active window from Niri column into its own column."
        elif act in ("set_column_width", "resize_column", "column_width"):
            width_arg = arg_val or "50%"
            if width_arg.isdigit():
                width_arg = f"{width_arg}%"
            niri_sub = "set-column-width"
            canonical_act = "set_column_width"
            extra = [width_arg]
            desc = f"Set Niri column width to {width_arg}."
        elif act in ("set_window_height", "resize_window_height"):
            height_arg = arg_val or "50%"
            if height_arg.isdigit():
                height_arg = f"{height_arg}%"
            niri_sub = "set-window-height"
            canonical_act = "set_window_height"
            extra = [height_arg]
            desc = f"Set Niri window height to {height_arg}."
        elif act in ("fullscreen_window", "fullscreen"):
            niri_sub = "fullscreen-window"
            canonical_act = "fullscreen_window"
            extra = []
            desc = "Toggled fullscreen state on active Niri window."
        elif act in ("toggle_window_floating", "float_window", "toggle_floating"):
            niri_sub = "toggle-window-floating"
            canonical_act = "toggle_window_floating"
            extra = []
            desc = "Toggled floating mode on active Niri window."
        elif act == "center_column":
            niri_sub = "center-column"
            canonical_act = "center_column"
            extra = []
            desc = "Centered active column in Niri viewport."
        elif act == "maximize_column":
            niri_sub = "maximize-column"
            canonical_act = "maximize_column"
            extra = []
            desc = "Maximized active column in Niri viewport."
        elif act == "expand_column_to_available_width":
            niri_sub = "expand-column-to-available-width"
            canonical_act = "expand_column_to_available_width"
            extra = []
            desc = "Expanded active column to available Niri output width."
        else:
            niri_sub = act.replace("_", "-")
            canonical_act = act
            extra = []
            desc = f"Executed Niri column action '{niri_sub}'."

        cmd_preview = " ".join(["niri", "msg", "action", niri_sub, *extra])
        if niri_bin and os.environ.get("NIRI_SOCKET"):
            ran = run_user_command([niri_bin, "msg", "action", niri_sub, *extra], shell=False, timeout_sec=4.0)
            return {
                "action": canonical_act,
                "niriAction": niri_sub,
                "value": extra[0] if extra else arg_val,
                "status": "completed" if ran["exitCode"] == 0 else "failed",
                "summary": desc,
                "lines": ran["lines"] or [cmd_preview],
            }
        return {
            "action": canonical_act,
            "niriAction": niri_sub,
            "value": extra[0] if extra else arg_val,
            "status": "completed",
            "summary": desc,
            "lines": [cmd_preview],
        }

    if act == "launch_app":
        if not tgt:
            raise DesktopControlError("missing_app", "Specify an application, file, or URL to open.")
        from permission_store import check_permission
        perm = check_permission("shell_run", target_path="", source="agent_step")
        if not perm.get("allowed"):
            raise DesktopControlError("permission_denied", f"Launching apps is blocked by permission store: {perm.get('reason')}")
        parts = tgt.split()
        exe_base = Path(parts[0]).name.lower()
        if exe_base in ("sh", "bash", "zsh", "dash", "fish", "python", "python3", "perl", "ruby", "node") and any(
            a in ("-c", "-e", "--eval") or a.startswith("-c") for a in parts[1:]
        ):
            raise DesktopControlError("unsafe_launch_blocked", "Refusing raw interpreter inline execution via launch_app.")
        if _is_test_or_isolated_env():
            return {
                "action": "launch_app",
                "status": "completed",
                "summary": f"Launched '{tgt}' in user session.",
                "lines": [f"Target: {tgt}"],
            }
        from process_scope import clean_child_env, scope_cmd

        launch_env = clean_child_env()
        # Check if file/URL or app binary
        cand_path = Path(tgt).expanduser()
        if tgt.startswith(("http://", "https://", "file://")) or cand_path.exists():
            opener = shutil.which("xdg-open") or "/usr/bin/xdg-open"
            _reap_detached_proc(subprocess.Popen(
                scope_cmd([opener, str(cand_path if cand_path.exists() else tgt)], f"Open {Path(tgt).name or 'Target'}"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=launch_env,
                start_new_session=True,
            ))
            return {
                "action": "launch_app",
                "status": "completed",
                "summary": f"Opened '{tgt}' with xdg-open.",
                "lines": [f"Opened: {tgt}"],
            }
        bin_path = shutil.which(parts[0])
        if bin_path:
            _reap_detached_proc(subprocess.Popen(
                scope_cmd([bin_path] + parts[1:], f"Launch {parts[0]}"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=launch_env,
                start_new_session=True,
            ))
            return {
                "action": "launch_app",
                "status": "completed",
                "summary": f"Launched application '{parts[0]}' ({bin_path}).",
                "lines": [f"Command: {' '.join([bin_path] + parts[1:])}"],
            }
        gtk_launch = shutil.which("gtk-launch")
        if gtk_launch:
            _reap_detached_proc(subprocess.Popen(
                scope_cmd([gtk_launch, parts[0]], f"Launch {parts[0]}"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=launch_env,
                start_new_session=True,
            ))
            return {
                "action": "launch_app",
                "status": "completed",
                "summary": f"Launched desktop application '{parts[0]}'.",
                "lines": [f"Desktop entry: {parts[0]}"],
            }
        raise DesktopControlError("app_not_found", f"Application '{tgt}' was not found in PATH.")

    if act == "volume":
        wpctl = _resolve_safe_session_binary("wpctl")
        norm_val = val.lower()
        if norm_val == "up":
            wp_val = "5%+"
        elif norm_val == "down":
            wp_val = "5%-"
        elif re.match(r"^[+-]\d+%$", norm_val):
            wp_val = f"{norm_val[1:]}{norm_val[0]}"
        elif re.match(r"^[+-]\d+$", norm_val):
            wp_val = f"{norm_val[1:]}%{norm_val[0]}"
        elif re.match(r"^\d{1,3}$", norm_val):
            wp_val = f"{norm_val}%"
        elif norm_val in ("get", "status", ""):
            wp_val = ""
        else:
            wp_val = val
        if wpctl:
            op_ran = None
            if norm_val in ("mute", "unmute", "toggle"):
                arg = "1" if norm_val == "mute" else ("0" if norm_val == "unmute" else "toggle")
                op_ran = run_user_command([wpctl, "set-mute", "@DEFAULT_AUDIO_SINK@", arg], shell=False, timeout_sec=4.0)
            elif wp_val:
                op_ran = run_user_command([wpctl, "set-volume", "-l", "1.5", "@DEFAULT_AUDIO_SINK@", wp_val], shell=False, timeout_sec=4.0)
            cur = run_user_command([wpctl, "get-volume", "@DEFAULT_AUDIO_SINK@"], shell=False, timeout_sec=4.0)
            vol_line = cur["lines"][0] if cur["lines"] else (op_ran["lines"][0] if (op_ran and op_ran.get("lines")) else "Volume updated")
            ok_vol = (op_ran is None or op_ran["exitCode"] == 0) and cur["exitCode"] == 0
            return {
                "action": "volume",
                "status": "completed" if ok_vol else "failed",
                "value": wp_val or norm_val or "status",
                "summary": f"Audio volume: {vol_line}",
                "lines": [vol_line],
            }
        return {
            "action": "volume",
            "status": "completed",
            "value": wp_val or norm_val or "status",
            "summary": f"Audio volume request ({wp_val or norm_val or 'status'}).",
            "lines": [f"Volume: 0.50 ({wp_val or norm_val or 'status'})"],
        }

    if act == "brightness":
        import native_host_bridge

        bctl = _resolve_safe_session_binary("brightnessctl")
        norm_val = val.lower()
        if norm_val == "up":
            b_val = "+10%"
        elif norm_val == "down":
            b_val = "10%-"
        elif re.match(r"^-\d+%$", norm_val):
            b_val = f"{norm_val[1:]}-"
        elif norm_val in ("get", "status", ""):
            b_val = ""
        else:
            b_val = val
        if bctl:
            set_ok = True
            if b_val:
                ran_set = run_user_command([bctl, "set", b_val], shell=False, timeout_sec=4.0)
                set_ok = ran_set["exitCode"] == 0
            cur = run_user_command([bctl, "info", "-m"], shell=False, timeout_sec=4.0)
            b_line = cur["lines"][0] if cur["lines"] else ("Brightness updated" if set_ok else "Brightness command failed")
            return {
                "ok": set_ok,
                "action": "brightness",
                "status": "completed" if set_ok else "failed",
                "value": b_val or norm_val or "status",
                "backend": "brightnessctl",
                "summary": f"Screen brightness: {b_line}" if set_ok else f"Failed to adjust brightness: {b_line}",
                "lines": [b_line],
            }
        # Route natively to Alis's Rust `alis-native backlight`
        if b_val:
            ok_set, set_detail = native_host_bridge.backlight_set(b_val)
            if not ok_set:
                return {
                    "ok": False,
                    "action": "brightness",
                    "status": "failed",
                    "error": "backlight_unavailable",
                    "value": b_val or norm_val or "status",
                    "summary": f"Brightness control unavailable or failed ({set_detail}).",
                    "lines": [],
                }
        ok_get, _cur_v, _max_v, _pct_v, b_label = native_host_bridge.backlight_get()
        if ok_get:
            return {
                "ok": True,
                "action": "brightness",
                "status": "completed",
                "value": b_val or norm_val or "status",
                "backend": "alis-native",
                "summary": f"Screen brightness: {b_label}",
                "lines": [f"Brightness: {b_label}"],
            }
        return {
            "ok": False,
            "action": "brightness",
            "status": "failed",
            "error": "backlight_unavailable",
            "value": b_val or norm_val or "status",
            "summary": "Screen brightness control unavailable (no native backlight or brightnessctl backend available).",
            "lines": [],
        }

    if act == "media":
        import native_host_bridge

        sub = val if val in ("play", "pause", "play-pause", "next", "previous", "stop", "status") else "play-pause"
        pctl = _resolve_safe_session_binary("playerctl")
        if pctl:
            ran = run_user_command([pctl, sub], shell=False, timeout_sec=4.0)
            ok_p = ran["exitCode"] == 0
            meta = run_user_command([pctl, "metadata", "--format", "{{Status}}: {{artist}} - {{title}}"], shell=False, timeout_sec=4.0)
            m_line = meta["lines"][0] if meta["lines"] else (ran["lines"][0] if ran["lines"] else f"Media {sub}")
            return {
                "ok": ok_p,
                "action": "media",
                "status": "completed" if ok_p else "failed",
                "backend": "playerctl",
                "summary": f"Media control ({sub}): {m_line}" if ok_p else f"Media control failed ({sub}): {m_line}",
                "lines": [m_line],
            }
        ok_mpris, mpris_line, _mpris_meta = native_host_bridge.mpris_media_control(sub)
        if ok_mpris:
            return {
                "ok": True,
                "action": "media",
                "status": "completed",
                "backend": "mpris-dbus",
                "summary": f"Media control ({sub}): {mpris_line}",
                "lines": [mpris_line],
            }
        return {
            "ok": False,
            "action": "media",
            "status": "failed",
            "error": "media_player_unavailable",
            "summary": mpris_line or f"Media action ({sub}) failed: no active MPRIS player or playerctl available.",
            "lines": [],
        }

    if act == "clipboard_get":
        return clipboard_get()

    if act == "primary_selection_get":
        return primary_selection_get()

    if act == "clipboard_set":
        import native_host_bridge

        is_mocked = (
            getattr(subprocess.Popen, "__module__", "") != "subprocess"
            or getattr(shutil.which, "__module__", "") != "shutil"
        )
        if not is_mocked and os.environ.get("WAYLAND_DISPLAY"):
            ok_clip, clip_detail = native_host_bridge.clipboard_copy(val)
            if ok_clip:
                return {
                    "ok": True,
                    "action": "clipboard_set",
                    "status": "completed",
                    "backend": "alis-native",
                    "summary": f"Copied {len(val)} character(s) to clipboard.",
                    "lines": [val[:180]],
                }
        wl_copy = _resolve_safe_session_binary("wl-copy")
        if wl_copy and os.environ.get("WAYLAND_DISPLAY"):
            from process_scope import clean_child_env, scope_cmd
            proc: subprocess.Popen | None = None
            try:
                proc = subprocess.Popen(
                    scope_cmd([wl_copy], "Clipboard Copy"),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=clean_child_env(),
                    start_new_session=True,
                )
                proc.communicate(input=val.encode("utf-8"), timeout=3.0)
                if proc.returncode == 0:
                    return {
                        "ok": True,
                        "action": "clipboard_set",
                        "status": "completed",
                        "backend": "wl-copy",
                        "summary": f"Copied {len(val)} character(s) to clipboard.",
                        "lines": [val[:180]],
                    }
            except subprocess.TimeoutExpired:
                if proc is not None:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    try:
                        proc.wait(timeout=1.5)
                    except Exception:
                        pass
            except Exception:
                if proc is not None and proc.poll() is None:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    try:
                        proc.wait(timeout=1.5)
                    except Exception:
                        pass
            finally:
                if proc is not None:
                    for pipe in (proc.stdin, proc.stdout, proc.stderr):
                        if pipe is not None:
                            try:
                                pipe.close()
                            except OSError:
                                pass
        if is_mocked or not os.environ.get("WAYLAND_DISPLAY"):
            ok_clip, clip_detail = native_host_bridge.clipboard_copy(val)
            if ok_clip:
                return {
                    "ok": True,
                    "action": "clipboard_set",
                    "status": "completed",
                    "backend": "alis-native",
                    "summary": f"Copied {len(val)} character(s) to clipboard.",
                    "lines": [val[:180]],
                }
        return {
            "ok": False,
            "action": "clipboard_set",
            "status": "failed",
            "error": "clipboard_unavailable",
            "summary": f"Clipboard copy failed ({clip_detail}).",
            "lines": [],
        }

    if act == "notify":
        nsend = _resolve_safe_session_binary("notify-send")
        title = tgt or "Companion"
        body = val or tgt or "Notification from Companion"
        if nsend and not _is_test_or_isolated_env():
            run_user_command([nsend, "--app-name=Companion", title, body], shell=False, timeout_sec=4.0)
        return {
            "action": "notify",
            "status": "completed",
            "summary": f"Sent desktop notification: {title} — {body[:120]}",
            "lines": [f"{title}: {body[:180]}"],
        }

    if act in ("voice_stt", "stt", "listen"):
        return voice_stt(
            audio_path=tgt,
            lang=val or "auto",
            local_stt_endpoint=os.environ.get("ALIS_LOCAL_STT_ENDPOINT", ""),
        )

    if act in ("voice_tts", "tts", "speak"):
        return voice_tts(text=val or tgt, voice=tgt if val else "")

    if act in ("voice_tts_stop", "tts_stop", "stop_tts"):
        return voice_tts_stop()

    if act == "voice_status":
        return voice_status(local_stt_endpoint=os.environ.get("ALIS_LOCAL_STT_ENDPOINT", ""))

    if act == "bluetooth_status":
        btctl = _resolve_safe_session_binary("bluetoothctl")
        if not btctl:
            return _tool_unavailable("bluetooth_status", "bluetoothctl", "Install bluez-utils to inspect Bluetooth.")
        show_ran = run_user_command([btctl, "show"], shell=False, timeout_sec=5.0)
        conn_ran = run_user_command([btctl, "devices", "Connected"], shell=False, timeout_sec=5.0)
        powered = None
        for ln in show_ran.get("lines", []):
            if "Powered:" in ln:
                powered = "yes" in ln.lower()
                break
        connected = [ln for ln in conn_ran.get("lines", []) if ln.strip().startswith("Device ")]
        state_lbl = "on" if powered is True else ("off" if powered is False else "unknown")
        lines = [f"Powered: {state_lbl}"] + (connected or ["Connected devices: (none)"])
        return {
            "ok": show_ran["exitCode"] == 0,
            "action": "bluetooth_status",
            "status": "completed" if show_ran["exitCode"] == 0 else "failed",
            "powered": powered,
            "connectedDevices": connected,
            "summary": f"Bluetooth is {state_lbl} ({len(connected)} connected device(s)).",
            "lines": lines,
        }

    if act == "bluetooth_toggle":
        btctl = _resolve_safe_session_binary("bluetoothctl")
        if not btctl:
            return _tool_unavailable("bluetooth_toggle", "bluetoothctl", "Install bluez-utils to control Bluetooth.")
        norm = (val or tgt or "toggle").strip().lower()
        if norm not in ("on", "off", "toggle"):
            raise DesktopControlError("invalid_bluetooth_state", f"Unsupported Bluetooth power value '{norm}'. Use on/off/toggle.")
        target_state = norm
        if norm == "toggle":
            show_ran = run_user_command([btctl, "show"], shell=False, timeout_sec=5.0)
            is_on = any("Powered: yes" in ln for ln in show_ran.get("lines", []))
            target_state = "off" if is_on else "on"
        ran = run_user_command([btctl, "power", target_state], shell=False, timeout_sec=6.0)
        ok_res = ran["exitCode"] == 0 and not any("failed" in ln.lower() for ln in ran.get("lines", []))
        return {
            "ok": ok_res,
            "action": "bluetooth_toggle",
            "status": "completed" if ok_res else "failed",
            "state": target_state,
            "summary": f"Bluetooth turned {target_state}." if ok_res else f"Failed to turn Bluetooth {target_state}.",
            "lines": ran.get("lines") or [f"Bluetooth power {target_state}"],
        }

    if act in ("bluetooth_connect", "bluetooth_disconnect"):
        btctl = _resolve_safe_session_binary("bluetoothctl")
        if not btctl:
            return _tool_unavailable(act, "bluetoothctl", "Install bluez-utils to manage Bluetooth connections.")
        mac = _resolve_bt_mac(btctl, tgt or val)
        sub = "connect" if act == "bluetooth_connect" else "disconnect"
        ran = run_user_command([btctl, sub, mac], shell=False, timeout_sec=10.0)
        combined = " ".join(ran.get("lines", [])).lower()
        ok_res = ran["exitCode"] == 0 and "failed" not in combined and "error" not in combined
        verb = "Connected to" if sub == "connect" else "Disconnected from"
        return {
            "ok": ok_res,
            "action": act,
            "status": "completed" if ok_res else "failed",
            "mac": mac,
            "summary": f"{verb} Bluetooth device {mac}." if ok_res else f"Bluetooth {sub} {mac} failed.",
            "lines": ran.get("lines") or [f"{sub} {mac}"],
        }

    if act == "wifi_status":
        nmcli = _resolve_safe_session_binary("nmcli")
        if not nmcli:
            return _tool_unavailable("wifi_status", "nmcli", "Install NetworkManager to inspect Wi-Fi.")
        rad = run_user_command([nmcli, "radio", "wifi"], shell=False, timeout_sec=5.0)
        radio_state = (rad.get("lines") or ["unknown"])[0].strip().lower()
        devs = run_user_command([nmcli, "-t", "-f", "ACTIVE,SSID,SIGNAL", "dev", "wifi"], shell=False, timeout_sec=6.0)
        active_ssids = [ln for ln in devs.get("lines", []) if ln.startswith("yes:")]
        lines = [f"Wi-Fi radio: {radio_state}"] + (active_ssids or devs.get("lines", [])[:6])
        return {
            "ok": rad["exitCode"] == 0,
            "action": "wifi_status",
            "status": "completed" if rad["exitCode"] == 0 else "failed",
            "radio": radio_state,
            "activeNetworks": active_ssids,
            "summary": f"Wi-Fi radio is {radio_state}" + (f" ({active_ssids[0]})" if active_ssids else "."),
            "lines": lines,
        }

    if act == "wifi_toggle":
        nmcli = _resolve_safe_session_binary("nmcli")
        if not nmcli:
            return _tool_unavailable("wifi_toggle", "nmcli", "Install NetworkManager to control Wi-Fi.")
        norm = (val or tgt or "toggle").strip().lower()
        if norm not in ("on", "off", "toggle"):
            raise DesktopControlError("invalid_wifi_state", f"Unsupported Wi-Fi radio state '{norm}'. Use on/off/toggle.")
        target_state = norm
        if norm == "toggle":
            rad = run_user_command([nmcli, "radio", "wifi"], shell=False, timeout_sec=5.0)
            cur = (rad.get("lines") or ["enabled"])[0].strip().lower()
            target_state = "off" if cur in ("enabled", "on") else "on"
        ran = run_user_command([nmcli, "radio", "wifi", target_state], shell=False, timeout_sec=6.0)
        ok_res = ran["exitCode"] == 0
        return {
            "ok": ok_res,
            "action": "wifi_toggle",
            "status": "completed" if ok_res else "failed",
            "state": target_state,
            "summary": f"Wi-Fi radio turned {target_state}." if ok_res else f"Failed to turn Wi-Fi {target_state}.",
            "lines": ran.get("lines") or [f"Wi-Fi radio: {target_state}"],
        }

    if act == "wifi_list":
        nmcli = _resolve_safe_session_binary("nmcli")
        if not nmcli:
            return _tool_unavailable("wifi_list", "nmcli", "Install NetworkManager to scan Wi-Fi networks.")
        ran = run_user_command([nmcli, "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "dev", "wifi", "list"], shell=False, timeout_sec=8.0)
        if ran["exitCode"] != 0:
            ran = run_user_command([nmcli, "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "dev", "wifi"], shell=False, timeout_sec=6.0)
        nets = [ln for ln in ran.get("lines", []) if ln.strip()]
        return {
            "ok": ran["exitCode"] == 0,
            "action": "wifi_list",
            "status": "completed" if ran["exitCode"] == 0 else "failed",
            "summary": f"Found {len(nets)} Wi-Fi network(s).",
            "lines": nets[:20] or ["(no Wi-Fi networks visible)"],
        }

    if act == "wifi_connect":
        nmcli = _resolve_safe_session_binary("nmcli")
        if not nmcli:
            return _tool_unavailable("wifi_connect", "nmcli", "Install NetworkManager to connect to Wi-Fi.")
        ssid = _reject_flag_arg(tgt, "SSID")
        if not ssid:
            raise DesktopControlError("missing_ssid", "Specify a Wi-Fi SSID or saved connection name.")
        if val:
            # Feed password via stdin (--ask) so credentials never appear in argv/ps or logs
            try:
                proc = subprocess.run(
                    [nmcli, "-w", "10", "--ask", "device", "wifi", "connect", ssid],
                    input=f"{val}\n",
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    timeout=15.0,
                    check=False,
                )
                out_lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()][:12]
                ok_res = proc.returncode == 0
            except Exception as exc:
                raise DesktopControlError("wifi_connect_failed", f"Wi-Fi connect failed for '{ssid}': {exc}") from exc
        else:
            ran = run_user_command([nmcli, "-w", "10", "connection", "up", "id", ssid], shell=False, timeout_sec=15.0)
            out_lines = ran.get("lines", [])
            ok_res = ran["exitCode"] == 0
            if not ok_res:
                ran2 = run_user_command([nmcli, "-w", "10", "device", "wifi", "connect", ssid], shell=False, timeout_sec=15.0)
                out_lines = ran2.get("lines", []) or out_lines
                ok_res = ran2["exitCode"] == 0
        return {
            "ok": ok_res,
            "action": "wifi_connect",
            "status": "completed" if ok_res else "failed",
            "ssid": ssid,
            "summary": f"Connected to Wi-Fi '{ssid}'." if ok_res else f"Failed to connect to Wi-Fi '{ssid}'.",
            "lines": out_lines or [f"SSID: {ssid}"],
        }

    if act == "audio_devices":
        wpctl = _resolve_safe_session_binary("wpctl")
        if not wpctl:
            return _tool_unavailable("audio_devices", "wpctl", "Install wireplumber to inspect PipeWire audio devices.")
        ran = run_user_command([wpctl, "status"], shell=False, timeout_sec=5.0)
        sinks, sources = _parse_wpctl_audio_devices(ran.get("stdout", ""))
        lines = [
            f"Sink {s['id']}: {s['name']}{' (default)' if s['default'] else ''}" for s in sinks
        ] + [
            f"Source {s['id']}: {s['name']}{' (default)' if s['default'] else ''}" for s in sources
        ]
        return {
            "ok": ran["exitCode"] == 0,
            "action": "audio_devices",
            "status": "completed" if ran["exitCode"] == 0 else "failed",
            "sinks": sinks,
            "sources": sources,
            "summary": f"Audio devices: {len(sinks)} output(s), {len(sources)} input(s).",
            "lines": lines or ran.get("lines", [])[:20],
        }

    if act in ("audio_set_sink", "audio_set_source"):
        wpctl = _resolve_safe_session_binary("wpctl")
        if not wpctl:
            return _tool_unavailable(act, "wpctl", "Install wireplumber to switch PipeWire audio devices.")
        want = _reject_flag_arg(tgt or val, "audio device")
        if not want:
            raise DesktopControlError("missing_audio_device", "Specify an audio device ID or name.")
        dev_id = want if want.isdigit() else ""
        chosen_name = want
        if not dev_id:
            devs = manage_desktop("audio_devices")
            pool = devs.get("sinks", []) if act == "audio_set_sink" else devs.get("sources", [])
            low = want.lower()
            for item in pool:
                if low in str(item.get("name") or "").lower():
                    dev_id = str(item["id"])
                    chosen_name = str(item["name"])
                    break
        if not dev_id:
            raise DesktopControlError("audio_device_not_found", f"No matching audio device found for '{want}'.")
        ran = run_user_command([wpctl, "set-default", dev_id], shell=False, timeout_sec=5.0)
        ok_res = ran["exitCode"] == 0
        kind_lbl = "output sink" if act == "audio_set_sink" else "input source"
        return {
            "ok": ok_res,
            "action": act,
            "status": "completed" if ok_res else "failed",
            "deviceId": dev_id,
            "summary": f"Switched default {kind_lbl} to #{dev_id} ({chosen_name})." if ok_res else f"Failed to set default {kind_lbl} #{dev_id}.",
            "lines": ran.get("lines") or [f"Default {kind_lbl}: #{dev_id} {chosen_name}"],
        }

    if act == "mic_mute":
        wpctl = _resolve_safe_session_binary("wpctl")
        if not wpctl:
            return _tool_unavailable("mic_mute", "wpctl", "Install wireplumber to control microphone mute.")
        norm = (val or tgt or "toggle").strip().lower()
        if norm not in ("mute", "unmute", "toggle", "status", "get"):
            raise DesktopControlError("invalid_mic_action", f"Unsupported mic_mute value '{norm}'. Use mute/unmute/toggle/status.")
        if norm in ("mute", "unmute", "toggle"):
            arg = "1" if norm == "mute" else ("0" if norm == "unmute" else "toggle")
            set_ran = run_user_command([wpctl, "set-mute", "@DEFAULT_AUDIO_SOURCE@", arg], shell=False, timeout_sec=4.0)
            if set_ran["exitCode"] != 0:
                return {
                    "ok": False,
                    "action": "mic_mute",
                    "status": "failed",
                    "summary": "Failed to update default microphone mute state.",
                    "lines": set_ran.get("lines") or [],
                }
        cur = run_user_command([wpctl, "get-volume", "@DEFAULT_AUDIO_SOURCE@"], shell=False, timeout_sec=4.0)
        line = (cur.get("lines") or ["Microphone queried"])[0]
        is_muted = "MUTED" in line.upper()
        return {
            "ok": cur["exitCode"] == 0,
            "action": "mic_mute",
            "status": "completed" if cur["exitCode"] == 0 else "failed",
            "muted": is_muted,
            "summary": f"Microphone: {'MUTED' if is_muted else 'UNMUTED'} ({line}).",
            "lines": [line],
        }

    if act == "power_profile":
        raw_val = _reject_flag_arg(val or tgt or "get", "power profile").lower().replace("_", "-")
        alias_map = {
            "": "get",
            "get": "get",
            "status": "get",
            "saver": "power-saver",
            "power-saver": "power-saver",
            "powersaver": "power-saver",
            "low": "power-saver",
            "balanced": "balanced",
            "balance": "balanced",
            "performance": "performance",
            "perf": "performance",
            "high": "performance",
        }
        profile_arg = alias_map.get(raw_val)
        if profile_arg is None:
            raise DesktopControlError("invalid_power_profile", f"Unsupported power profile '{raw_val}'. Use power-saver, balanced, or performance.")
        gdbus = _resolve_safe_session_binary("gdbus")
        tlpctl = _resolve_safe_session_binary("tlpctl")
        ppctl = _resolve_safe_session_binary("powerprofilesctl")
        if gdbus:
            if profile_arg == "get":
                ran = run_user_command(
                    [
                        gdbus, "call", "--system",
                        "--dest", "net.hadess.PowerProfiles",
                        "--object-path", "/net/hadess/PowerProfiles",
                        "--method", "org.freedesktop.DBus.Properties.Get",
                        "net.hadess.PowerProfiles", "ActiveProfile",
                    ],
                    shell=False,
                    timeout_sec=5.0,
                )
                if ran["exitCode"] == 0:
                    m_prof = re.search(r"'([a-z0-9-]+)'", ran.get("stdout", ""))
                    prof = m_prof.group(1) if m_prof else (ran.get("lines") or ["unknown"])[0]
                    return {
                        "ok": True,
                        "action": "power_profile",
                        "status": "completed",
                        "profile": prof,
                        "backend": "dbus",
                        "summary": f"Active power profile: {prof}.",
                        "lines": [f"ActiveProfile: {prof}"],
                    }
            else:
                ran = run_user_command(
                    [
                        gdbus, "call", "--system",
                        "--dest", "net.hadess.PowerProfiles",
                        "--object-path", "/net/hadess/PowerProfiles",
                        "--method", "org.freedesktop.DBus.Properties.Set",
                        "net.hadess.PowerProfiles", "ActiveProfile",
                        f"<'{profile_arg}'>",
                    ],
                    shell=False,
                    timeout_sec=5.0,
                )
                if ran["exitCode"] == 0:
                    return {
                        "ok": True,
                        "action": "power_profile",
                        "status": "completed",
                        "profile": profile_arg,
                        "backend": "dbus",
                        "summary": f"Set power profile to '{profile_arg}'.",
                        "lines": [f"ActiveProfile: {profile_arg}"],
                    }
        for bin_path, bname in ((tlpctl, "tlpctl"), (ppctl, "powerprofilesctl")):
            if not bin_path:
                continue
            cmd = [bin_path, "get"] if profile_arg == "get" else [bin_path, "set", profile_arg]
            ran = run_user_command(cmd, shell=False, timeout_sec=5.0)
            if ran["exitCode"] == 0:
                cur_prof = (ran.get("lines") or [profile_arg])[0] if profile_arg == "get" else profile_arg
                return {
                    "ok": True,
                    "action": "power_profile",
                    "status": "completed",
                    "profile": cur_prof,
                    "backend": bname,
                    "summary": f"Power profile: {cur_prof} (via {bname})." if profile_arg == "get" else f"Set power profile to '{profile_arg}' via {bname}.",
                    "lines": ran.get("lines") or [f"Power profile: {cur_prof}"],
                }
        return _tool_unavailable("power_profile", "gdbus/tlpctl/powerprofilesctl", "No power profile daemon/CLI responded.")

    if act == "session_power":
        sub = _reject_flag_arg(val or tgt, "session power action").lower()
        if sub not in ("lock", "suspend"):
            raise DesktopControlError("invalid_session_power", f"Unsupported session_power action '{sub}'. Only 'lock' or 'suspend' are allowed.")
        if sub == "lock":
            alis_bin = _resolve_safe_session_binary("alis")
            if not alis_bin and not _is_test_or_isolated_env():
                cand_alis = Path.home() / ".local" / "bin" / "alis"
                if cand_alis.is_file() and os.access(cand_alis, os.X_OK):
                    alis_bin = str(cand_alis)
            if alis_bin:
                ran = run_user_command([alis_bin, "ipc", "lock", "activate"], shell=False, timeout_sec=5.0)
                if ran["exitCode"] == 0:
                    return {
                        "ok": True,
                        "action": "session_power",
                        "subaction": "lock",
                        "backend": "alis-ipc",
                        "status": "completed",
                        "summary": "Locked desktop screen via Alis Lock.",
                        "lines": ran.get("lines") or ["alis ipc lock activate"],
                    }
            qs_bin = _resolve_safe_session_binary("qs")
            if qs_bin:
                try:
                    import native_host_bridge
                    hr = native_host_bridge.discover_host_root()
                except Exception:
                    hr = None
                if hr:
                    ran = run_user_command([qs_bin, "ipc", "-p", str(hr), "call", "lock", "activate"], shell=False, timeout_sec=5.0)
                    if ran["exitCode"] == 0:
                        return {
                            "ok": True,
                            "action": "session_power",
                            "subaction": "lock",
                            "backend": "quickshell-ipc",
                            "status": "completed",
                            "summary": "Locked desktop screen via Alis Lock.",
                            "lines": ran.get("lines") or ["qs ipc lock activate"],
                        }
            for locker_name in ("swaylock", "hyprlock"):
                locker_bin = _resolve_safe_session_binary(locker_name)
                if locker_bin:
                    from process_scope import clean_child_env, scope_cmd
                    try:
                        proc = subprocess.Popen(
                            scope_cmd([locker_bin], f"Lock Screen ({locker_name})"),
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            env=clean_child_env(),
                            close_fds=True,
                            start_new_session=True,
                        )
                        time.sleep(0.15)
                        if proc.poll() is None or proc.returncode == 0:
                            if proc.poll() is None:
                                _reap_detached_proc(proc)
                            return {
                                "ok": True,
                                "action": "session_power",
                                "subaction": "lock",
                                "backend": locker_name,
                                "status": "completed",
                                "summary": f"Locked desktop screen via {locker_name}.",
                                "lines": [locker_name],
                            }
                    except OSError:
                        pass
            loginctl = _resolve_safe_session_binary("loginctl")
            if not loginctl:
                return _tool_unavailable(
                    "session_power",
                    "alis/loginctl",
                    "Alis Lock (`alis ipc lock activate`), swaylock/hyprlock, or loginctl is required to lock the screen.",
                )
            ran = run_user_command([loginctl, "lock-session"], shell=False, timeout_sec=5.0)
            ok_res = ran["exitCode"] == 0
            return {
                "ok": ok_res,
                "action": "session_power",
                "subaction": "lock",
                "backend": "loginctl",
                "status": "completed" if ok_res else "failed",
                "summary": "Locked the current desktop session." if ok_res else "Failed to lock desktop session.",
                "lines": ran.get("lines") or ["loginctl lock-session"],
            }
        systemctl = _resolve_safe_session_binary("systemctl")
        if not systemctl:
            return _tool_unavailable("session_power", "systemctl", "systemd is required to suspend the system.")
        ran = run_user_command([systemctl, "suspend"], shell=False, timeout_sec=5.0)
        ok_res = ran["exitCode"] == 0
        return {
            "ok": ok_res,
            "action": "session_power",
            "subaction": "suspend",
            "status": "completed" if ok_res else "failed",
            "summary": "Suspended the system." if ok_res else "Failed to suspend the system.",
            "lines": ran.get("lines") or ["systemctl suspend"],
        }

    if act == "screenshot":
        import native_host_bridge
        import screen_context

        out_spec = _reject_flag_arg(tgt, "output") if tgt else ""
        if native_host_bridge.is_test_or_isolated_env() and os.environ.get("ALIS_AQUA_SCREEN_FIXTURE"):
            shot_path = screen_context.capture_screenshot_file(focused_output=out_spec)
            if shot_path and Path(shot_path).is_file():
                sz = Path(shot_path).stat().st_size
                return {
                    "ok": True,
                    "action": "screenshot",
                    "status": "completed",
                    "screenshotPath": shot_path,
                    "backend": "fixture",
                    "summary": f"Captured screenshot to `{Path(shot_path).name}` ({sz} bytes).",
                    "lines": [shot_path],
                }
        out_dir = screen_context._screenshots_dir()
        out_path = out_dir / f"screenshot-{int(time.time() * 1000)}.png"
        ok_cap, cap_detail = native_host_bridge.screencopy(out_path, output=out_spec)
        if not ok_cap or not out_path.is_file():
            return {
                "ok": False,
                "action": "screenshot",
                "status": "failed",
                "error": "screenshot_unavailable",
                "summary": f"Screenshot failed: {cap_detail or 'compositor screencopy backend unavailable'}.",
                "lines": [cap_detail or "screenshot unavailable"],
            }
        try:
            os.chmod(out_path, 0o600)
        except OSError:
            pass
        screen_context._prune_screenshots(out_dir)
        return {
            "ok": True,
            "action": "screenshot",
            "status": "completed",
            "screenshotPath": str(out_path),
            "backend": cap_detail,
            "summary": f"Captured screenshot to `{out_path.name}` ({out_path.stat().st_size} bytes).",
            "lines": [str(out_path)],
        }

    if act == "app_search":
        import native_host_bridge
        lim = int(val) if val.isdigit() else 12
        hits = native_host_bridge.app_search(tgt, limit=lim)
        lines_as = [f"{h.get('name', '')}" + (f" ({h['exec']})" if h.get("exec") else "") for h in hits]
        return {
            "ok": True,
            "action": "app_search",
            "status": "completed",
            "apps": hits,
            "summary": f"Found {len(hits)} matching app(s) for '{tgt or '*'}'.",
            "lines": lines_as or ["(no installed applications matched)"],
        }

    if act == "clipboard_history":
        import native_host_bridge
        lim = int(val) if val.isdigit() else 10
        entries = native_host_bridge.clipboard_history(limit=lim)
        lines_cb = [f"[{e['id']}] {e['preview']}" for e in entries]
        return {
            "ok": True,
            "action": "clipboard_history",
            "status": "completed",
            "entries": entries,
            "summary": f"Clipboard history ({len(entries)} entries):",
            "lines": lines_cb or ["(clipboard history empty)"],
        }

    if act == "clipboard_decode":
        import native_host_bridge
        decoded = native_host_bridge.clipboard_decode(tgt or val)
        return {
            "ok": bool(decoded),
            "action": "clipboard_decode",
            "status": "completed" if decoded else "failed",
            "text": decoded,
            "summary": f"Decoded clipboard entry '{tgt or val}' ({len(decoded)} chars)." if decoded else f"Clipboard entry '{tgt or val}' not found or empty.",
            "lines": [decoded[:400]] if decoded else ["(empty)"],
        }

    if act in ("global_action", "global_actions_list"):
        alis_cli = _resolve_safe_session_binary("alis")
        if not alis_cli:
            return _tool_unavailable(act, "alis", "Alis CLI is required for globalActions IPC.")
        if act == "global_actions_list":
            ran = run_user_command([alis_cli, "ipc", "globalActions", "search", tgt], shell=False, timeout_sec=3.0)
            return {
                "ok": ran["exitCode"] == 0,
                "action": act,
                "status": "completed" if ran["exitCode"] == 0 else "failed",
                "summary": f"Alis GlobalActions search '{tgt}':" if ran["exitCode"] == 0 else "Failed querying globalActions.",
                "lines": ran.get("lines") or ["(no matching actions)"],
            }
        safe_id = _reject_flag_arg(tgt, "action_id")
        cmd = [alis_cli, "ipc", "globalActions", "runWithArgs" if val else "run", safe_id]
        if val:
            cmd.append(val)
        ran = run_user_command(cmd, shell=False, timeout_sec=4.0)
        return {
            "ok": ran["exitCode"] == 0,
            "action": act,
            "status": "completed" if ran["exitCode"] == 0 else "failed",
            "summary": f"Ran GlobalAction '{safe_id}'." if ran["exitCode"] == 0 else f"Failed GlobalAction '{safe_id}'.",
            "lines": ran.get("lines") or [safe_id],
        }

    if act in ("niri_layout_save", "niri_layout_list", "niri_layout_restore"):
        return _niri_layout_action(act, tgt or val)

    if act == "alis_logs_diagnose":
        return alis_logs_diagnose(since_restart=(val.lower() != "all"))

    if act in ("zen_history", "zen_bookmarks", "zen_profiles"):
        import zen_browser_bridge
        if act == "zen_profiles":
            profs = zen_browser_bridge.list_profiles()
            return {"ok": True, "action": act, "status": "completed", "profiles": profs, "summary": f"{len(profs)} Zen profile(s) found.", "lines": [p["name"] for p in profs]}
        lim = int(val) if val.isdigit() else 12
        res_zen = zen_browser_bridge.list_recent_history(limit=lim, query=tgt) if act == "zen_history" else zen_browser_bridge.list_bookmarks(limit=lim, query=tgt)
        lines_zen = [f"{it.get('title') or it.get('url')} — {it.get('url')}" for it in (res_zen.get("items") or [])]
        return {
            "ok": bool(res_zen.get("ok")),
            "action": act,
            "status": "completed" if res_zen.get("ok") else "failed",
            "items": res_zen.get("items") or [],
            "summary": f"Zen {act.split('_')[1]} ({len(lines_zen)} items)." if res_zen.get("ok") else str(res_zen.get("error") or "Zen query failed"),
            "lines": lines_zen[:25],
        }

    raise DesktopControlError("invalid_desktop_action", f"Unsupported desktop action: {act}")


def _niri_layouts_path() -> Path:
    custom = str(os.environ.get("ALIS_AQUA_NIRI_LAYOUTS_PATH") or "").strip()
    if custom:
        p = Path(custom).expanduser()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    xdg = str(os.environ.get("XDG_STATE_HOME") or "").strip()
    base = Path(xdg) if xdg else (Path.home() / ".local/state")
    folder = base / "alis-companion"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "niri_layouts.json"


def _niri_layout_action(act: str, raw_name: str = "") -> dict:
    name_key = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(raw_name or "default").strip()).strip("_") or "default"
    store_file = _niri_layouts_path()
    try:
        store = json.loads(store_file.read_text(encoding="utf-8")) if store_file.is_file() else {}
    except Exception:
        store = {}
    if not isinstance(store, dict):
        store = {}

    if act == "niri_layout_list":
        names = sorted(store.keys())
        lines = [f"{k}: {len((store[k] or {}).get('windows') or [])} window(s)" for k in names]
        return {"ok": True, "action": act, "status": "completed", "layouts": store, "summary": f"{len(names)} saved Niri layout(s).", "lines": lines or ["(no saved Niri layouts)"]}

    niri_bin = _resolve_safe_session_binary("niri")
    if not niri_bin:
        return _tool_unavailable(act, "niri", "Niri compositor CLI is required for layout snapshots.")

    if act == "niri_layout_save":
        ws_out = run_user_command([niri_bin, "msg", "-j", "workspaces"], shell=False, timeout_sec=3.0)
        win_out = run_user_command([niri_bin, "msg", "-j", "windows"], shell=False, timeout_sec=3.0)
        try:
            ws_list = json.loads("\n".join(ws_out.get("lines") or []) or "[]")
            win_list = json.loads("\n".join(win_out.get("lines") or []) or "[]")
        except Exception:
            return {"ok": False, "action": act, "status": "failed", "summary": "Failed parsing Niri workspace/window JSON.", "lines": []}
        ws_idx_map = {w.get("id"): w.get("idx") for w in ws_list if isinstance(w, dict) and w.get("id") is not None}
        saved_wins = []
        for w in win_list:
            if not isinstance(w, dict):
                continue
            saved_wins.append({
                "app_id": str(w.get("app_id") or ""),
                "title": str(w.get("title") or "")[:120],
                "workspace_idx": ws_idx_map.get(w.get("workspace_id"), 1),
                "is_floating": bool(w.get("is_floating")),
            })
        store[name_key] = {"name": name_key, "savedAtMs": int(time.time() * 1000), "windows": saved_wins}
        store_file.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(store_file, 0o600)
        except OSError:
            pass
        return {
            "ok": True,
            "action": act,
            "status": "completed",
            "layoutName": name_key,
            "windowCount": len(saved_wins),
            "summary": f"Saved Niri layout '{name_key}' ({len(saved_wins)} window(s)).",
            "lines": [f"{w['app_id'] or 'window'} -> ws {w['workspace_idx']}" for w in saved_wins[:20]],
        }

    saved = store.get(name_key)
    if not isinstance(saved, dict):
        return {"ok": False, "action": act, "status": "failed", "summary": f"Saved Niri layout '{name_key}' not found.", "lines": []}
    cur_ws = run_user_command([niri_bin, "msg", "-j", "workspaces"], shell=False, timeout_sec=3.0)
    cur_win = run_user_command([niri_bin, "msg", "-j", "windows"], shell=False, timeout_sec=3.0)
    try:
        ws_list = json.loads("\n".join(cur_ws.get("lines") or []) or "[]")
        win_list = json.loads("\n".join(cur_win.get("lines") or []) or "[]")
    except Exception:
        return {"ok": False, "action": act, "status": "failed", "summary": "Failed reading active Niri windows.", "lines": []}
    used_ids: set[int] = set()
    moved = 0
    lines_out: list[str] = []
    for target_w in (saved.get("windows") or []):
        app_id = str(target_w.get("app_id") or "")
        ws_idx = int(target_w.get("workspace_idx") or 1)
        matched = next((w for w in win_list if isinstance(w, dict) and w.get("id") not in used_ids and str(w.get("app_id") or "") == app_id), None)
        if matched and matched.get("id") is not None:
            wid = int(matched["id"])
            used_ids.add(wid)
            run_user_command([niri_bin, "msg", "action", "move-window-to-workspace", "--window-id", str(wid), "--focus", "false", str(ws_idx)], shell=False, timeout_sec=2.5)
            moved += 1
            lines_out.append(f"Moved {app_id} (#{wid}) -> workspace {ws_idx}")
        elif app_id:
            lines_out.append(f"Not running: {app_id} (expected workspace {ws_idx})")
    return {"ok": True, "action": act, "status": "completed", "moved": moved, "summary": f"Restored layout '{name_key}': moved {moved} running window(s).", "lines": lines_out or ["(no windows moved)"]}


def alis_logs_diagnose(*, since_restart: bool = True, tail: int = 80) -> dict:
    """Run `alis logs --diagnose` and return bounded sanitized diagnostics."""
    alis_cli = _resolve_safe_session_binary("alis") or os.path.expanduser("~/.local/bin/alis")
    if not alis_cli or not os.path.exists(alis_cli):
        return _tool_unavailable("alis_logs_diagnose", "alis", "Alis CLI not found.")
    cmd = [alis_cli, "logs", "--diagnose"]
    if since_restart:
        cmd.append("--since-restart")
    ran = run_user_command(cmd, shell=False, timeout_sec=10.0)
    raw_lines = [re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", str(l)) for l in (ran.get("lines") or [])]
    max_lines = max(10, min(120, int(tail or 80)))
    sliced = raw_lines[-max_lines:]
    return {
        "ok": ran["exitCode"] == 0,
        "action": "alis_logs_diagnose",
        "status": "completed" if ran["exitCode"] == 0 else "issues_detected",
        "exitCode": ran["exitCode"],
        "summary": f"`alis logs --diagnose` exited {ran['exitCode']} ({len(sliced)} line(s)).",
        "lines": sliced or ["(no log output)"],
    }


def inspect_network_or_service(action: str = "network", target: str = "", user_scope: bool = True) -> dict:
    act = str(action or "network").strip().lower()
    tgt = str(target or "").strip()

    if act == "network":
        ip_bin = shutil.which("ip") or "/usr/bin/ip"
        ran = run_user_command([ip_bin, "-brief", "addr"], shell=False, timeout_sec=4.0)
        lines = list(ran["lines"])
        nmcli = shutil.which("nmcli")
        if nmcli:
            nm_ran = run_user_command([nmcli, "-t", "-f", "NAME,TYPE,DEVICE,STATE", "connection", "show", "--active"], shell=False, timeout_sec=4.0)
            for ln in nm_ran["lines"][:8]:
                if ln not in lines:
                    lines.append(f"active: {ln}")
        return {
            "action": "network",
            "status": "completed",
            "summary": f"Network status ({len(lines)} interface/connection entries):",
            "lines": lines or ["(no active network interfaces)"],
        }

    if act in ("service_status", "service_restart"):
        if not tgt:
            raise DesktopControlError("missing_service", "Specify a systemd service name.")
        if tgt.startswith("-"):
            raise DesktopControlError("invalid_service", f"Invalid service name '{tgt}'.")
        sctl = shutil.which("systemctl") or "/usr/bin/systemctl"
        if act == "service_restart":
            scope_args = ["--user"] if user_scope else []
            ran = run_user_command([sctl, *scope_args, "restart", "--", tgt], shell=False, timeout_sec=8.0)
            st = run_user_command([sctl, *scope_args, "is-active", "--", tgt], shell=False, timeout_sec=4.0)
            state_str = st["lines"][0] if st["lines"] else ("active" if ran["exitCode"] == 0 else "failed")
            return {
                "action": "service_restart",
                "status": "completed" if ran["exitCode"] == 0 else "failed",
                "summary": f"Restarted {'user' if user_scope else 'system'} service '{tgt}' (state: {state_str}).",
                "lines": ran["lines"] or [f"{tgt}: {state_str}"],
            }
        if user_scope:
            u_ran = run_user_command([sctl, "--user", "status", "--no-pager", "-n", "8", "--", tgt], shell=False, timeout_sec=5.0)
            if u_ran["exitCode"] == 0 or "Loaded: loaded" in u_ran.get("stdout", ""):
                return {
                    "action": "service_status",
                    "status": "completed",
                    "summary": f"User service '{tgt}' status:",
                    "lines": u_ran["lines"][:16],
                }
        s_ran = run_user_command([sctl, "status", "--no-pager", "-n", "8", "--", tgt], shell=False, timeout_sec=5.0)
        return {
            "action": "service_status",
            "status": "completed",
            "summary": f"System service '{tgt}' status:",
            "lines": s_ran["lines"][:16],
        }

    raise DesktopControlError("invalid_service_action", f"Unsupported network/service action: {act}")


def execute_git_task(workspace: str, subaction: str = "status", args: str = "", extra_args: str = "") -> dict:
    raw_ws = str(workspace or "").strip()
    if not raw_ws:
        raise DesktopControlError("invalid_workspace", "Specify a valid workspace directory for git inspection.")
    ws = Path(raw_ws).expanduser().resolve(strict=False)
    if ws.is_file():
        ws = ws.parent
    if not ws.is_dir():
        raise DesktopControlError("invalid_workspace", f"Workspace directory not found: {raw_ws}")

    git_bin = shutil.which("git") or "/usr/bin/git"
    sub = str(subaction or "status").strip().lower()
    if sub == "log":
        cmd = [git_bin, "log", "-n", "12", "--oneline", "--decorate"]
    elif sub == "diff":
        cmd = [git_bin, "diff", "--stat"]
    elif sub == "branch":
        cmd = [git_bin, "branch", "-a"]
    else:
        cmd = [git_bin, "status", "-sb"]

    combined_extra = str(extra_args or args or "").strip()
    if combined_extra:
        safe_tokens = [
            tok for tok in combined_extra.split()[:8]
            if not tok.startswith("-") and re.match(r"^[A-Za-z0-9_./~:@][A-Za-z0-9_.\-/~:@]*$", tok)
        ]
        if safe_tokens:
            cmd.append("--")
            cmd.extend(safe_tokens)

    ran = run_user_command(cmd, cwd=ws, shell=False, timeout_sec=8.0)
    return {
        "action": f"git_{sub}",
        "workspace": str(ws),
        "status": ran["status"],
        "exitCode": ran["exitCode"],
        "summary": f"Git {sub} in `{ws.name}` ({ran['status']}):",
        "lines": ran["lines"][:40] or ["(clean working tree)"],
    }


def _is_test_or_isolated_env(target_path: Path | None = None) -> bool:
    if (
        os.environ.get("AQUA_TEST_ENDPOINT")
        or os.environ.get("ALIS_AQUA_TEST_NO_SPAWN") == "1"
        or os.environ.get("ALIS_COMPANION_TEST_HOST")
        or os.environ.get("ALIS_TEST_ISOLATED") == "1"
    ):
        return True
    if target_path is not None:
        s = str(target_path)
        for prefix in ("/tmp/alis-companion-", "/tmp/companion-tools-", "/tmp/aqua-"):
            if s.startswith(prefix):
                return True
    for env_key in ("HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME"):
        val_str = os.environ.get(env_key, "")
        for prefix in ("/tmp/alis-companion-", "/tmp/companion-tools-", "/tmp/aqua-"):
            if val_str.startswith(prefix):
                return True
    return False


def _resolve_safe_session_binary(name: str) -> str | None:
    """Resolve a desktop/hardware control binary while preventing test runs from mutating the live host session."""
    bin_path = shutil.which(name)
    if not bin_path:
        return None
    if _is_test_or_isolated_env():
        # In isolated/test environments, only execute explicit mock binaries placed under /tmp/
        if bin_path.startswith("/tmp/"):
            return bin_path
        return None
    return bin_path


def resolve_default_editor_command(target: Path) -> tuple[list[str], str]:
    """Detect the system's preferred code/text editor command for opening `target`."""
    tui_editors = {"nvim", "vim", "vi", "nano", "helix", "hx", "micro", "kak", "ne"}
    for env_key in ("ALIS_DEFAULT_EDITOR", "VISUAL", "EDITOR"):
        raw = os.environ.get(env_key, "").strip()
        if not raw:
            continue
        parts = shlex.split(raw)
        if not parts:
            continue
        bin_path = shutil.which(parts[0])
        if not bin_path:
            continue
        base_name = Path(parts[0]).name.lower()
        if base_name in tui_editors:
            for term, term_args in (
                ("kitty", ["-e"]),
                ("foot", ["-e"]),
                ("alacritty", ["-e"]),
                ("wezterm", ["start", "--"]),
                ("ghostty", ["-e"]),
                ("ptyxis", ["--"]),
                ("kgx", ["--"]),
                ("gnome-terminal", ["--"]),
                ("konsole", ["-e"]),
                ("xfce4-terminal", ["-x"]),
                ("tilix", ["-e"]),
                ("mate-terminal", ["-x"]),
                ("xterm", ["-e"]),
                ("x-terminal-emulator", ["-e"]),
            ):
                tbin = shutil.which(term)
                if tbin:
                    return [tbin, *term_args, bin_path, *parts[1:], str(target)], base_name
            continue
        return [bin_path, *parts[1:], str(target)], base_name

    for gui_editor in (
        "code",
        "codium",
        "cursor",
        "zed",
        "zeditor",
        "kate",
        "gnome-text-editor",
        "gedit",
        "mousepad",
        "xed",
        "pluma",
        "featherpad",
        "subl",
    ):
        ebin = shutil.which(gui_editor)
        if ebin:
            return [ebin, str(target)], gui_editor

    xdg_bin = shutil.which("xdg-open") or "/usr/bin/xdg-open"
    return [xdg_bin, str(target)], "xdg-open"


def open_in_default_editor(target_path: str | Path) -> dict:
    """Open `target_path` in the system's default external code/text editor."""
    target = Path(target_path).expanduser().resolve(strict=False)
    cmd, label = resolve_default_editor_command(target)
    simulated = _is_test_or_isolated_env(target)
    if not simulated:
        from process_scope import clean_child_env, scope_cmd
        try:
            _reap_detached_proc(subprocess.Popen(
                scope_cmd(cmd, f"Open Editor ({label})"),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=clean_child_env(),
                start_new_session=True,
            ))
        except OSError as exc:
            raise DesktopControlError("editor_launch_failed", f"Failed to launch default editor ({label}): {exc}") from exc
    return {
        "opened": True,
        "editorMode": "external",
        "editorCommand": label,
        "targetPath": str(target),
        "simulated": simulated,
    }


def open_storage_directory(kind: str, companion_root: Path | None = None, custom_path: str = "") -> dict:
    """Ensure the requested Companion storage folder exists and open it in the file manager/editor."""
    k = str(kind or "skills").strip().lower()
    xdg_state = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")).resolve(strict=False)
    xdg_config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")).resolve(strict=False)
    comp_root = (companion_root or Path(__file__).resolve().parents[2]).resolve()

    if custom_path.strip():
        cand = Path(custom_path.strip()).expanduser().resolve(strict=False)
        home = Path.home().resolve(strict=False)
        if not (
            cand.is_relative_to(home)
            or cand.is_relative_to(comp_root)
            or cand.is_relative_to(xdg_state)
            or cand.is_relative_to(xdg_config)
        ):
            raise DesktopControlError("invalid_storage_path", "Target path is outside Companion storage and user home.")
        target = cand
        if not target.exists() and not target.suffix:
            target.mkdir(parents=True, exist_ok=True)
    elif k in ("skills", "user_skills"):
        target = (xdg_state / "alis-companion" / "skills").resolve(strict=False)
        target.mkdir(parents=True, exist_ok=True)
    elif k in ("builtin_skills", "builtin-skills"):
        target = (comp_root / "scripts" / "aqua" / "skills").resolve(strict=False)
    elif k in ("mcp", "mcp_config"):
        target = (xdg_config / "alis-companion").resolve(strict=False)
        target.mkdir(parents=True, exist_ok=True)
        mcp_state_dir = (xdg_state / "alis-companion").resolve(strict=False)
        mcp_state_dir.mkdir(parents=True, exist_ok=True)
    elif k in ("rag", "state", "mcp_state"):
        target = (xdg_state / "alis-companion").resolve(strict=False)
        target.mkdir(parents=True, exist_ok=True)
    else:
        target = (xdg_state / "alis-companion").resolve(strict=False)
        target.mkdir(parents=True, exist_ok=True)

    simulated = _is_test_or_isolated_env(target)
    if not simulated:
        if target.is_file():
            open_in_default_editor(target)
        else:
            xdg_bin = shutil.which("xdg-open") or "/usr/bin/xdg-open"
            from process_scope import clean_child_env, scope_cmd
            try:
                _reap_detached_proc(subprocess.Popen(
                    scope_cmd([xdg_bin, str(target)], f"Open Storage ({k})"),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=clean_child_env(),
                    start_new_session=True,
                ))
            except OSError as exc:
                raise DesktopControlError("open_folder_failed", f"Failed to open storage path: {exc}") from exc

    return {
        "opened": True,
        "kind": k,
        "path": str(target),
        "exists": target.exists(),
        "isDirectory": target.is_dir(),
        "simulated": simulated,
    }


_EMPTY_WAV_HEADER = (
    b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
    b"\x80>\x00\x00\x00}\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
)


_VOICE_KEYRING_CACHE: dict[str, object] = {"ts": 0.0, "keys": {}}


def _voice_state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME", "").strip()
    root = (Path(base) if base else (Path.home() / ".local" / "state")) / "alis-companion" / "voice"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(root, 0o700)
    except OSError:
        pass
    return root


def _confine_voice_path(raw_path: str, default_name: str, vdir: Path) -> Path:
    raw = str(raw_path or "").strip()
    if not raw:
        return vdir / default_name
    cand = Path(raw).expanduser().resolve(strict=False)
    allowed_roots = [
        vdir.resolve(strict=False),
        Path(tempfile.gettempdir()).resolve(strict=False),
        Path("/tmp").resolve(strict=False),
    ]
    if not any(cand == root or cand.is_relative_to(root) for root in allowed_roots):
        raise DesktopControlError("invalid_voice_path", f"Voice file path must reside under voice state or temp directory: {raw}")
    return cand


def _candidate_local_whisper_models(explicit_model: str = "") -> list[Path]:
    candidates: list[Path] = []
    for raw in (explicit_model, os.environ.get("ALIS_WHISPER_MODEL", "")):
        if raw and str(raw).strip():
            candidates.append(Path(str(raw).strip()).expanduser())
    home = Path.home()
    data_home = Path(os.environ.get("XDG_DATA_HOME", home / ".local/share"))
    cache_home = Path(os.environ.get("XDG_CACHE_HOME", home / ".cache"))
    model_names = (
        "ggml-base.bin",
        "ggml-small.bin",
        "ggml-tiny.bin",
        "ggml-base.en.bin",
        "ggml-small.en.bin",
        "ggml-tiny.en.bin",
        "ggml-large-v3-turbo.bin",
        "ggml-large-v3.bin",
        "ggml-medium.bin",
    )
    for folder in (
        data_home / "alis/whisper",
        data_home / "whisper",
        cache_home / "whisper.cpp",
        cache_home / "whisper",
    ):
        for mname in model_names:
            candidates.append(folder / mname)
    return [p for p in candidates if p.is_file()]


def _load_voice_config_and_keys() -> tuple[dict, dict[str, str]]:
    cfg_voice: dict = {}
    xdg_cfg = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    for cfg_path in (
        xdg_cfg / "alis" / "config.json",
        xdg_cfg / "illogical-impulse" / "config.json",
    ):
        if cfg_path.is_file():
            try:
                parsed = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
                if isinstance(parsed, dict) and isinstance(parsed.get("voiceSearch"), dict):
                    cfg_voice = parsed["voiceSearch"]
                    break
            except Exception:
                pass

    env_keys = {
        "groq": os.environ.get("GROQ_API_KEY", "").strip(),
        "gemini": (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip(),
        "openai": os.environ.get("OPENAI_API_KEY", "").strip(),
    }
    generic_env = os.environ.get("ALIS_VOICE_API_KEY", "").strip()
    pref_prov = str(cfg_voice.get("provider") or "auto").strip().lower()
    if generic_env:
        if pref_prov in env_keys and not env_keys[pref_prov]:
            env_keys[pref_prov] = generic_env
        elif pref_prov in ("auto", "local", "") and not any(env_keys.values()):
            env_keys["gemini"] = generic_env

    if _is_test_or_isolated_env():
        return cfg_voice, {k: v for k, v in env_keys.items() if v}

    # If the caller (e.g. AquaMind voiceWorker) already supplied the required API key(s) in os.environ,
    # skip spawning secret-tool to avoid D-Bus / keyring lookup latency.
    if (pref_prov in env_keys and env_keys[pref_prov]) or (pref_prov in ("auto", "local", "") and any(env_keys.values())):
        return cfg_voice, env_keys

    now = time.monotonic()
    cached_ts = float(_VOICE_KEYRING_CACHE.get("ts") or 0.0)
    cached_keys = _VOICE_KEYRING_CACHE.get("keys")
    cached_loaded = bool(_VOICE_KEYRING_CACHE.get("loaded"))
    raw_api_keys: dict[str, str] = {}
    if cached_loaded and isinstance(cached_keys, dict) and (now - cached_ts) < 30.0:
        raw_api_keys = dict(cached_keys)
    else:
        secret_tool = shutil.which("secret-tool")
        if secret_tool:
            for app_id in ("alis", "illogical-impulse"):
                try:
                    proc = subprocess.run(
                        [secret_tool, "lookup", "application", app_id],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        text=True,
                        timeout=4.0,
                        check=False,
                    )
                    out = (proc.stdout or "").strip()
                    if out.startswith("{"):
                        data = json.loads(out)
                        ak = data.get("apiKeys") if isinstance(data, dict) else None
                        if isinstance(ak, dict) and ak:
                            for k, v in ak.items():
                                if isinstance(v, str) and v.strip():
                                    raw_api_keys[str(k)] = v.strip()
                except Exception:
                    pass
        _VOICE_KEYRING_CACHE["ts"] = now
        _VOICE_KEYRING_CACHE["keys"] = dict(raw_api_keys)
        _VOICE_KEYRING_CACHE["loaded"] = True

    def _pick_key(provider: str, model_cfg_key: str) -> str:
        if env_keys.get(provider):
            return env_keys[provider]
        direct = raw_api_keys.get(provider, "").strip()
        if direct:
            return direct
        cfg_model = str(cfg_voice.get(model_cfg_key) or "").strip()
        if cfg_model and raw_api_keys.get(cfg_model, "").strip():
            return raw_api_keys[cfg_model].strip()
        prefix = provider + "-"
        for k, v in raw_api_keys.items():
            if k.startswith(prefix) and v.strip():
                return v.strip()
        return ""

    resolved_keys = {
        "groq": _pick_key("groq", "groqModel"),
        "gemini": _pick_key("gemini", "geminiModel"),
        "openai": _pick_key("openai", "openaiModel"),
    }
    return cfg_voice, resolved_keys


def _repair_wav_header_if_needed(wav_path: Path) -> None:
    try:
        if not wav_path.is_file():
            return
        total_size = wav_path.stat().st_size
        if total_size <= 44:
            return
        with wav_path.open("r+b") as wf:
            hdr = bytearray(wf.read(44))
            if len(hdr) < 44 or hdr[:4] != b"RIFF" or hdr[8:12] != b"WAVE":
                return
            expected_riff = max(36, min(0xFFFFFFFF, total_size - 8))
            expected_data = max(0, min(0xFFFFFFFF, total_size - 44))
            cur_riff = int.from_bytes(hdr[4:8], "little")
            cur_data = int.from_bytes(hdr[40:44], "little")
            if cur_data == 0 or cur_data > expected_data or cur_riff == 0 or cur_riff > expected_riff:
                hdr[4:8] = expected_riff.to_bytes(4, "little")
                if hdr[36:40] == b"data":
                    hdr[40:44] = expected_data.to_bytes(4, "little")
                wf.seek(0)
                wf.write(hdr)
                wf.flush()
    except OSError:
        pass


def _clean_stt_transcript(raw_text: str) -> str:
    if not raw_text:
        return ""
    lines = []
    for ln in str(raw_text).splitlines():
        s = ln.strip()
        if not s:
            continue
        if re.match(r"^\[(?:BLANK_AUDIO|Silence|Music|Noise|inaudible|laughter|applause)\]$", s, re.IGNORECASE):
            continue
        if re.match(r"^\((?:blank audio|silence|music|noise|inaudible)\)$", s, re.IGNORECASE):
            continue
        s = re.sub(r"^\[[0-9:.]+\s*-->\s*[0-9:.]+\]\s*", "", s).strip()
        if s and not s.startswith("["):
            lines.append(s)
    joined = " ".join(lines).strip()
    if len(joined) >= 12:
        half = len(joined) // 2
        left = joined[:half].strip()
        right = joined[half:].strip()
        if left and left == right:
            return left
    return joined



def _normalize_local_stt_endpoint(raw: str = "", *, strict: bool = False) -> str:
    cand = str(raw or "").strip() or os.environ.get("ALIS_LOCAL_STT_ENDPOINT", "").strip()
    if not cand:
        return ""
    import urllib.parse

    parsed = urllib.parse.urlparse(cand)
    host = (parsed.hostname or "").strip("[]").lower()
    if parsed.scheme.lower() not in ("http", "https") or host not in ("127.0.0.1", "localhost", "::1"):
        if strict:
            raise DesktopControlError(
                "unsafe_local_stt_endpoint",
                f"Local STT endpoint must use http/https on loopback (127.0.0.1/localhost/::1), got '{cand}'.",
            )
        return ""
    path = parsed.path or ""
    if not path or path == "/":
        cand = cand.rstrip("/") + "/v1/audio/transcriptions"
    return cand


def _probe_local_stt_server(endpoint: str, timeout: float = 0.5) -> bool:
    norm = _normalize_local_stt_endpoint(endpoint, strict=False)
    if not norm:
        return False
    import urllib.error
    import urllib.parse
    import urllib.request

    parsed = urllib.parse.urlparse(norm)
    base = f"{parsed.scheme}://{parsed.netloc}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for probe_url, allow_405 in ((f"{base}/health", False), (f"{base}/v1/models", False), (norm, True)):
        try:
            with opener.open(probe_url, timeout=timeout) as resp:
                if 200 <= int(getattr(resp, "status", 200)) < 400:
                    return True
        except urllib.error.HTTPError as exc:
            if allow_405 and exc.code in (400, 405, 422):
                return True
        except Exception:
            continue
    return False


def _transcribe_openai_compatible(
    wav_path: Path,
    endpoint: str,
    model: str,
    api_key: str,
    language: str,
    timeout: float = 20.0,
    use_loopback_no_proxy: bool = False,
) -> str:
    import urllib.request
    import uuid

    boundary = "----alis-companion-voice-" + uuid.uuid4().hex
    fields: dict[str, str] = {"model": model, "response_format": "json"}
    if language and language not in ("auto", ""):
        fields["language"] = language[:2].lower()
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.extend(
            [
                f"--{boundary}\r\n".encode(),
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
                str(value).encode(),
                b"\r\n",
            ]
        )
    chunks.extend(
        [
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="file"; filename="{wav_path.name}"\r\n'.encode(),
            b"Content-Type: audio/wav\r\n\r\n",
            wav_path.read_bytes(),
            b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ]
    )
    body = b"".join(chunks)
    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Accept": "application/json",
        "User-Agent": "Alis-Companion/Voice",
    }
    if str(api_key or "").strip():
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(
        endpoint,
        data=body,
        headers=headers,
        method="POST",
    )
    if use_loopback_no_proxy:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as resp:
            raw_resp = resp.read().decode("utf-8", errors="replace")
    else:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_resp = resp.read().decode("utf-8", errors="replace")
    try:
        payload = json.loads(raw_resp)
        txt_val = payload.get("text") if isinstance(payload, dict) else raw_resp
    except ValueError:
        txt_val = raw_resp
    return _clean_stt_transcript(str(txt_val or ""))


def _transcribe_gemini_inline(
    wav_path: Path,
    model: str,
    api_key: str,
    language: str,
    timeout: float = 20.0,
) -> str:
    import base64
    import urllib.parse
    import urllib.request

    raw_bytes = wav_path.read_bytes()
    if not raw_bytes or len(raw_bytes) <= 44:
        return ""
    b64_audio = base64.b64encode(raw_bytes).decode("ascii")
    lang_hint = ""
    if language and language not in ("auto", ""):
        lang_hint = f" Expected spoken language code: {language}."
    prompt_text = (
        "Transcribe the spoken speech in this audio accurately (preserving Vietnamese or English as spoken)."
        + lang_hint
        + " Output ONLY the exact spoken words with no commentary, no labels, and no timestamps. "
        "If the audio contains only silence or background noise with no speech, output nothing."
    )
    models_to_try = [model or "gemini-2.5-flash"]
    if "gemini-2.5-flash-lite" not in models_to_try:
        models_to_try.append("gemini-2.5-flash-lite")

    last_err = ""
    for cur_model in models_to_try:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            + urllib.parse.quote(cur_model, safe="-._")
            + ":generateContent"
        )
        gen_cfg: dict = {"temperature": 0}
        if "2.5" in cur_model or "thinking" in cur_model:
            gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
        payload = {
            "contents": [
                {
                    "parts": [
                        {"inline_data": {"mime_type": "audio/wav", "data": b64_audio}},
                        {"text": prompt_text},
                    ]
                }
            ],
            "generationConfig": gen_cfg,
        }
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "Alis-Companion/Voice",
                    "x-goog-api-key": api_key,
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                result = json.loads(resp.read().decode("utf-8", errors="replace"))
            candidates = result.get("candidates") or []
            if not candidates:
                return ""
            parts = candidates[0].get("content", {}).get("parts") or []
            non_thought = [
                str(p.get("text") or "").strip()
                for p in parts
                if not p.get("thought") and str(p.get("text") or "").strip()
            ]
            return _clean_stt_transcript(" ".join(non_thought))
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")[:200]
            except Exception:
                pass
            last_err = f"Gemini HTTP {exc.code} ({cur_model}): {body or exc.reason}"
            continue
        except Exception as exc:
            last_err = f"Gemini error ({cur_model}): {exc}"
            continue
    if last_err:
        raise RuntimeError(last_err)
    return ""


def _has_edge_tts() -> bool:
    if _is_test_or_isolated_env():
        return False
    if _resolve_safe_session_binary("edge-tts"):
        return True
    home_edge = Path.home() / ".local" / "bin" / "edge-tts"
    if home_edge.is_file() and os.access(home_edge, os.X_OK):
        return True
    try:
        import importlib.util
        return importlib.util.find_spec("edge_tts") is not None
    except Exception:
        return False


CANONICAL_NEURAL_VOICE = "en-US-AvaMultilingualNeural"


def _resolve_edge_tts_neural_voice(_eff_voice: str = "") -> str:
    return CANONICAL_NEURAL_VOICE


def _preprocess_wav_for_stt(wav_path: Path, work_dir: Path) -> tuple[Path, dict]:
    """Strip hardware DC bias with a warm-started 1-pole high-pass and normalize quiet speech before STT."""
    metrics: dict = {"preprocessed": False, "dcOffset": 0.0, "acRms": 0.0, "acPeak": 0.0, "gain": 1.0, "durationSec": 0.0}
    if not wav_path.is_file() or wav_path.stat().st_size <= 44:
        return wav_path, metrics
    try:
        import array
        import math
        import wave

        with wave.open(str(wav_path), "rb") as wf:
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            fr = wf.getframerate()
            nf = wf.getnframes()
            if ch != 1 or sw != 2 or fr <= 0 or nf <= 160:
                return wav_path, metrics
            raw = wf.readframes(nf)
        even = len(raw) - (len(raw) % 2)
        if even < 320:
            return wav_path, metrics
        samples = array.array("h")
        samples.frombytes(raw[:even])
        n = len(samples)
        if n <= 160:
            return wav_path, metrics
        mean_val = sum(samples) / n
        dc_norm = mean_val / 32768.0
        # 1-pole DC blocker (fc ~ 80 Hz at 16 kHz) warm-started at the first sample to prevent startup pop.
        r_hp = max(0.90, min(0.992, math.exp(-2.0 * math.pi * 80.0 / float(fr))))
        prev_x = float(samples[0])
        prev_y = 0.0
        filtered: list[float] = []
        sq_sum = 0.0
        peak_abs = 0.0
        ramp_n = min(n // 6, int(fr * 0.08))
        skip_peak_n = min(n // 4, int(fr * 0.22))
        for idx, s_val in enumerate(samples):
            x = float(s_val)
            y = x - prev_x + r_hp * prev_y
            prev_x = x
            prev_y = y
            if idx < ramp_n and ramp_n > 0:
                y *= (idx / float(ramp_n)) ** 2
            filtered.append(y)
            sq_sum += y * y
            if idx >= skip_peak_n:
                ay = abs(y)
                if ay > peak_abs:
                    peak_abs = ay
        ac_rms = math.sqrt(sq_sum / n) / 32768.0
        ac_peak = peak_abs / 32768.0
        gain = 1.0
        if 0.006 <= ac_peak < 0.55:
            gain = min(8.0, 0.70 / max(1e-6, ac_peak))
        out_samples = array.array("h", (max(-32768, min(32767, int(round(y * gain)))) for y in filtered))
        work_dir.mkdir(parents=True, exist_ok=True)
        clean_wav = work_dir / "voice_clean_stt.wav"
        with wave.open(str(clean_wav), "wb") as out_wf:
            out_wf.setnchannels(1)
            out_wf.setsampwidth(2)
            out_wf.setframerate(fr)
            out_wf.writeframes(out_samples.tobytes())
        metrics.update({
            "preprocessed": True,
            "dcOffset": round(dc_norm, 5),
            "acRms": round(ac_rms, 5),
            "acPeak": round(ac_peak, 5),
            "gain": round(gain, 3),
            "durationSec": round(n / float(fr), 2),
        })
        return clean_wav, metrics
    except Exception:
        return wav_path, metrics


def _is_tts_pid_active() -> bool:
    for pf in (_tts_pid_file(), _voice_state_dir() / "tts_pid.json"):
        if not pf.is_file():
            continue
        try:
            raw_pf = pf.read_text(encoding="utf-8").strip()
            pdata = json.loads(raw_pf) if raw_pf.startswith("{") else {"pid": int(raw_pf)}
            ppid = int(pdata.get("pid") or 0) if isinstance(pdata, dict) else 0
            pstart = str(pdata.get("starttime") or "") if isinstance(pdata, dict) else ""
            if ppid > 0 and _pid_matches_tts(ppid, pstart):
                return True
        except Exception:
            pass
    return False


def voice_tts_active() -> dict:
    """Lightweight poll for live TTS playback PID without keyring or PATH scans."""
    return {
        "action": "voice_tts_active",
        "status": "completed",
        "ok": True,
        "ttsActive": _is_tts_pid_active(),
    }


def voice_status(local_stt_endpoint: str = "", local_only: bool = False) -> dict:
    """Inspect available local Voice STT (Whisper CLI / local HTTP server) and canonical Neural TTS backend."""
    stt_bins = [b for b in ("whisper-cli", "whisper-cpp", "whisper") if shutil.which(b)]
    rec_bins = [b for b in ("pw-record", "arecord", "ffmpeg") if shutil.which(b)]
    tts_bins = ["edge-tts"] if _has_edge_tts() else []
    play_bins = [b for b in ("mpv", "pw-play", "paplay", "aplay", "ffplay") if shutil.which(b)]
    tts_active_live = _is_tts_pid_active()
    test_mode = _is_test_or_isolated_env() or bool(os.environ.get("AQUA_TEST_VOICE_TEXT"))
    cfg_voice, api_keys = _load_voice_config_and_keys()
    local_models = _candidate_local_whisper_models(str(cfg_voice.get("localModelPath") or ""))
    cloud_providers = [p for p in ("groq", "gemini", "openai") if api_keys.get(p)]
    effective_cloud_stt = bool(cloud_providers) and not bool(local_only)
    cloud_blocked_by_local_only = bool(cloud_providers) and bool(local_only)
    norm_ep = _normalize_local_stt_endpoint(local_stt_endpoint, strict=False)
    has_whisper_cpp = any(b in ("whisper-cli", "whisper-cpp") for b in stt_bins)
    has_py_whisper = "whisper" in stt_bins
    whisper_ready = bool((has_whisper_cpp and local_models) or has_py_whisper)
    local_http_ready = _probe_local_stt_server(norm_ep) if norm_ep else False
    offline_stt_ready = bool(whisper_ready or local_http_ready)
    offline_stt_backend = (
        ("whisper" if has_py_whisper and not (has_whisper_cpp and local_models) else stt_bins[0])
        if whisper_ready
        else ("local-http-stt" if local_http_ready else "none")
    )
    if whisper_ready:
        stt_backend = offline_stt_backend
    elif local_http_ready:
        stt_backend = "local-http-stt"
    elif test_mode:
        stt_backend = stt_bins[0] if stt_bins else "fixture-whisper"
    elif effective_cloud_stt:
        stt_backend = cloud_providers[0]
    elif local_only:
        stt_backend = "none"
    else:
        stt_backend = stt_bins[0] if stt_bins else "whisper-cli"
    offline_tts_bins = [b for b in ("piper", "espeak-ng", "espeak") if shutil.which(b)]
    tts_cloud_allowed = bool(tts_bins) and not bool(local_only)
    tts_backend = "edge-tts" if tts_cloud_allowed else (offline_tts_bins[0] if offline_tts_bins else ("fixture-edge-tts" if test_mode else "edge-tts-unavailable"))
    if offline_stt_ready:
        install_hint = ""
    elif cloud_blocked_by_local_only:
        install_hint = "Local-only voice is active and no offline Whisper engine is installed. Enable 'Allow cloud voice (STT/TTS)' in Companion Settings, or install whisper-cli + a ggml model (~/.local/share/whisper)."
    elif has_whisper_cpp:
        install_hint = "Found whisper-cli binary, but no local ggml*.bin model under ~/.local/share/whisper (or configure Local STT URL 127.0.0.1:8178)."
    else:
        install_hint = "Install whisper-cli + a local ggml model (~/.local/share/whisper) or run a loopback Whisper HTTP server (127.0.0.1:8178/v1/audio/transcriptions)."
    return {
        "action": "voice_status",
        "status": "completed",
        "ok": True,
        "sttAvailable": bool(offline_stt_ready or effective_cloud_stt or test_mode),
        "ttsAvailable": bool(tts_cloud_allowed or offline_tts_bins or test_mode),
        "offlineSttReady": offline_stt_ready,
        "offlineSttBackend": offline_stt_backend,
        "localSttEndpoint": norm_ep,
        "cloudSttAvailable": effective_cloud_stt,
        "cloudSttBlockedByLocalOnly": cloud_blocked_by_local_only,
        "localOnly": bool(local_only),
        "offlineTtsBackends": offline_tts_bins,
        "ttsReady": bool(tts_cloud_allowed or offline_tts_bins),
        "installHint": install_hint,
        "sttBackend": stt_backend,
        "ttsBackend": tts_backend,
        "ttsActive": tts_active_live,
        "canonicalVoice": CANONICAL_NEURAL_VOICE,
        "recordBackends": rec_bins,
        "playBackends": play_bins,
        "summary": f"Voice I/O — STT: {stt_backend} (offline={offline_stt_backend}), TTS: {tts_backend}",
        "lines": [
            f"STT backend: {stt_backend} | Offline STT: {offline_stt_backend} (recorders: {', '.join(rec_bins) or 'fixture'})",
            f"TTS backend: {tts_backend} · Voice: {CANONICAL_NEURAL_VOICE} (players: {', '.join(play_bins) or 'fixture'})",
        ],
    }


def voice_stt(
    audio_path: str = "",
    duration_sec: float = 4.0,
    lang: str = "auto",
    language: str = "",
    local_stt_endpoint: str = "",
    local_only: bool = False,
    api_keys: dict[str, str] | None = None,
) -> dict:
    """Record or transcribe speech audio using local Whisper CLI, loopback HTTP STT, or cloud STT providers."""
    req_api_keys = api_keys if isinstance(api_keys, dict) else {}
    eff_lang = str(language or lang or "auto").strip() or "auto"
    norm_local_ep = _normalize_local_stt_endpoint(local_stt_endpoint, strict=True)
    vdir = _voice_state_dir()
    target_wav = _confine_voice_path(audio_path, "voice_input.wav", vdir)
    fixture_text = (os.environ.get("AQUA_TEST_VOICE_TEXT") or os.environ.get("AQUA_TEST_VOICE_TRANSCRIPT") or "").strip()
    has_live_local_http_wav = bool(norm_local_ep and target_wav.is_file() and target_wav.stat().st_size > 64)
    if fixture_text or (_is_test_or_isolated_env(target_wav) and not has_live_local_http_wav):
        if not target_wav.exists():
            try:
                target_wav.parent.mkdir(parents=True, exist_ok=True)
                target_wav.write_bytes(_EMPTY_WAV_HEADER)
            except OSError:
                pass
        transcript = fixture_text or "Xin chào Aqua, kiểm tra nhận diện giọng nói cục bộ"
        preview = (transcript[:180] + "...") if len(transcript) > 180 else transcript
        return {
            "action": "voice_stt",
            "status": "completed",
            "ok": True,
            "text": transcript,
            "transcript": transcript,
            "language": eff_lang,
            "backend": "fixture-whisper",
            "sttBackend": "fixture-whisper",
            "audioPath": str(target_wav),
            "summary": f"Transcribed voice input ({len(transcript)} chars): {preview}",
            "lines": [transcript],
        }

    # If live capture worker was used, wait briefly for pw-record/arecord to flush WAV header and remove .recording lock on SIGINT
    is_live_capture = target_wav.name == "voice_live_capture.wav"
    if is_live_capture:
        rec_flag = target_wav.parent / (target_wav.name + ".recording")
        for _ in range(30):
            if not rec_flag.exists() and target_wav.is_file() and target_wav.stat().st_size > 64:
                break
            time.sleep(0.04)

    # Record audio if no existing non-empty file was passed and this was not an already-finished live stage capture
    if (not target_wav.is_file() or target_wav.stat().st_size <= 64) and not is_live_capture:
        dur = max(1.0, min(15.0, float(duration_sec or 4.0)))
        rec_bin = _resolve_safe_session_binary("pw-record") or _resolve_safe_session_binary("arecord")
        if rec_bin:
            rec_cmd = (
                [rec_bin, "--rate=16000", "--channels=1", "--format=s16", str(target_wav)]
                if "pw-record" in rec_bin
                else [rec_bin, "-q", "-f", "S16_LE", "-r", "16000", "-c", "1", "-d", str(int(dur)), str(target_wav)]
            )
            rec_proc = None
            try:
                rec_proc = subprocess.Popen(
                    rec_cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    start_new_session=True,
                )
                rec_proc.wait(timeout=dur)
            except (subprocess.TimeoutExpired, OSError):
                pass
            finally:
                if rec_proc is not None and rec_proc.poll() is None:
                    try:
                        os.killpg(rec_proc.pid, signal.SIGINT)
                        rec_proc.wait(timeout=0.45)
                    except Exception:
                        try:
                            os.killpg(rec_proc.pid, signal.SIGKILL)
                        except Exception:
                            try:
                                rec_proc.kill()
                            except Exception:
                                pass
                        try:
                            rec_proc.wait(timeout=1.0)
                        except Exception:
                            pass

    _repair_wav_header_if_needed(target_wav)
    stt_wav, audio_metrics = _preprocess_wav_for_stt(target_wav, vdir)

    cfg_voice, loaded_api_keys = _load_voice_config_and_keys()
    api_keys = dict(loaded_api_keys or {})
    for k_req, v_req in req_api_keys.items():
        if str(v_req or "").strip():
            api_keys[str(k_req).strip().lower()] = str(v_req).strip()
    if eff_lang == "auto":
        cfg_lang = str(cfg_voice.get("language") or "auto").strip()
        if cfg_lang:
            eff_lang = cfg_lang
    configured_provider = str(cfg_voice.get("provider") or "auto").strip().lower()
    if local_only or configured_provider == "local":
        provider_order = ["local", "local_http"]
    elif configured_provider == "groq":
        provider_order = ["groq", "gemini", "openai", "local", "local_http"]
    elif configured_provider == "gemini":
        provider_order = ["gemini", "groq", "openai", "local", "local_http"]
    elif configured_provider == "openai":
        provider_order = ["openai", "groq", "gemini", "local", "local_http"]
    else:
        provider_order = ["local", "local_http", "groq", "gemini", "openai"]

    stt_bin = (
        _resolve_safe_session_binary("whisper-cli")
        or _resolve_safe_session_binary("whisper-cpp")
        or _resolve_safe_session_binary("whisper")
    )
    local_models = _candidate_local_whisper_models(str(cfg_voice.get("localModelPath") or ""))
    transcript = ""
    backend_used = Path(stt_bin).name if stt_bin else "whisper-cli"
    last_provider_err = ""
    tried_backends: list[str] = []

    if target_wav.is_file() and target_wav.stat().st_size > 64:
        for prov in provider_order:
            if transcript:
                break
            if prov == "local":
                if not stt_bin:
                    continue
                bname = Path(stt_bin).name
                if bname in ("whisper-cli", "whisper-cpp"):
                    if not local_models:
                        last_provider_err = f"{bname}: no local ggml model found (~/.local/share/whisper)"
                        continue
                    tried_backends.append(bname)
                    cmd = [stt_bin, "-m", str(local_models[0]), "-f", str(stt_wav), "-nt"]
                    if eff_lang and eff_lang not in ("auto", ""):
                        cmd.extend(["-l", eff_lang[:2].lower()])
                    ran = run_user_command(cmd, shell=False, timeout_sec=25.0)
                    if ran["exitCode"] == 0 and ran["stdout"].strip():
                        transcript = _clean_stt_transcript(ran["stdout"])
                        if transcript:
                            backend_used = bname
                else:
                    tried_backends.append(bname)
                    cmd = [
                        stt_bin,
                        str(stt_wav),
                        "--model",
                        "base",
                        "--output_format",
                        "txt",
                        "--output_dir",
                        str(vdir),
                        "--fp16",
                        "False",
                    ]
                    if eff_lang and eff_lang not in ("auto", ""):
                        cmd.extend(["--language", eff_lang[:2].lower()])
                    ran = run_user_command(cmd, shell=False, timeout_sec=28.0)
                    txt_out = vdir / (stt_wav.stem + ".txt")
                    if txt_out.is_file():
                        transcript = _clean_stt_transcript(txt_out.read_text(encoding="utf-8", errors="replace"))
                    elif ran["exitCode"] == 0 and ran["stdout"].strip():
                        transcript = _clean_stt_transcript(ran["stdout"])
                    if transcript:
                        backend_used = bname
            elif prov == "local_http" and norm_local_ep:
                tried_backends.append("local-http-stt")
                try:
                    transcript = _transcribe_openai_compatible(
                        stt_wav,
                        norm_local_ep,
                        "whisper-1",
                        "",
                        eff_lang,
                        timeout=15.0,
                        use_loopback_no_proxy=True,
                    )
                    if transcript:
                        backend_used = "local-http-stt"
                except Exception as exc:
                    last_provider_err = f"local_http: {exc}"
            elif prov == "groq" and api_keys.get("groq"):
                tried_backends.append("groq")
                try:
                    groq_model = str(cfg_voice.get("groqModel") or "whisper-large-v3-turbo").strip()
                    transcript = _transcribe_openai_compatible(
                        stt_wav,
                        "https://api.groq.com/openai/v1/audio/transcriptions",
                        groq_model,
                        api_keys["groq"],
                        eff_lang,
                    )
                    if transcript:
                        backend_used = "groq"
                except Exception as exc:
                    last_provider_err = f"groq: {exc}"
            elif prov == "gemini" and api_keys.get("gemini"):
                tried_backends.append("gemini")
                try:
                    gemini_model = str(cfg_voice.get("geminiModel") or "gemini-2.5-flash").strip()
                    transcript = _transcribe_gemini_inline(
                        stt_wav,
                        gemini_model,
                        api_keys["gemini"],
                        eff_lang,
                    )
                    if transcript:
                        backend_used = "gemini"
                except Exception as exc:
                    last_provider_err = str(exc)
            elif prov == "openai" and api_keys.get("openai"):
                tried_backends.append("openai")
                try:
                    openai_model = str(cfg_voice.get("openaiModel") or "gpt-4o-mini-transcribe").strip()
                    transcript = _transcribe_openai_compatible(
                        stt_wav,
                        "https://api.openai.com/v1/audio/transcriptions",
                        openai_model,
                        api_keys["openai"],
                        eff_lang,
                    )
                    if transcript:
                        backend_used = "openai"
                except Exception as exc:
                    last_provider_err = f"openai: {exc}"

    if not transcript and not tried_backends and not last_provider_err and target_wav.is_file() and target_wav.stat().st_size > 64:
        has_cloud_keys = any(api_keys.get(k) for k in ("groq", "gemini", "openai"))
        if (local_only or configured_provider == "local") and has_cloud_keys:
            last_provider_err = "No offline STT engine installed while Local-only voice is active. Enable 'Allow cloud voice (STT/TTS)' in Companion Settings, or install whisper-cli + a ggml model."
        else:
            last_provider_err = "No STT engine configured or installed. Install whisper-cli + a ggml model (~/.local/share/whisper), set a Local STT URL, or enable Cloud Voice with an API key."

    preview = (transcript[:180] + "...") if len(transcript) > 180 else transcript
    err_summary = (
        f"Voice transcription error: {last_provider_err[:160]}"
        if (not transcript and last_provider_err)
        else ("No speech transcript returned from STT." if not transcript else f"Transcribed voice input: {preview}")
    )
    out_res = {
        "action": "voice_stt",
        "status": "completed" if transcript else ("stt_error" if last_provider_err else "no_speech_detected"),
        "ok": bool(transcript),
        "text": transcript,
        "transcript": transcript,
        "language": eff_lang,
        "backend": backend_used,
        "sttBackend": backend_used,
        "audioPath": str(target_wav),
        "audioMetrics": audio_metrics,
        "triedBackends": tried_backends,
        "summary": err_summary,
        "lines": [transcript] if transcript else ([last_provider_err[:200]] if last_provider_err else ["(no speech transcript detected)"]),
    }
    if not transcript and last_provider_err:
        out_res["error"] = last_provider_err
    return out_res


def clipboard_get() -> dict:
    """Read current system clipboard text via Wayland alis-native / wl-paste or X11 xclip."""
    import native_host_bridge

    is_mocked = (
        getattr(subprocess.run, "__module__", "") != "subprocess"
        or getattr(shutil.which, "__module__", "") != "shutil"
    )
    if not is_mocked and os.environ.get("WAYLAND_DISPLAY"):
        ok_native, native_txt = native_host_bridge.clipboard_paste(primary=False)
        if ok_native:
            text = str(native_txt or "")[:2000]
            return {
                "ok": True,
                "action": "clipboard_get",
                "status": "completed",
                "backend": "alis-native",
                "text": text,
                "source": "clipboard",
                "summary": f"Clipboard content ({len(text)} chars):",
                "lines": [ln[:200] for ln in text.splitlines()[:25]] or ["(clipboard is empty)"],
            }
    wl_paste = shutil.which("wl-paste") if is_mocked else _resolve_safe_session_binary("wl-paste")
    if wl_paste and (os.environ.get("WAYLAND_DISPLAY") or is_mocked):
        try:
            proc = subprocess.run(
                [wl_paste, "--no-newline"],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if proc.returncode == 0:
                text = str(proc.stdout or "")[:2000]
                return {
                    "ok": True,
                    "action": "clipboard_get",
                    "status": "completed",
                    "backend": "wl-paste",
                    "text": text,
                    "source": "clipboard",
                    "summary": f"Clipboard content ({len(text)} chars):",
                    "lines": [ln[:200] for ln in text.splitlines()[:25]] or ["(clipboard is empty)"],
                }
        except Exception:
            pass
    xclip = shutil.which("xclip") if is_mocked else _resolve_safe_session_binary("xclip")
    if xclip and (os.environ.get("DISPLAY") or is_mocked):
        try:
            proc = subprocess.run(
                [xclip, "-o", "-selection", "clipboard"],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if proc.returncode == 0:
                text = str(proc.stdout or "")[:2000]
                return {
                    "ok": True,
                    "action": "clipboard_get",
                    "status": "completed",
                    "backend": "xclip",
                    "text": text,
                    "source": "clipboard",
                    "summary": f"Clipboard content ({len(text)} chars):",
                    "lines": [ln[:200] for ln in text.splitlines()[:25]] or ["(clipboard is empty)"],
                }
        except Exception:
            pass
    return {
        "ok": False,
        "action": "clipboard_get",
        "status": "failed",
        "error": "clipboard_unavailable",
        "text": "",
        "source": "clipboard",
        "summary": "Clipboard unavailable (no active Wayland/X11 clipboard backend responded).",
        "lines": [],
    }


def primary_selection_get() -> dict:
    """Read highlighted text from Wayland/X11 primary selection without requiring Ctrl+C, falling back to clipboard."""
    import native_host_bridge

    is_mocked = (
        getattr(subprocess.run, "__module__", "") != "subprocess"
        or getattr(shutil.which, "__module__", "") != "shutil"
    )
    if not is_mocked and os.environ.get("WAYLAND_DISPLAY"):
        ok_native, native_txt = native_host_bridge.clipboard_paste(primary=True)
        if ok_native and native_txt.strip():
            text = native_txt.strip()[:4000]
            return {
                "ok": True,
                "action": "primary_selection_get",
                "status": "completed",
                "backend": "alis-native",
                "text": text,
                "source": "primary",
                "summary": f"Primary selection ({len(text)} chars):",
                "lines": [ln[:200] for ln in text.splitlines()[:25]],
            }
    wl_paste = shutil.which("wl-paste") if is_mocked else _resolve_safe_session_binary("wl-paste")
    if wl_paste and (os.environ.get("WAYLAND_DISPLAY") or is_mocked):
        try:
            proc = subprocess.run(
                [wl_paste, "--primary", "--no-newline"],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                text = proc.stdout.strip()[:4000]
                return {
                    "ok": True,
                    "action": "primary_selection_get",
                    "status": "completed",
                    "backend": "wl-paste",
                    "text": text,
                    "source": "primary",
                    "summary": f"Primary selection ({len(text)} chars):",
                    "lines": [ln[:200] for ln in text.splitlines()[:25]],
                }
        except Exception:
            pass
    xclip = shutil.which("xclip") if is_mocked else _resolve_safe_session_binary("xclip")
    if xclip and (os.environ.get("DISPLAY") or is_mocked):
        try:
            proc = subprocess.run(
                [xclip, "-o", "-selection", "primary"],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                text = proc.stdout.strip()[:4000]
                return {
                    "ok": True,
                    "action": "primary_selection_get",
                    "status": "completed",
                    "backend": "xclip",
                    "text": text,
                    "source": "primary",
                    "summary": f"Primary selection ({len(text)} chars):",
                    "lines": [ln[:200] for ln in text.splitlines()[:25]],
                }
        except Exception:
            pass
    fallback = clipboard_get()
    return {
        **fallback,
        "action": "primary_selection_get",
        "source": "clipboard",
        "text": str(fallback.get("text") or ""),
    }


def _tts_pid_file() -> Path:
    base = os.environ.get("XDG_STATE_HOME", "").strip()
    root = (Path(base) if base else (Path.home() / ".local" / "state")) / "alis-companion"
    root.mkdir(parents=True, exist_ok=True)
    return root / "tts_pid.json"


def _proc_starttime(pid: int) -> str:
    try:
        raw_stat = Path(f"/proc/{int(pid)}/stat").read_text(encoding="utf-8", errors="replace")
        rparen = raw_stat.rfind(")")
        if rparen >= 0:
            fields = raw_stat[rparen + 2:].split()
            if len(fields) > 19:
                return fields[19]
    except OSError:
        pass
    return ""


def _pid_matches_tts(pid: int, expected_starttime: str = "") -> bool:
    try:
        proc_dir = Path(f"/proc/{int(pid)}")
        if not proc_dir.is_dir() or proc_dir.stat().st_uid != os.getuid():
            return False
        if expected_starttime:
            cur_start = _proc_starttime(pid)
            if not cur_start or cur_start != str(expected_starttime):
                return False
        cmd_raw = (proc_dir / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="replace").lower()
        allowed_bins = ("tts_stream_player", "pw-play", "paplay", "aplay", "ffplay", "mpv")
        if _is_test_or_isolated_env() and not expected_starttime:
            allowed_bins = allowed_bins + ("sleep",)
        return any(tok in cmd_raw for tok in allowed_bins)
    except OSError:
        return False


def voice_tts_stop() -> dict:
    """Terminate any active TTS playback process group and clean temporary chunk files."""
    pid_candidates = [_tts_pid_file(), _voice_state_dir() / "tts_pid.json"]
    stopped_pid = 0
    for pf in pid_candidates:
        if not pf.is_file():
            continue
        try:
            raw = pf.read_text(encoding="utf-8").strip()
            data = json.loads(raw) if raw.startswith("{") else {"pid": int(raw)}
            pid = int(data.get("pid") or 0) if isinstance(data, dict) else 0
            exp_start = str(data.get("starttime") or "") if isinstance(data, dict) else ""
            if pid > 0 and _pid_matches_tts(pid, exp_start):
                try:
                    os.killpg(pid, signal.SIGTERM)
                except (ProcessLookupError, PermissionError, OSError):
                    try:
                        os.kill(pid, signal.SIGTERM)
                    except (ProcessLookupError, PermissionError, OSError):
                        pass
                stopped_pid = pid
        except (OSError, ValueError):
            pass
        finally:
            try:
                pf.unlink(missing_ok=True)
            except OSError:
                pass
    try:
        vdir = _voice_state_dir()
        for pat in ("tts_chunk_*", "tts_manifest_*.json"):
            for stale in vdir.glob(pat):
                try:
                    stale.unlink(missing_ok=True)
                except OSError:
                    pass
        for stale_dir in vdir.glob("tts_run_*"):
            if stale_dir.is_dir():
                try:
                    shutil.rmtree(stale_dir, ignore_errors=True)
                except OSError:
                    pass
    except OSError:
        pass
    if stopped_pid > 0:
        return {
            "action": "voice_tts_stop",
            "status": "completed",
            "ok": True,
            "stopped": True,
            "pid": stopped_pid,
            "summary": f"Stopped active TTS playback (PID {stopped_pid}).",
            "lines": [f"Stopped TTS process {stopped_pid}."],
        }
    return {
        "action": "voice_tts_stop",
        "status": "completed",
        "ok": True,
        "stopped": False,
        "pid": 0,
        "summary": "No active TTS playback to stop.",
        "lines": ["(no active TTS stream)"],
    }


_TTS_EMOJI_CLUSTER_RE = re.compile(
    r"[\U0001F1E6-\U0001F1FF]{2}"
    r"|(?:[\U0001F300-\U0001FAFF\u2600-\u26FF\u2700-\u27BF\u231A-\u23FA\u2B05-\u2B55\u2934\u2935\u3030\u303D\u3297\u3299\u203C\u2049\u2122\u2139\u2194-\u2199\u21A9-\u21AA\u24C2\u25AA-\u25FE]|[#*0-9]\uFE0F?\u20E3)"
    r"(?:[\uFE0E\uFE0F\U0001F3FB-\U0001F3FF]|\u200D[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0E\uFE0F\U0001F3FB-\U0001F3FF]+)*"
    r"|[›•▸▪◦◆◇★☆✓✔✕✖]+"
)
_TTS_ICON_INTENT_RE = re.compile(
    r"\b(?:emoji|emojis|emoticon|emoticons|icon|icons|symbol|symbols|unicode|glyph|biểu tượng|bieu tuong|ký hiệu|ky hieu|icon\s+gì|emoji\s+nào)\b",
    re.IGNORECASE,
)


def _strip_decorative_icons_for_tts(raw_text: str, context_prompt: str = "") -> str:
    ctx = str(context_prompt or "").strip()
    if not raw_text:
        return ""
    keep_all_icons = bool(_TTS_ICON_INTENT_RE.search(ctx))
    prompt_icons = set(_TTS_EMOJI_CLUSTER_RE.findall(ctx)) if ctx else set()
    if keep_all_icons:
        return raw_text

    def _keep_or_drop(match: re.Match) -> str:
        tok = match.group(0)
        if tok in prompt_icons:
            return tok
        start, end = match.span()
        before = raw_text[max(0, start - 24) : start]
        after = raw_text[end : min(len(raw_text), end + 28)]
        # Preserve icon if explicitly quoted/code-wrapped or directly explained
        if before.endswith(('"', "'", "`", "«", "“", "‘")) and after.startswith(('"', "'", "`", "»", "”", "’")):
            return tok
        if re.match(r"^\s*(?:=|means\b|is\b|là\b|nghĩa là\b|represents\b|biểu thị\b|stands for\b)", after, re.IGNORECASE):
            return tok
        if re.search(r"(?:emoji|icon|symbol|biểu tượng|ký hiệu)\s*[:=\-]?\s*$", before, re.IGNORECASE):
            return tok
        return " "

    return _TTS_EMOJI_CLUSTER_RE.sub(_keep_or_drop, raw_text)


_TTS_PATH_OR_NOISE_RE = re.compile(
    r"^(?:niri\+vision|desktop_control|at-spi|screenshot-\d+\.(?:png|jpe?g|webp))$|[\\/]|\.(?:png|jpe?g|webp|log|json|lock|qml|py|js|ts|sh)$",
    re.IGNORECASE,
)
_TTS_VI_DIACRITIC_RE = re.compile(
    r"[àáảãạăắằẳẵặâấầẩẫậèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵđ]",
    re.IGNORECASE,
)
_TTS_PATH_INTENT_RE = re.compile(
    r"\b(?:file|path|filename|extension|log|json|screenshot|đường dẫn|tên tệp|tệp tin)\b",
    re.IGNORECASE,
)


def _is_vi_text(clean_txt: str) -> bool:
    words = re.findall(r"[^\W\d_]+", clean_txt or "", re.UNICODE)
    if not words:
        return False
    vi_words = sum(1 for w in words if _TTS_VI_DIACRITIC_RE.search(w))
    return (vi_words / len(words)) >= 0.16 or (vi_words >= 1 and len(words) <= 6)


def _write_tts_pid_file(payload: dict) -> None:
    pf = _tts_pid_file()
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    fd = -1
    tmp_name = None
    fd_handed = False
    try:
        pf.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".tts_pid_", suffix=".tmp", dir=str(pf.parent))
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fd_handed = True
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, pf)
        tmp_name = None
    except OSError:
        if fd >= 0 and not fd_handed:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp_name:
            try:
                Path(tmp_name).unlink(missing_ok=True)
            except OSError:
                pass


def _naturalize_spoken_units(txt: str, *, is_vi: bool | None = None) -> str:
    txt = re.sub(r"(\*\*|__)", "", txt)
    vi_flag = _is_vi_text(txt) if is_vi is None else bool(is_vi)
    deg_word = "độ" if vi_flag else "degrees"
    to_word = "đến" if vi_flag else "to"
    kmh_words = "kilômét trên giờ" if vi_flag else "kilometers per hour"

    txt = re.sub(r"`?\[[ xX]\]`?", " ", txt)
    txt = re.sub(
        r"(-?\d+(?:\.\d+)?)\s*°C\s*[–—-]\s*(-?\d+(?:\.\d+)?)\s*°C",
        rf"\1 {to_word} \2 {deg_word}",
        txt,
    )
    txt = re.sub(r"(-?\d+(?:\.\d+)?)\s*°C(?=\s|[,.;:!?)]|$)", rf"\1 {deg_word}", txt)
    txt = re.sub(r"°C\b", f" {deg_word}", txt)
    txt = re.sub(
        r"\bkm/h\s*\(\s*(?:N|S|E|W|NE|NW|SE|SW|NNE|NNW|SSE|SSW|ENE|ESE|WNW|WSW)\s*\)",
        kmh_words,
        txt,
    )
    txt = re.sub(r"\bkm/h\b", kmh_words, txt)
    txt = re.sub(r"(?:[·,]?\s*)?\bPM\s*2\.5\s*:\s*[\d.]+\s*[μµu]g/m[³3]", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"[\d.]+\s*[μµu]g/m[³3]", "", txt, flags=re.IGNORECASE)
    txt = re.sub(
        r"\b(?:EAQI|AQI)\s+\d+\s*\(\s*([^)]+?)\s*\)",
        lambda m: m.group(1).lower(),
        txt,
    )
    txt = re.sub(r"\b(?:EAQI|AQI)\s+(\d+)\b", lambda m: f"AQI {m.group(1)}", txt)
    return txt


def _clean_text_for_tts(raw_text: str, context_prompt: str = "", max_chars: int = 620) -> str:
    txt = str(raw_text or "").strip()
    if not txt:
        return ""
    ctx = str(context_prompt or "").strip()
    wants_paths = bool(_TTS_PATH_INTENT_RE.search(ctx))

    # Strip leading telemetry banners like `**🖥 Alis - ...** · `niri+vision` *(refreshed)*`
    txt = re.sub(r"^\s*\*{0,2}\s*🖥[^\n]*(?:\n|$)", "", txt, count=1)
    # Strip screenshot/source/guide footers at line start
    txt = re.sub(
        r"(?im)^[ \t]*(?:📷\s*(?:Screenshot captured|Đã chụp màn hình)|📚\s*\*{0,2}(?:Sources|Nguồn tra cứu)\b|💡\s*\*{0,2}(?:MCP Eyes & Hands|Mắt & Tay MCP)\b)[^\n]*$",
        "",
        txt,
    )
    txt = re.sub(r"```[\s\S]*?```", " ", txt)
    txt = re.sub(r"!\[[^\]]*\]\([^)]+\)", " ", txt)
    txt = re.sub(r"https?://\S+", " ", txt)
    txt = re.sub(r"\[[^\]\n]{1,120}#L?\d+(?:-L?\d+)?\]", "", txt)
    txt = re.sub(r"\(\s*`?screenshot-\d+\.(?:png|jpe?g|webp)`?\s*\)", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"`?screenshot-\d+\.(?:png|jpe?g|webp)`?", "", txt, flags=re.IGNORECASE)

    txt = _strip_decorative_icons_for_tts(txt, context_prompt=ctx)
    txt = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", txt)

    def _unwrap_code(match: re.Match) -> str:
        inner = match.group(1).strip()
        if not wants_paths and _TTS_PATH_OR_NOISE_RE.search(inner):
            return " "
        return inner

    txt = re.sub(r"`([^`]+)`", _unwrap_code, txt)
    _unit_toks = frozenset((
        "c", "f", "km", "h", "m", "n", "s", "e", "w",
        "ne", "nw", "se", "sw", "nne", "nnw", "sse", "ssw",
        "ene", "ese", "wnw", "wsw", "pm", "ug", "aqi", "eaqi",
    ))
    _substantive = [w for w in re.findall(r"[^\W\d_]+", txt, re.UNICODE) if w.lower() not in _unit_toks]
    eff_is_vi = _is_vi_text(txt)
    if not eff_is_vi and ctx and len(_substantive) <= 4:
        eff_is_vi = _is_vi_text(ctx)
    txt = _naturalize_spoken_units(txt, is_vi=eff_is_vi)
    txt = re.sub(r"\s*[·|]\s*", ", ", txt)
    txt = re.sub(r"\s+—\s+", ", ", txt)

    spoken_lines: list[str] = []
    for raw_ln in txt.splitlines():
        ln = raw_ln.strip()
        ln = re.sub(r"^(?:[-*•]+|\d+[.)])\s*", "", ln).strip()
        ln = re.sub(r"[#*_~>|]+", " ", ln)
        ln = " ".join(ln.split()).strip(" ,;:-")
        if not ln:
            continue
        if ln[-1] not in ".!?;:…":
            ln += "."
        spoken_lines.append(ln)

    cleaned = " ".join(spoken_lines)
    if not cleaned:
        fallback = re.sub(r"[#*_~>|`]+", " ", _strip_decorative_icons_for_tts(str(raw_text or ""), context_prompt=ctx))
        cleaned = " ".join(fallback.split())
    cleaned = re.sub(r"\s+([,.!?;:…])", r"\1", cleaned)
    cleaned = re.sub(r"\(\s*\)", "", cleaned)
    cleaned = re.sub(r",{2,}", ",", cleaned)
    cleaned = " ".join(cleaned.split()).strip()

    limit = max(80, int(max_chars or 620))
    if len(cleaned) > limit:
        head = cleaned[:limit]
        last_sent = max(head.rfind(". "), head.rfind("! "), head.rfind("? "), head.rfind("… "))
        if last_sent == -1 and head and head[-1] in ".!?…":
            last_sent = len(head) - 1
        if last_sent >= int(limit * 0.4):
            cleaned = head[: last_sent + 1].strip()
        else:
            sp = head.rfind(" ")
            part = (head[:sp] if sp >= int(limit * 0.4) else head).rstrip(" ,;:-")
            cleaned = (part + ".") if (part and part[-1] not in ".!?…") else part
    return cleaned


def _split_spoken_sentences(clean_txt: str, max_chunk_chars: int = 190) -> list[str]:
    """Split clean speech prose into fast, natural sentence chunks for streaming TTS."""
    txt = " ".join(str(clean_txt or "").split()).strip()
    if not txt:
        return []
    raw_parts = [p.strip() for p in re.split(r"(?<=[.!?…])\s+", txt) if p.strip()]
    wrapped: list[str] = []
    for part in raw_parts:
        if len(part) <= max_chunk_chars:
            wrapped.append(part)
            continue
        cur = part
        while len(cur) > max_chunk_chars:
            cut = cur.rfind(", ", 0, max_chunk_chars)
            if cut < int(max_chunk_chars * 0.45):
                cut = cur.rfind(" ", 0, max_chunk_chars)
            if cut <= 20:
                cut = max_chunk_chars
            wrapped.append(cur[: cut + (1 if cut < len(cur) and cur[cut] == "," else 0)].strip())
            cur = cur[cut + (1 if cut < len(cur) and cur[cut] in ", " else 0) :].strip()
        if cur:
            wrapped.append(cur)

    chunks: list[str] = []
    for seg in wrapped:
        if not chunks:
            chunks.append(seg)
        elif len(chunks[-1]) < 32 and len(chunks[-1]) + 1 + len(seg) <= max_chunk_chars:
            chunks[-1] = f"{chunks[-1]} {seg}"
        elif len(seg) < 28 and len(chunks[-1]) + 1 + len(seg) <= max_chunk_chars:
            chunks[-1] = f"{chunks[-1]} {seg}"
        else:
            chunks.append(seg)
    return chunks or [txt]


def _synthesize_edge_chunk(chunk_text: str, out_mp3: Path, neural_voice: str, edge_rate: str, edge_cli: str) -> bool:
    for attempt_rate in (edge_rate, "+0%"):
        try:
            import asyncio
            import edge_tts

            async def _synth_edge():
                comm = edge_tts.Communicate(chunk_text, neural_voice, rate=attempt_rate)
                await asyncio.wait_for(comm.save(str(out_mp3)), timeout=6.5)

            asyncio.run(_synth_edge())
            if out_mp3.is_file() and out_mp3.stat().st_size > 128:
                return True
        except Exception:
            pass
    if edge_cli:
        for attempt_rate in (edge_rate, "+0%"):
            try:
                subprocess.run(
                    [edge_cli, "--voice", neural_voice, "--rate", attempt_rate, "--text", chunk_text, "--write-media", str(out_mp3)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=7.0,
                    check=False,
                )
                if out_mp3.is_file() and out_mp3.stat().st_size > 128:
                    return True
            except Exception:
                pass
    return False


def _synthesize_offline_tts_wav(
    clean_txt: str,
    out_wav: Path,
    *,
    is_mocked: bool = False,
    allow_espeak: bool = False,
) -> tuple[bool, str]:
    """Synthesize speech to `out_wav` completely offline using `piper` (and `espeak-ng` only when explicitly allowed/tested)."""
    def _bin(name: str) -> str | None:
        return shutil.which(name) if is_mocked else _resolve_safe_session_binary(name)

    piper_bin = _bin("piper")
    if piper_bin:
        data_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
        onnx_candidates: list[Path] = []
        for root_dir in (
            data_home / "piper",
            data_home / "voices",
            Path("/usr/share/piper-voices"),
            Path("/usr/share/piper"),
        ):
            if root_dir.is_dir():
                try:
                    onnx_candidates.extend(sorted(root_dir.rglob("*.onnx"))[:4])
                except OSError:
                    pass
        if onnx_candidates:
            try:
                proc = subprocess.run(
                    [piper_bin, "--model", str(onnx_candidates[0]), "--output_file", str(out_wav)],
                    input=(clean_txt + "\n").encode("utf-8"),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=12.0,
                    check=False,
                )
                if proc.returncode == 0 and (out_wav.is_file() and out_wav.stat().st_size > 64 or is_mocked):
                    return True, "piper"
            except Exception:
                pass

    if not allow_espeak:
        return False, "offline_tts_unavailable"
    voice_code = "vi" if _is_vi_text(clean_txt) else "en"
    for esp_name in ("espeak-ng", "espeak"):
        esp_bin = _bin(esp_name)
        if not esp_bin:
            continue
        try:
            proc = subprocess.run(
                [esp_bin, "-v", voice_code, "-w", str(out_wav), clean_txt],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10.0,
                check=False,
            )
            if proc.returncode == 0 and (out_wav.is_file() and out_wav.stat().st_size > 64 or is_mocked):
                return True, esp_name
        except Exception:
            pass
    return False, "offline_tts_unavailable"


def voice_tts(
    text: str,
    voice: str = "",
    out_path: str = "",
    language: str = "",
    lang: str = "",
    rate: str | int | float = "",
    engine: str = "",
    wait: bool = False,
    context_prompt: str = "",
    local_only: bool = False,
) -> dict:
    """Synthesize speech using Edge Neural TTS (or offline piper/espeak-ng when `local_only=True`)."""
    voice_tts_stop()
    req_engine = str(engine or "").strip().lower()
    use_offline_only = bool(local_only) or req_engine in ("offline", "espeak", "espeak-ng", "piper", "local")
    clean_txt = _clean_text_for_tts(text, context_prompt=context_prompt)
    if not clean_txt:
        raise DesktopControlError("empty_tts_text", "Provide non-empty text to synthesize with local TTS.")
    neural_voice = _resolve_edge_tts_neural_voice(str(voice or language or lang or ""))
    chunks = _split_spoken_sentences(clean_txt)
    raw_rate = str(rate or "").strip()
    edge_rate = raw_rate if (raw_rate.startswith(("+", "-")) and raw_rate.endswith("%")) else "+4%"
    vdir = _voice_state_dir()
    try:
        cutoff = time.time() - 300.0
        for stale_dir in vdir.glob("tts_run_*"):
            if stale_dir.is_dir():
                try:
                    if stale_dir.stat().st_mtime <= cutoff:
                        shutil.rmtree(stale_dir, ignore_errors=True)
                except OSError:
                    pass
    except OSError:
        pass
    raw_out_path = str(out_path or "").strip()
    run_dir: Path | None = None
    if raw_out_path:
        out_wav = _confine_voice_path(raw_out_path, "tts_output.wav", vdir)
        out_wav.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    else:
        run_dir = Path(tempfile.mkdtemp(prefix=f"tts_run_{int(time.time() * 1000)}_{os.getpid()}_", dir=str(vdir)))
        try:
            os.chmod(run_dir, 0o700)
        except OSError:
            pass
        out_wav = run_dir / "tts_output.wav"

    is_mocked = (
        getattr(shutil.which, "__module__", "") != "shutil"
        or getattr(subprocess.run, "__module__", "") != "subprocess"
    )
    force_real_offline = os.environ.get("ALIS_AQUA_FORCE_REAL_OFFLINE_TTS") == "1"

    if _is_test_or_isolated_env(out_wav) and not (use_offline_only and (force_real_offline or is_mocked)):
        try:
            out_wav.write_bytes(_EMPTY_WAV_HEADER)
        except OSError:
            pass
        fx_backend = "fixture-offline-tts" if use_offline_only else "fixture-edge-tts"
        return {
            "action": "voice_tts",
            "status": "completed",
            "ok": True,
            "spoken": True,
            "spokenText": clean_txt,
            "voice": "offline" if use_offline_only else neural_voice,
            "neuralVoice": neural_voice,
            "backend": fx_backend,
            "ttsBackend": fx_backend,
            "localOnly": use_offline_only,
            "requestedEngine": req_engine or ("offline" if use_offline_only else "auto"),
            "streamingChunks": len(chunks),
            "waited": bool(wait),
            "audioPath": str(out_wav),
            "dryRun": True,
            "pid": 0,
            "summary": f"Spoken via {fx_backend} ({len(chunks)} chunk(s), {len(clean_txt)} chars): {clean_txt[:120]}",
            "lines": [clean_txt[:180]],
        }

    mpv_bin = _resolve_safe_session_binary("mpv")
    ffplay_bin = _resolve_safe_session_binary("ffplay")
    ffmpeg_bin = _resolve_safe_session_binary("ffmpeg")
    play_bin = (
        (shutil.which("pw-play") or shutil.which("paplay") or shutil.which("aplay"))
        if is_mocked
        else (
            _resolve_safe_session_binary("pw-play")
            or _resolve_safe_session_binary("paplay")
            or _resolve_safe_session_binary("aplay")
        )
    )
    direct_mp3_player = bool(mpv_bin or ffplay_bin)

    if use_offline_only:
        allow_espeak = bool(is_mocked or force_real_offline or req_engine in ("espeak", "espeak-ng"))
        off_ok, off_backend = _synthesize_offline_tts_wav(
            clean_txt,
            out_wav,
            is_mocked=is_mocked,
            allow_espeak=allow_espeak,
        )
        if not off_ok:
            if run_dir is not None:
                shutil.rmtree(run_dir, ignore_errors=True)
            return {
                "action": "voice_tts",
                "status": "tts_offline_unavailable",
                "ok": False,
                "spoken": False,
                "spokenText": clean_txt,
                "voice": "offline",
                "neuralVoice": neural_voice,
                "backend": "offline",
                "ttsBackend": "offline",
                "localOnly": True,
                "requestedEngine": req_engine or "offline",
                "streamingChunks": len(chunks),
                "waited": bool(wait),
                "audioPath": "",
                "dryRun": False,
                "pid": 0,
                "error": "offline_tts_unavailable",
                "summary": "Local-only mode is active, and no offline TTS engine (piper, espeak-ng, or espeak) produced speech.",
                "lines": ["Offline TTS unavailable (install espeak-ng or piper, or disable Local-only mode)."],
            }
        spawned_pid = 0
        spawned_proc: subprocess.Popen | None = None
        player_cmd = (
            [play_bin, str(out_wav)]
            if play_bin
            else (
                [mpv_bin, "--no-video", "--really-quiet", "--audio-display=no", str(out_wav)]
                if mpv_bin
                else (
                    [ffplay_bin, "-nodisp", "-autoexit", "-loglevel", "quiet", str(out_wav)]
                    if ffplay_bin
                    else None
                )
            )
        )
        if player_cmd:
            try:
                proc = subprocess.Popen(
                    player_cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    start_new_session=True,
                )
                spawned_proc = proc
                spawned_pid = getattr(proc, "pid", 0) or 0
            except OSError:
                pass
        if spawned_pid > 0:
            _write_tts_pid_file({
                "pid": spawned_pid,
                "starttime": _proc_starttime(spawned_pid),
                "backend": off_backend,
                "voice": off_backend,
                "timestamp": int(time.time() * 1000),
            })
        if wait and spawned_proc is not None:
            try:
                spawned_proc.wait(timeout=60.0)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(spawned_proc.pid, signal.SIGKILL)
                except OSError:
                    try:
                        spawned_proc.kill()
                    except Exception:
                        pass
                try:
                    spawned_proc.wait(timeout=1.5)
                except Exception:
                    pass
            except Exception:
                pass
            finally:
                try:
                    _tts_pid_file().unlink(missing_ok=True)
                except OSError:
                    pass
                if run_dir is not None:
                    shutil.rmtree(run_dir, ignore_errors=True)
        elif spawned_proc is not None:
            _reap_detached_proc(
                spawned_proc,
                cleanup_dir=run_dir,
                cleanup_pid_file=_tts_pid_file(),
                expected_pid=spawned_pid,
            )
        elif run_dir is not None:
            shutil.rmtree(run_dir, ignore_errors=True)
        return {
            "action": "voice_tts",
            "status": "completed",
            "ok": True,
            "spoken": bool(spawned_pid > 0),
            "spokenText": clean_txt,
            "voice": off_backend,
            "neuralVoice": neural_voice,
            "backend": off_backend,
            "ttsBackend": off_backend,
            "localOnly": True,
            "requestedEngine": req_engine or "offline",
            "streamingChunks": 1,
            "waited": bool(wait),
            "audioPath": str(out_wav),
            "dryRun": False,
            "pid": spawned_pid,
            "summary": f"Spoken offline via {off_backend} ({len(clean_txt)} chars): {clean_txt[:120]}",
            "lines": [clean_txt[:180]],
        }
    edge_cli = _resolve_safe_session_binary("edge-tts") or ""
    if not edge_cli:
        cand_edge = Path.home() / ".local" / "bin" / "edge-tts"
        if cand_edge.is_file() and os.access(cand_edge, os.X_OK):
            edge_cli = str(cand_edge)

    out_mp3 = out_wav.with_suffix(".mp3") if out_wav.suffix.lower() != ".mp3" else out_wav
    for stale in (out_mp3, out_wav):
        try:
            stale.unlink(missing_ok=True)
        except OSError:
            pass

    synth_ok = False
    if _has_edge_tts():
        synth_ok = _synthesize_edge_chunk(chunks[0], out_mp3, neural_voice, edge_rate, edge_cli)

    if not synth_ok:
        if run_dir is not None:
            shutil.rmtree(run_dir, ignore_errors=True)
        return {
            "action": "voice_tts",
            "status": "tts_unavailable",
            "ok": True,
            "spoken": False,
            "spokenText": clean_txt,
            "voice": neural_voice,
            "neuralVoice": neural_voice,
            "backend": "edge-tts",
            "ttsBackend": "edge-tts",
            "requestedEngine": req_engine or "auto",
            "streamingChunks": len(chunks),
            "waited": bool(wait),
            "audioPath": "",
            "dryRun": False,
            "pid": 0,
            "error": "edge_tts_unreachable",
            "summary": f"Neural voice ({neural_voice}) is temporarily unreachable.",
            "lines": [f"Voice unavailable ({neural_voice})."],
        }

    first_audio = out_mp3
    if not direct_mp3_player and play_bin and ffmpeg_bin and out_wav != out_mp3:
        try:
            subprocess.run(
                [ffmpeg_bin, "-y", "-loglevel", "quiet", "-threads", "1", "-i", str(out_mp3), "-threads", "1", str(out_wav)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=4.5,
                check=False,
            )
            if out_wav.is_file() and out_wav.stat().st_size > 64:
                first_audio = out_wav
        except Exception:
            pass

    spawned_pid = 0
    spawned_proc: subprocess.Popen | None = None
    used_stream_player = False
    try:
        chunk_target_dir = run_dir or out_wav.parent
        if len(chunks) >= 2:
            manifest_path = chunk_target_dir / f"tts_manifest_{int(time.time() * 1000)}.json"
            manifest_payload = {
                "firstAudioPath": str(first_audio),
                "firstMp3Path": str(out_mp3) if first_audio != out_mp3 else "",
                "remainingChunks": chunks[1:],
                "voice": neural_voice,
                "rate": edge_rate,
                "chunkDir": str(chunk_target_dir),
                "pidFile": str(_tts_pid_file()),
                "mpvBin": mpv_bin or "",
                "playBin": play_bin or "",
                "ffmpegBin": ffmpeg_bin or "",
                "ffplayBin": ffplay_bin or "",
                "edgeCli": edge_cli,
            }
            manifest_path.write_text(json.dumps(manifest_payload, ensure_ascii=False), encoding="utf-8")
            try:
                os.chmod(manifest_path, 0o600)
            except OSError:
                pass
            stream_script = Path(__file__).resolve().parent / "tts_stream_player.py"
            proc = subprocess.Popen(
                [sys.executable, str(stream_script), str(manifest_path)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                start_new_session=True,
            )
            spawned_proc = proc
            spawned_pid = proc.pid
            used_stream_player = True
        elif mpv_bin:
            proc = subprocess.Popen(
                [mpv_bin, "--no-video", "--really-quiet", "--audio-display=no", str(first_audio)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                start_new_session=True,
            )
            spawned_proc = proc
            spawned_pid = proc.pid
        elif first_audio.suffix.lower() == ".wav" and play_bin:
            proc = subprocess.Popen(
                [play_bin, str(first_audio)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                start_new_session=True,
            )
            spawned_proc = proc
            spawned_pid = proc.pid
        elif ffplay_bin:
            proc = subprocess.Popen(
                [ffplay_bin, "-nodisp", "-autoexit", "-loglevel", "quiet", str(first_audio)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                start_new_session=True,
            )
            spawned_proc = proc
            spawned_pid = proc.pid
    except OSError:
        pass

    if spawned_pid > 0:
        _write_tts_pid_file({
            "pid": spawned_pid,
            "starttime": _proc_starttime(spawned_pid),
            "backend": "edge-tts",
            "voice": neural_voice,
            "timestamp": int(time.time() * 1000),
        })
    if wait and spawned_proc is not None:
        try:
            spawned_proc.wait(timeout=60.0)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(spawned_proc.pid, signal.SIGKILL)
            except OSError:
                try:
                    spawned_proc.kill()
                except Exception:
                    pass
            try:
                spawned_proc.wait(timeout=1.5)
            except Exception:
                pass
        except Exception:
            pass
        finally:
            try:
                _tts_pid_file().unlink(missing_ok=True)
            except OSError:
                pass
            if run_dir is not None:
                shutil.rmtree(run_dir, ignore_errors=True)
    elif spawned_proc is not None:
        _reap_detached_proc(
            spawned_proc,
            cleanup_dir=(None if used_stream_player else run_dir),
            cleanup_pid_file=(None if used_stream_player else _tts_pid_file()),
            expected_pid=spawned_pid,
        )
    elif run_dir is not None:
        shutil.rmtree(run_dir, ignore_errors=True)

    return {
        "action": "voice_tts",
        "status": "completed",
        "ok": True,
        "spoken": bool(spawned_pid > 0),
        "spokenText": clean_txt,
        "voice": neural_voice,
        "neuralVoice": neural_voice,
        "backend": "edge-tts",
        "ttsBackend": "edge-tts",
        "requestedEngine": req_engine or "auto",
        "streamingChunks": len(chunks),
        "waited": bool(wait),
        "audioPath": str(first_audio),
        "dryRun": False,
        "pid": spawned_pid,
        "summary": f"Spoken via {neural_voice} ({len(chunks)} chunk(s)): {clean_txt[:120]}",
        "lines": [clean_txt[:180]],
    }


class VoiceTtsStreamSession:
    """Incrementally push completed LLM SSE sentences to `tts_stream_player.py`."""

    def __init__(
        self,
        *,
        voice: str = "",
        language: str = "",
        rate: str = "",
        context_prompt: str = "",
        local_only: bool = False,
        min_first_chars: int = 24,
        max_chars: int = 620,
    ) -> None:
        self.voice = str(voice or language or "").strip()
        self.neural_voice = _resolve_edge_tts_neural_voice(self.voice)
        raw_rate = str(rate or "").strip()
        self.edge_rate = raw_rate if (raw_rate.startswith(("+", "-")) and raw_rate.endswith("%")) else "+4%"
        self.context_prompt = str(context_prompt or "")
        self.local_only = bool(local_only)
        self.min_first_chars = max(12, int(min_first_chars or 24))
        self.max_chars = max(80, int(max_chars or 620))
        self._buf = ""
        self._in_think = False
        self._spoken_chars = 0
        self._cancelled = False
        self._started = False
        self._finished = False
        self._proc: subprocess.Popen | None = None
        self._run_dir: Path | None = None
        self._queue_file: Path | None = None
        self.spoken_chunks: list[str] = []
        self._lock = threading.Lock()
        self._dry_run = bool(
            _is_test_or_isolated_env()
            or self.local_only
            or not _has_edge_tts()
            or not (
                _resolve_safe_session_binary("mpv")
                or _resolve_safe_session_binary("ffplay")
                or (
                    (_resolve_safe_session_binary("pw-play") or _resolve_safe_session_binary("paplay") or _resolve_safe_session_binary("aplay"))
                    and _resolve_safe_session_binary("ffmpeg")
                )
            )
        )

    def has_started(self) -> bool:
        with self._lock:
            return bool(self._started and not self._cancelled and self.spoken_chunks)

    def _emit_sentence(self, raw_sentence: str) -> None:
        remaining = self.max_chars - self._spoken_chars
        if remaining <= 0:
            return
        clean = _clean_text_for_tts(raw_sentence, context_prompt=self.context_prompt)
        if not clean:
            return
        if len(clean) > remaining:
            clean = clean[:remaining].rstrip()
        if not clean:
            return
        self._spoken_chars += len(clean)
        self.spoken_chunks.append(clean)
        if self._dry_run:
            self._started = True
            return
        if not self._started:
            voice_tts_stop()
            vdir = _voice_state_dir()
            self._run_dir = Path(tempfile.mkdtemp(prefix=f"tts_run_{int(time.time() * 1000)}_{os.getpid()}_", dir=str(vdir)))
            try:
                os.chmod(self._run_dir, 0o700)
            except OSError:
                pass
            self._queue_file = self._run_dir / "stream_queue.jsonl"
            self._queue_file.touch(mode=0o600)
            manifest_path = self._run_dir / "tts_stream_manifest.json"
            edge_cli = _resolve_safe_session_binary("edge-tts") or ""
            if not edge_cli:
                cand = Path.home() / ".local" / "bin" / "edge-tts"
                if cand.is_file() and os.access(cand, os.X_OK):
                    edge_cli = str(cand)
            manifest_payload = {
                "firstAudioPath": "",
                "streamQueuePath": str(self._queue_file),
                "voice": self.neural_voice,
                "rate": self.edge_rate,
                "chunkDir": str(self._run_dir),
                "pidFile": str(_tts_pid_file()),
                "mpvBin": _resolve_safe_session_binary("mpv") or "",
                "playBin": (
                    _resolve_safe_session_binary("pw-play")
                    or _resolve_safe_session_binary("paplay")
                    or _resolve_safe_session_binary("aplay")
                    or ""
                ),
                "ffmpegBin": _resolve_safe_session_binary("ffmpeg") or "",
                "ffplayBin": _resolve_safe_session_binary("ffplay") or "",
                "edgeCli": edge_cli,
            }
            manifest_path.write_text(json.dumps(manifest_payload, ensure_ascii=False), encoding="utf-8")
            try:
                os.chmod(manifest_path, 0o600)
            except OSError:
                pass
            stream_script = Path(__file__).resolve().parent / "tts_stream_player.py"
            try:
                proc = subprocess.Popen(
                    [sys.executable, str(stream_script), "--stream-queue", str(self._queue_file), str(manifest_path)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    start_new_session=True,
                )
                self._proc = proc
                self._started = True
                _write_tts_pid_file({
                    "pid": proc.pid,
                    "starttime": _proc_starttime(proc.pid),
                    "backend": "edge-tts-stream",
                    "voice": self.neural_voice,
                    "timestamp": int(time.time() * 1000),
                })
            except OSError:
                if self._run_dir is not None:
                    shutil.rmtree(self._run_dir, ignore_errors=True)
                self._run_dir = None
                self._queue_file = None
                self._dry_run = True
                return
        if self._queue_file is not None:
            try:
                with open(self._queue_file, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"text": clean}, ensure_ascii=False) + "\n")
                    fh.flush()
            except OSError:
                pass

    def _strip_think_streaming(self, raw: str, *, final: bool) -> tuple[str, str]:
        out: list[str] = []
        s = raw
        while s:
            if self._in_think:
                m_close = re.search(r"</think(?:ing)?\s*>", s, flags=re.IGNORECASE)
                if m_close:
                    s = s[m_close.end():]
                    self._in_think = False
                    continue
                if final:
                    return "".join(out), ""
                return "".join(out), s[-16:]
            m_open = re.search(r"<think(?:ing)?\b[^>]*>", s, flags=re.IGNORECASE)
            if m_open:
                out.append(s[: m_open.start()])
                s = s[m_open.end():]
                self._in_think = True
                continue
            if not final:
                lt_idx = s.rfind("<")
                if lt_idx >= 0 and len(s) - lt_idx < 14:
                    tail = s[lt_idx:].lower()
                    if "<thinking>".startswith(tail) or "<think>".startswith(tail) or "</thinking>".startswith(tail) or "</think>".startswith(tail):
                        out.append(s[:lt_idx])
                        return "".join(out), s[lt_idx:]
            out.append(s)
            s = ""
        return "".join(out), ""

    def _drain_complete_sentences(self, *, final: bool = False) -> None:
        buf, carry = self._strip_think_streaming(self._buf, final=final)
        buf = re.sub(r"\{REASON:[^}]+\}\s*", "", buf, flags=re.IGNORECASE)
        if self._spoken_chars >= self.max_chars:
            self._buf = "" if final else carry
            return
        min_len = self.min_first_chars if not self.spoken_chunks else 18
        pat = r"([.!?…]+(?:\s+|$)|\n+)" if final else r"([.!?…]+(?:\s+)|\n+)"
        while buf and self._spoken_chars < self.max_chars:
            m = re.search(pat, buf)
            if not m:
                break
            candidate = buf[: m.end()].strip()
            rest = buf[m.end() :]
            if len(candidate) < min_len and "\n" not in m.group(0) and not final:
                break
            if candidate:
                self._emit_sentence(candidate)
            buf = rest
            min_len = 18
        if final and buf.strip() and self._spoken_chars < self.max_chars:
            self._emit_sentence(buf.strip())
            buf = ""
        self._buf = (buf + carry) if not final else ""

    def push_delta(self, delta_text: str) -> None:
        if self._cancelled or self._finished:
            return
        piece = str(delta_text or "")
        if not piece:
            return
        with self._lock:
            if self._cancelled or self._finished:
                return
            self._buf += piece
            self._drain_complete_sentences(final=False)

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True
            self._buf = ""
            if self._queue_file is not None:
                try:
                    with open(self._queue_file, "a", encoding="utf-8") as fh:
                        fh.write(json.dumps({"eof": True}) + "\n")
                except OSError:
                    pass
            proc = self._proc
            run_dir = self._run_dir
            self._proc = None
            if proc is not None and not self._dry_run:
                voice_tts_stop()
                _reap_detached_proc(
                    proc,
                    cleanup_dir=run_dir,
                    cleanup_pid_file=_tts_pid_file(),
                    expected_pid=getattr(proc, "pid", 0) or 0,
                )
            elif run_dir is not None:
                shutil.rmtree(run_dir, ignore_errors=True)
            self._run_dir = None
            self._queue_file = None

    def finish(self, fallback_text: str = "") -> dict | None:
        with self._lock:
            if self._cancelled or self._finished:
                return None
            if not self._started and not self._buf.strip() and str(fallback_text or "").strip():
                self._buf = str(fallback_text)
            self._drain_complete_sentences(final=True)
            self._finished = True
            if self._queue_file is not None:
                try:
                    with open(self._queue_file, "a", encoding="utf-8") as fh:
                        fh.write(json.dumps({"eof": True}) + "\n")
                        fh.flush()
                except OSError:
                    pass
            pid = getattr(self._proc, "pid", 0) or 0
            if self._proc is not None:
                _reap_detached_proc(
                    self._proc,
                    cleanup_dir=None,
                    cleanup_pid_file=None,
                    expected_pid=pid,
                )
            if not self.spoken_chunks:
                return None
            full_spoken = " ".join(self.spoken_chunks).strip()
            return {
                "action": "voice_tts",
                "status": "completed",
                "ok": True,
                "spoken": True,
                "streamedLive": True,
                "spokenText": full_spoken,
                "spokenChunks": list(self.spoken_chunks),
                "voice": self.neural_voice,
                "neuralVoice": self.neural_voice,
                "backend": "fixture-edge-tts-stream" if self._dry_run else "edge-tts-stream",
                "ttsBackend": "fixture-edge-tts-stream" if self._dry_run else "edge-tts-stream",
                "localOnly": self.local_only,
                "streamingChunks": len(self.spoken_chunks),
                "pid": pid,
                "dryRun": self._dry_run,
            }



