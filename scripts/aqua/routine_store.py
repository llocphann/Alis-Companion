#!/usr/bin/env python3
"""Deterministic 0-token routines store & runner for Alis-Companion."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import tempfile
import time

from permission_store import check_permission, is_sensitive_path


_DESKTOP_READ_ACTIONS = frozenset((
    "list_windows",
    "clipboard_get",
    "primary_selection_get",
    "voice_status",
    "bluetooth_status",
    "wifi_status",
    "wifi_list",
    "audio_devices",
    "app_search",
    "clipboard_history",
    "clipboard_decode",
    "global_actions_list",
    "niri_layout_list",
    "alis_logs_diagnose",
    "zen_history",
    "zen_bookmarks",
    "zen_profiles",
    "network",
    "service_status",
))
_DESKTOP_SHELL_ACTIONS = frozenset(("launch_app", "service_restart", "session_power"))
_DESKTOP_BLOCKED_AUTONOMOUS_ACTIONS = frozenset(("session_power",))


def check_desktop_step_permission(
    action: str,
    target: str = "",
    value: str = "",
    *,
    permission_checker=None,
    source: str = "agent_step",
    now_ms: int | None = None,
) -> dict:
    """Validate a `desktop` routine step against permission_store."""
    act = str(action or "").strip().lower()
    if not act:
        return {"allowed": False, "reason": "empty_desktop_action", "category": "gui_action"}
    if act in _DESKTOP_BLOCKED_AUTONOMOUS_ACTIONS:
        return {
            "allowed": False,
            "reason": "destructive_desktop_action_requires_confirmation",
            "category": "shell_run",
            "requiresConfirmation": True,
        }
    if act == "screenshot":
        category = "screen_capture"
        level = "read"
    elif act in _DESKTOP_SHELL_ACTIONS:
        category = "shell_run"
        level = "execute"
    elif act in _DESKTOP_READ_ACTIONS:
        category = "file_read"
        level = "read"
    else:
        category = "gui_action"
        level = "write"
    checker = permission_checker if callable(permission_checker) else check_permission
    return checker(
        category,
        target_path="",
        app_id=str(target or "") if act == "launch_app" else "",
        level=level,
        explicit_prompt_target=False,
        source=source,
        now_ms=now_ms,
    )


DEFAULT_ROUTINES = [
    {
        "id": "focus_sprint",
        "name": "Focus Sprint (25m + DND + Dark)",
        "description": "Enable Do Not Disturb, switch to Dark Mode, and start a 25-minute countdown.",
        "steps": [
            {"kind": "client_action", "type": "notifications_dnd_set", "action": "dnd_set", "value": "on"},
            {"kind": "client_action", "type": "global_action", "action": "global_action", "target": "dark-mode", "value": "dark"},
            {"kind": "client_action", "type": "countdown_start", "action": "countdown_start", "target": "Focus Sprint", "value": "1500", "seconds": 1500, "label": "Focus Sprint"},
        ],
    },
    {
        "id": "clean_break",
        "name": "Clean Break (10m Countdown + Resume Notifs)",
        "description": "Turn off Do Not Disturb and start a 10-minute break timer.",
        "steps": [
            {"kind": "client_action", "type": "notifications_dnd_set", "action": "dnd_set", "value": "off"},
            {"kind": "client_action", "type": "countdown_start", "action": "countdown_start", "target": "Break", "value": "600", "seconds": 600, "label": "Break"},
        ],
    },
]


def _state_file() -> Path:
    custom = str(os.environ.get("ALIS_AQUA_ROUTINES_PATH") or "").strip()
    if custom:
        p = Path(custom).expanduser()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    xdg = str(os.environ.get("XDG_STATE_HOME") or "").strip()
    base = Path(xdg) if xdg else (Path.home() / ".local/state")
    folder = base / "alis-companion"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "routines.json"


def _slug(raw: str) -> str:
    txt = re.sub(r"[^a-z0-9_-]+", "_", str(raw or "").strip().lower()).strip("_")
    return txt or f"routine_{int(time.time())}"


def _load() -> list[dict]:
    sf = _state_file()
    if not sf.is_file():
        return [dict(r) for r in DEFAULT_ROUTINES]
    try:
        data = json.loads(sf.read_text(encoding="utf-8", errors="replace"))
        if isinstance(data, dict) and isinstance(data.get("routines"), list):
            return [r for r in data["routines"] if isinstance(r, dict)]
        if isinstance(data, list):
            return [r for r in data if isinstance(r, dict)]
    except Exception:
        pass
    return [dict(r) for r in DEFAULT_ROUTINES]


def _save(routines: list[dict]) -> None:
    sf = _state_file()
    sf.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"schemaVersion": 1, "updatedAtMs": int(time.time() * 1000), "routines": routines}, ensure_ascii=False, indent=2)
    fd, tmp_name = tempfile.mkstemp(prefix="routines.", dir=str(sf.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, sf)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def list_routines() -> list[dict]:
    return _load()


def upsert_routine(name: str, steps: list[dict], *, routine_id: str = "", description: str = "") -> dict:
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("Routine name cannot be empty")
    if not isinstance(steps, list) or not steps:
        raise ValueError("Routine requires at least one step")
    rid = _slug(routine_id or clean_name)
    routines = _load()
    entry = {
        "id": rid,
        "name": clean_name,
        "description": str(description or "").strip(),
        "steps": [dict(s) for s in steps if isinstance(s, dict)][:16],
        "updatedAtMs": int(time.time() * 1000),
    }
    replaced = False
    for idx, cur in enumerate(routines):
        if str(cur.get("id") or "") == rid:
            routines[idx] = entry
            replaced = True
            break
    if not replaced:
        routines.append(entry)
    _save(routines)
    return entry


def delete_routine(routine_id: str) -> bool:
    rid = _slug(routine_id)
    routines = _load()
    filtered = [r for r in routines if str(r.get("id") or "") != rid]
    if len(filtered) == len(routines):
        return False
    _save(filtered)
    return True


def run_routine(
    query_or_id: str,
    desktop_mod=None,
    files_mod=None,
    *,
    permission_checker=None,
    source: str = "agent_step",
    now_ms: int | None = None,
) -> dict:
    """Execute a saved routine deterministically with zero LLM tokens and full permission checks."""
    raw = str(query_or_id or "").strip().lower()
    routines = _load()
    matched = None
    for r in routines:
        rid = str(r.get("id") or "").lower()
        rname = str(r.get("name") or "").lower()
        if rid == raw or rname == raw:
            matched = r
            break
    if matched is None and raw:
        for r in routines:
            rid = str(r.get("id") or "").lower()
            rname = str(r.get("name") or "").lower()
            if raw in rid or raw in rname:
                matched = r
                break
    if matched is None:
        return {"ok": False, "error": f"Routine '{query_or_id}' not found", "available": [r.get("id") for r in routines]}

    checker = permission_checker if callable(permission_checker) else check_permission
    client_actions: list[dict] = []
    step_logs: list[str] = []
    blocked_steps: list[dict] = []
    failed_steps: list[dict] = []
    for idx, step in enumerate(matched.get("steps") or [], start=1):
        if not isinstance(step, dict):
            continue
        kind = str(step.get("kind") or "client_action").strip().lower()
        if kind == "client_action":
            act = {k: v for k, v in step.items() if k != "kind"}
            client_actions.append(act)
            step_logs.append(f"{idx}. client:{act.get('type') or act.get('action') or 'action'}")
        elif kind == "desktop" and desktop_mod is not None:
            dc_act = str(step.get("action") or "").strip()
            dc_tgt = str(step.get("target") or "").strip()
            dc_val = str(step.get("value") or "").strip()
            perm = check_desktop_step_permission(
                dc_act,
                dc_tgt,
                dc_val,
                permission_checker=checker,
                source=source,
                now_ms=now_ms,
            )
            if not perm.get("allowed"):
                reason = str(perm.get("reason") or "permission_denied")
                blocked_steps.append({"step": idx, "kind": "desktop", "action": dc_act, "reason": reason})
                step_logs.append(f"{idx}. desktop:{dc_act} (blocked:{reason})")
                continue
            try:
                res = desktop_mod.manage_desktop(
                    action=dc_act,
                    target=dc_tgt,
                    value=dc_val,
                )
                ok_flag = res.get("ok") if "ok" in res else (res.get("status") != "failed")
                step_logs.append(f"{idx}. desktop:{dc_act} ({'ok' if ok_flag else 'err'})")
            except Exception as exc:
                failed_steps.append({"step": idx, "kind": "desktop", "action": dc_act, "error": str(exc)})
                step_logs.append(f"{idx}. desktop:{dc_act} (error:{exc})")
        elif kind == "alis_files" and files_mod is not None:
            af_act = str(step.get("action") or "list").strip()
            af_params = step.get("params") if isinstance(step.get("params"), dict) else {}
            if hasattr(files_mod, "check_alis_files_permission"):
                perm = files_mod.check_alis_files_permission(
                    af_act,
                    af_params,
                    permission_checker=checker,
                    source=source,
                    now_ms=now_ms,
                )
            else:
                tp = str(af_params.get("path") or "").strip()
                if tp and is_sensitive_path(tp):
                    perm = {"allowed": False, "reason": "sensitive_path_blocked"}
                else:
                    cat = "file_delete" if af_act.lower() == "trash" else ("file_read" if af_act.lower() in ("status", "get_state", "list", "search", "disk_usage", "find_duplicates", "bulk_rename_preview", "properties", "checksum", "bookmarks", "reveal") else "file_write")
                    perm = checker(cat, target_path=tp, explicit_prompt_target=False, source=source, now_ms=now_ms)
            if not perm.get("allowed"):
                reason = str(perm.get("reason") or "permission_denied")
                blocked_steps.append({"step": idx, "kind": "alis_files", "action": af_act, "reason": reason})
                step_logs.append(f"{idx}. alis_files:{af_act} (blocked:{reason})")
                continue
            try:
                res = files_mod.dispatch(af_act, af_params)
                step_logs.append(f"{idx}. alis_files:{af_act} ({'ok' if res.get('ok') else 'err'})")
            except Exception as exc:
                failed_steps.append({"step": idx, "kind": "alis_files", "action": af_act, "error": str(exc)})
                step_logs.append(f"{idx}. alis_files:{af_act} (error:{exc})")
    out = {
        "ok": len(blocked_steps) == 0 and len(failed_steps) == 0,
        "zeroTokens": True,
        "routine": matched,
        "clientActions": client_actions,
        "steps": step_logs,
        "blockedSteps": blocked_steps,
        "failedSteps": failed_steps,
        "summary": (
            f"Executed routine `{matched.get('name')}` ({len(step_logs)} step(s), 0 LLM tokens)."
            if (not blocked_steps and not failed_steps)
            else (
                f"Routine `{matched.get('name')}` blocked {len(blocked_steps)} step(s) due to permissions."
                if blocked_steps
                else f"Routine `{matched.get('name')}` encountered {len(failed_steps)} step error(s)."
            )
        ),
    }
    if blocked_steps:
        out["error"] = f"permission_denied:{blocked_steps[0]['reason']}"
    elif failed_steps:
        out["error"] = f"step_failed:{failed_steps[0]['error']}"
    return out
