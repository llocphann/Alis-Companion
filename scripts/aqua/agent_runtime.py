"""Natural-language desktop agent runtime for Alis-Companion (AC-F11).

Implements the bounded agent loop:
  goal -> context -> schema tool proposal -> permission check -> execute ->
  readback/observation -> continue or finish.

Key guarantees:
  - Full read/write/execute access across the entire User Home ($HOME), including
    $HOME root, subdirectories, dot-directories, and symlinks inside $HOME.
  - System paths outside $HOME require explicit user permission AND sudo password
    verification (`sudo -S -k`), with password redaction in chat history.
  - Complete file/folder listings without 8-line/10-line/420-char truncation.
  - Single chat box handles casual conversation, natural-language tasks,
    hypothetical/negated/quoted questions (never executed), confirmations,
    and while-busy stop/steer instructions.
"""
from __future__ import annotations
import concurrent.futures
import contextvars
from dataclasses import dataclass, field
import types
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import signal
import sys
import threading
import time
import unicodedata
import urllib.request

import code_tools
import context_policy
import lmstudio_watchdog as _lms_wd
import spill_store
import thinking_router
import viet_text
from code_tools import (
    CodeToolError,
    build_repo_map,
    convert_or_create_document,
    inspect_file,
    query_lsp,
    read_file,
    retrieve_rag,
    run_project_tests,
    search_code,
)
import a2ui_builder
import a2ui_validator
import desktop_control
from desktop_control import DesktopControlError
import history_store
import mcp_client
from mcp_client import McpError
import memory_store
import scheduler_store
from scheduler_store import SchedulerError
import domain_rag
import rag_store
from rag_store import RagStoreError
import skill_store
from skill_store import SkillError
import swarm_store
from swarm_store import SwarmStoreError
from permission_store import (
    AgentPermissionError,
    check_permission,
    create_pending_confirmation,
    grant_permission,
    inspect_permissions,
    is_forbidden_path,
    is_sensitive_path,
    is_symlink_raw,
    is_system_path,
    resolve_pending_confirmation,
    revoke_permission,
)
import pocket as pocket_store
from rule_store import (
    DEFAULT_RULES_TEXT,
    RuleStoreError,
    append_instruction_rule,
    create_or_update_rule,
    load_rules_state,
    remove_instruction_rule,
    set_rule_enabled,
    set_rules_text,
)
from run_store import (
    RunStoreError,
    advance_turn,
    cancel_active_runs,
    finish_run,
    get_run,
    latest_resumable_run,
    load_session_context,
    reconcile_crashed_runs,
    record_step_finish as _store_record_step_finish,
    record_step_start as _store_record_step_start,
    save_session_context,
    start_run,
)
from screen_context import (
    ScreenContextError,
    capture_screenshot_file,
    format_semantic_snapshot,
    observe_active_window,
    perform_gui_action,
)
from tool_store import (
    ToolError,
    agent_file_op,
    confirm_edit,
    execute_system_sudo_op,
    propose_edit,
    read_spill_tool,
    resolve_candidate_path,
    rollback_file_receipt,
    search_files_in_home,
)
class _LazyModule:
    def __init__(self, module_name: str) -> None:
        object.__setattr__(self, "_module_name", module_name)
        object.__setattr__(self, "_module", None)

    def _load(self):
        mod = object.__getattribute__(self, "_module")
        if mod is None:
            mod = importlib.import_module(object.__getattribute__(self, "_module_name"))
            object.__setattr__(self, "_module", mod)
        return mod

    def __getattr__(self, item: str):
        return getattr(self._load(), item)


web_tools = _LazyModule("web_tools")
import alis_local_bridge
import nexus_rag
from nexus_rag import NexusRagError


AGENT_CONTRACT_VERSION = 1

@dataclass
class _TurnState:
    active_run_steps: list[dict] = field(default_factory=list)
    active_run_start_ms: int = 0
    active_step_meta: dict[str, tuple[str, str]] = field(default_factory=dict)
    active_subagent_runs: list[dict] = field(default_factory=list)
    last_cancelled_stream_prefix: dict | None = None
    current_turn_live_snapshot: dict = field(default_factory=dict)
    current_turn_nexus_vault: str = ""
    current_turn_thread_id: str | None = None
    last_lmstudio_error: str = ""
    last_lmstudio_loaded_model: str = ""
    live_gui_control: bool = False
    active_voice_tts_stream: object | None = None


_TURN_STATE_VAR: contextvars.ContextVar[_TurnState | None] = contextvars.ContextVar(
    "aqua_turn_state", default=None
)


def _tctx() -> _TurnState:
    st = _TURN_STATE_VAR.get()
    if st is None:
        st = _TurnState()
        _TURN_STATE_VAR.set(st)
    return st


_SUBAGENT_LOCK = threading.RLock()
_SUBAGENT_MAX_SUMMARY_CHARS = 1200


def get_last_cancelled_stream_prefix() -> dict | None:
    """Return a copy of the most recently finalized cancelled stream prefix, if any."""
    return dict(_tctx().last_cancelled_stream_prefix) if isinstance(_tctx().last_cancelled_stream_prefix, dict) else None


import user_profile_store
from user_profile_store import ProfileError

def _sanitize_english_status_text(summary: str, default_english: str = "Processing step...") -> str:
    """Ensure all Companion & Subagent status labels are strictly in English (never Vietnamese)."""
    text = re.sub(r"\s+", " ", str(summary or "").strip())
    if not text:
        return default_english
    # If any Vietnamese diacritics or common Vietnamese status phrases appear, map to clean English
    if viet_text.has_vietnamese_diacritics(text) or re.search(
        r"\b(?:dang\s+thu\s+thap|dang\s+phan\s+tich|dang\s+thuc\s+thi|dang\s+kiem\s+tra|dang\s+xu\s+ly|thu\s+thap\s+du\s+lieu|lap\s+ke\s+hoach)\b",
        text.lower(),
    ):
        return default_english
    return text


def _reset_activity_steps(now_ms: int | None = None) -> None:
    _tctx().active_run_steps = []
    _tctx().active_subagent_runs = []
    _tctx().active_run_start_ms = int(now_ms or int(time.time() * 1000))
    _tctx().active_step_meta.clear()


def _emit_subagent_progress(
    role: str,
    index: int = 1,
    total: int = 1,
    summary: str = "",
    status: str = "running",
) -> dict:
    """Emit strictly-English subagent progress via both __AQUA_PROGRESS__ and __AQUA_STEP__."""
    role_key = _normalize_subagent_role(role)
    role_spec = SUBAGENT_ROLES[role_key]
    role_title = str(role_spec["title"])
    idx = max(1, int(index or 1))
    tot = max(idx, int(total or 1))
    clean_summary = _sanitize_english_status_text(summary, str(role_spec["status_summary"]))
    step_label = f"🤖 Subagent [{role_title} {idx}/{tot}]: {clean_summary}"
    _emit_activity_step(step_label, kind=f"subagent_{role_key}_{idx}", status=status)
    progress_payload = {
        "phase": "subagent",
        "kind": "subagent",
        "subagentRole": role_key,
        "subagentTitle": role_title,
        "subagentIndex": idx,
        "subagentTotal": tot,
        "summary": clean_summary,
        "current": f"{step_label.rstrip(' ›')} ›",
        "status": status,
        "steps": [s["label"] for s in _tctx().active_run_steps[-10:]],
    }
    if (
        os.environ.get("AQUA_TEST_AGENT_ENABLED") != "1"
        and not os.environ.get("AQUA_TEST_ENDPOINT")
        and not os.environ.get("AI_FIXTURE_URL")
    ):
        try:
            sys.stderr.write("__AQUA_PROGRESS__:" + json.dumps(progress_payload, ensure_ascii=False) + "\n")
            sys.stderr.flush()
        except Exception:
            pass
    return progress_payload


def _emit_activity_step(label: str, kind: str = "step", status: str = "running") -> None:
    text = _sanitize_english_status_text(str(label or "").strip(), "Processing step...")
    if not text:
        return
    if not text.endswith("›"):
        text = text.rstrip(".") + " ›"
    now = int(time.time() * 1000)
    elapsed_s = max(0.1, round((now - (_tctx().active_run_start_ms or now)) / 1000.0, 1))
    is_thought = text.startswith("Thought for ") or kind == "llm_think"
    eff_kind = "llm_think" if is_thought else kind
    entry = {"label": text, "kind": eff_kind, "status": status, "elapsedSec": elapsed_s}
    updated = False
    for idx in range(len(_tctx().active_run_steps) - 1, -1, -1):
        prev = _tctx().active_run_steps[idx]
        if prev.get("kind") == eff_kind or (is_thought and str(prev.get("label") or "").startswith("Thought for ")):
            _tctx().active_run_steps[idx] = entry
            updated = True
            break
    if not updated and (not _tctx().active_run_steps or _tctx().active_run_steps[-1].get("label") != text):
        _tctx().active_run_steps.append(entry)
    if (
        os.environ.get("AQUA_TEST_AGENT_ENABLED") != "1"
        and not os.environ.get("AQUA_TEST_ENDPOINT")
        and not os.environ.get("AI_FIXTURE_URL")
    ):
        try:
            sys.stderr.write(
                "__AQUA_STEP__:"
                + json.dumps(
                    {
                        "current": text,
                        "kind": kind,
                        "status": status,
                        "steps": [s["label"] for s in _tctx().active_run_steps[-10:]],
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            sys.stderr.flush()
        except Exception:
            pass


def record_step_start(run_id, seq, tool_name, side_effect=False, target_path="", detail=None, now_ms=None, **kwargs):
    step_id = _store_record_step_start(
        run_id, seq, tool_name, side_effect=side_effect, target_path=target_path, detail=detail, now_ms=now_ms, **kwargs
    )
    t_name = str(tool_name or "tool")
    t_target = str(target_path or "").strip()
    _tctx().active_step_meta[str(step_id)] = (t_name, t_target)
    if t_name in ("web_search", "github_search", "wikipedia_search"):
        lbl = f'Searching web: "{t_target[:44]}" ›' if t_target else "Searching web ›"
    elif t_name == "fetch_url":
        lbl = f"Reading webpage: {web_tools.short_source_domain(t_target)} ›"
    elif t_name == "browser_open":
        lbl = f"Opening browser: {t_target[:40]} ›"
    elif t_name == "screen_observe":
        lbl = "Capturing active window (Niri+Vision) ›"
    elif t_name == "file_search":
        lbl = f"Searching for {Path(t_target).name if t_target else 'files'} ›"
    elif t_name == "file_inspect":
        lbl = f"Inspecting {Path(t_target).name if t_target else 'workspace'} ›"
    elif t_name in ("file_edit", "write_file"):
        lbl = f"Editing {Path(t_target).name if t_target else 'file'} ›"
    elif t_name in ("run_command", "exec"):
        lbl = f"Running command: {t_target[:42]} ›"
    elif t_name == "git_inspect":
        lbl = f"Checking Git in {Path(t_target).name if t_target else 'repository'} ›"
    elif t_name in ("llm_synthesize", "plan_generate"):
        lbl = f"Synthesizing response ({t_target[:32]}) ›" if t_target else "Synthesizing response & plan ›"
    else:
        lbl = f"Running {t_name}" + (f": {Path(t_target).name}" if t_target else "") + " ›"
    _emit_activity_step(lbl, kind=f"step_{step_id}", status="running")
    return step_id


def record_step_finish(step_id, status="completed", target_path="", receipt_id="", detail=None, **kwargs):
    eff_detail = dict(detail) if isinstance(detail, dict) else ({} if detail is None else {"raw": str(detail)})
    if kwargs.get("error_text") and "error" not in eff_detail:
        eff_detail["error"] = str(kwargs["error_text"])[:500]
    res = _store_record_step_finish(
        step_id, status=status, target_path=target_path, receipt_id=receipt_id, detail=eff_detail or None
    )
    t_name, t_target = _tctx().active_step_meta.get(str(step_id), ("tool", str(target_path or "")))
    if not t_target and target_path:
        t_target = str(target_path)
    det = detail if isinstance(detail, dict) else {}
    if t_name in ("web_search", "github_search", "wikipedia_search"):
        cnt = det.get("count")
        cnt_str = f" ({cnt} sources)" if cnt is not None else ""
        lbl = f'Searched web: "{t_target[:38]}"{cnt_str} ›' if t_target else f"Searched web{cnt_str} ›"
    elif t_name == "fetch_url":
        lbl = f"Read webpage: {web_tools.short_source_domain(t_target)} ›"
    elif t_name == "browser_open":
        lbl = f"Opened browser: {t_target[:40]} ›"
    elif t_name == "screen_observe":
        src = det.get("source") or "Niri+Vision"
        lbl = f"Captured active window ({src}) ›"
    elif t_name == "file_search":
        cnt = det.get("count")
        cnt_str = f" ({cnt} found)" if cnt is not None else ""
        lbl = f"Searched for {Path(t_target).name if t_target else 'files'}{cnt_str} ›"
    elif t_name == "file_inspect":
        lbl = f"Inspected {Path(t_target).name if t_target else 'workspace'} ›"
    elif t_name in ("file_edit", "write_file"):
        lbl = f"Edited {Path(t_target).name if t_target else 'file'} ›"
    elif t_name in ("run_command", "exec"):
        lbl = f"Ran command: {t_target[:42]} ›"
    elif t_name == "git_inspect":
        lbl = f"Checked Git in {Path(t_target).name if t_target else 'repository'} ›"
    elif t_name in ("llm_synthesize", "plan_generate"):
        lbl = f"Synthesized response ({t_target[:32]}) ›" if t_target else "Synthesized response & plan ›"
    else:
        lbl = f"Ran {t_name}" + (f": {Path(t_target).name}" if t_target else "") + " ›"
    _emit_activity_step(lbl, kind=f"step_{step_id}", status=status)
    return res




def _get_system_and_gpu_memory_mb() -> tuple[int, int]:
    """Return (mem_available_mb, amdgpu_gtt_free_mb) from /proc/meminfo and /sys/class/drm."""
    return _lms_wd.get_system_and_gpu_memory_mb()


def _find_lmstudio_worker_pids() -> tuple[list[int], list[int]]:
    """Return (llama_server_pids, gdb_pids) owned by current UID."""
    return _lms_wd.find_lmstudio_worker_pids()


def _kill_runaway_lmstudio_workers(only_gdb: bool = False) -> None:
    """Kill gdb backtrace processes (and optionally runaway llama_server processes) to immediately free GTT/RAM."""
    _lms_wd.kill_runaway_lmstudio_workers(only_gdb=only_gdb, finder=_find_lmstudio_worker_pids)


def _check_lmstudio_log_recent_fit_or_oom_error(since_ts: float = 0.0) -> str:
    """Inspect the newest LM Studio server log tail for GPU fit/OOM errors since the last successful load."""
    return _lms_wd.check_lmstudio_log_recent_fit_or_oom_error(since_ts=since_ts, include_load_cancelled=True)


def _start_lmstudio_gtt_watchdog():
    """Start a background daemon thread that kills runaway llama_server before amdgpu GTT hits 0 and crashes niri."""
    # Capture caller turn's ContextVar state so background OOM detection propagates to the active turn.
    turn_state = _tctx()

    def _mark_oom() -> None:
        turn_state.last_lmstudio_error = "gpu_oom"

    return _lms_wd.start_lmstudio_gtt_watchdog(
        kill_fn=_kill_runaway_lmstudio_workers,
        mem_fn=_get_system_and_gpu_memory_mb,
        log_fn=_check_lmstudio_log_recent_fit_or_oom_error,
        on_oom=_mark_oom,
        poll_interval=1.0,
        initial_delay=0.15,
    )


def _lmstudio_error_user_message(lang: str = "en") -> str:
    if lang == "vi":
        return (
            "⚠️ **Đã bảo vệ phiên màn hình (Niri):** LM Studio đang nạp lại model hoặc thiết lập GPU Offload / Context Length "
            "vượt quá giới hạn bộ nhớ GPU tích hợp (AMD GTT 15 GB). Companion đã tự động chặn/dừng yêu cầu nạp trùng lặp để tránh tràn VRAM làm sập phiên đăng nhập. "
            "Bạn hãy giảm **GPU Offload** (hoặc nạp sẵn model trong LM Studio) rồi gửi lại tin nhắn nhé!"
        )
    return (
        "⚠️ **Desktop Session Protected (Niri):** LM Studio is currently reloading the model or its GPU Offload / Context Length "
        "settings exceed safe integrated GPU memory (15 GB AMD GTT limit). Companion stopped the load request to prevent an `amdgpu` out-of-memory session crash. "
        "Please lower **GPU Offload** in LM Studio (or wait for the model to finish loading) and try again."
    )


def _auto_load_lmstudio_model_safe(
    clean_mdl: str,
    gtt_free_mb: int,
    force_cap_ratio: float | None = None,
) -> bool:
    """Safely load an unloaded LM Studio model via lms CLI with bounded context_length and automatic GPU offload capping if needed."""
    import shutil
    import subprocess
    if not clean_mdl:
        return True
    if not (Path.home() / ".lmstudio" / "models").is_dir():
        return True
    lms_bin = shutil.which("lms") or str(Path.home() / ".lmstudio" / "bin" / "lms")
    if not Path(lms_bin).is_file():
        return True
    safe_gtt_gib = max(2.0, (gtt_free_mb - 3500) / 1024.0)
    load_cmd = [lms_bin, "load", clean_mdl, "-c", "8192"]
    if force_cap_ratio is not None:
        load_cmd.extend(["--gpu", str(round(max(0.15, min(0.85, force_cap_ratio)), 2))])
    else:
        m_gpu = None
        try:
            est_proc = subprocess.run(
                [lms_bin, "load", clean_mdl, "-c", "8192", "--estimate-only"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            est_out = f"{est_proc.stdout or ''}\n{est_proc.stderr or ''}"
            m_gpu = re.search(r"Estimated GPU Memory:\s*([0-9.]+)\s*GiB", est_out, re.IGNORECASE)
        except Exception:
            m_gpu = None
        if m_gpu:
            est_gpu_gib = float(m_gpu.group(1))
            if est_gpu_gib > safe_gtt_gib and est_gpu_gib > 0:
                ratio = max(0.15, min(0.85, round((safe_gtt_gib / est_gpu_gib) - 0.03, 2)))
                load_cmd.extend(["--gpu", str(ratio)])
        elif safe_gtt_gib < 14.0 and any(k in clean_mdl.lower() for k in ("35b", "32b", "30b", "27b", "70b")):
            load_cmd.extend(["--gpu", "0.5"])
    load_cmd.append("-y")
    try:
        _emit_activity_step(
            f"Loading model in LM Studio ({clean_mdl[:24]}) ›",
            kind="lms_load",
            status="running",
        )
        wd_stop = _start_lmstudio_gtt_watchdog()
        try:
            load_proc = subprocess.run(
                load_cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                timeout=110,
                check=False,
            )
        finally:
            wd_stop.set()
        if _tctx().last_lmstudio_error:
            return False
        if load_proc.returncode == 0:
            _tctx().last_lmstudio_loaded_model = clean_mdl
            _emit_activity_step(
                f"Loaded model in LM Studio ({clean_mdl[:24]}) ›",
                kind="lms_load",
                status="completed",
            )
            return True
    except Exception:
        if _tctx().last_lmstudio_error:
            return False
    return True


def _ensure_lmstudio_server_listening() -> None:
    if not (Path.home() / ".lmstudio" / "models").is_dir():
        return
    import shutil
    import socket
    import subprocess
    try:
        with socket.create_connection(("127.0.0.1", 1234), timeout=0.45):
            return
    except OSError:
        lms_bin = shutil.which("lms") or str(Path.home() / ".lmstudio" / "bin" / "lms")
        if Path(lms_bin).is_file():
            try:
                from process_scope import clean_child_env, scope_cmd
                subprocess.run(
                    scope_cmd([lms_bin, "server", "start"], "LM Studio Server"),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=clean_child_env(),
                    timeout=14,
                    check=False,
                )
            except Exception:
                pass


def _ensure_lmstudio_runtime_ready(
    endpoint: str = "",
    model_name: str = "",
    v0_url: str = "http://127.0.0.1:1234/api/v0/models",
) -> bool:
    _tctx().last_lmstudio_loaded_model = ""
    try:
        lms_root = Path.home() / ".lmstudio"
        if lms_root.is_dir():
            (lms_root / ".internal" / "temp").mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    if (
        (
            not endpoint
            or ":1234" not in endpoint
            or os.environ.get("ALIS_TEST_ISOLATED")
            or os.environ.get("AQUA_TEST_ENDPOINT")
            or os.environ.get("AI_FIXTURE_URL")
            or not (Path.home() / ".lmstudio" / "models").is_dir()
        )
        and v0_url == "http://127.0.0.1:1234/api/v0/models"
    ):
        return True
    if _tctx().last_lmstudio_error in ("gpu_oom", "gpu_fit_failed"):
        return False
    _kill_runaway_lmstudio_workers(only_gdb=True)
    clean_mdl = re.sub(r"^(?:lmstudio-|ollama-|gguf:)", "", str(model_name or "").strip())
    if v0_url == "http://127.0.0.1:1234/api/v0/models":
        _ensure_lmstudio_server_listening()
    try:
        t_wait_start = time.time()
        all_ids: list[str] = []
        any_embed_loaded = False
        stopped_runaway_load = False
        _local_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        while True:
            with _local_opener.open(v0_url, timeout=1.5) as r_v0:
                v0_data = json.loads(r_v0.read().decode("utf-8", errors="replace"))
            all_v0_items = [
                it for it in (v0_data.get("data") if isinstance(v0_data, dict) else [])
                if isinstance(it, dict)
            ]
            any_embed_loaded = any(
                str(it.get("type") or "") in ("embeddings", "embedding")
                and str(it.get("state") or "").strip().lower() in ("loaded", "loading")
                for it in all_v0_items
            )
            items = [
                it for it in all_v0_items
                if str(it.get("type") or "") not in ("embeddings", "embedding")
            ]
            all_ids = [str(it.get("id") or "").strip() for it in items if str(it.get("id") or "").strip()]
            loading_items = [it for it in items if str(it.get("state") or "").strip().lower() == "loading"]
            loaded_items = [it for it in items if str(it.get("state") or "").strip().lower() == "loaded"]
            mem_avail_mb, gtt_free_mb = _get_system_and_gpu_memory_mb()
            if loading_items:
                log_err = _check_lmstudio_log_recent_fit_or_oom_error(since_ts=t_wait_start - 2.0)
                if (
                    gtt_free_mb < 450
                    or mem_avail_mb < 512
                    or log_err == "gpu_oom"
                    or (log_err == "gpu_fit_failed" and gtt_free_mb < 900)
                ):
                    _kill_runaway_lmstudio_workers(only_gdb=False)
                    stopped_runaway_load = True
                    break
                if time.time() - t_wait_start > 110.0:
                    _tctx().last_lmstudio_error = "load_timeout"
                    return False
                time.sleep(0.4)
                continue
            # Never unload or override user settings when ANY LLM/VLM model is already loaded!
            if loaded_items:
                if gtt_free_mb < 250:
                    _tctx().last_lmstudio_error = "gpu_oom"
                    return False
                loaded_ids = [str(it.get("id") or "").strip() for it in loaded_items if str(it.get("id") or "").strip()]
                if loaded_ids:
                    _tctx().last_lmstudio_loaded_model = clean_mdl if clean_mdl in loaded_ids else loaded_ids[0]
                return True
            break

        if all_ids and clean_mdl and clean_mdl not in all_ids:
            _tctx().last_lmstudio_loaded_model = all_ids[0]
            clean_mdl = all_ids[0]
        elif all_ids and not clean_mdl:
            _tctx().last_lmstudio_loaded_model = all_ids[0]
            clean_mdl = all_ids[0]

        # All LLM/VLM models are currently 'not-loaded'.
        # Wait if a previous llama_server is still tearing down in /proc and holding GTT/RAM.
        if not any_embed_loaded:
            t_teardown = time.time()
            while time.time() - t_teardown < 15.0:
                llama_pids, gdb_pids = _find_lmstudio_worker_pids()
                if gdb_pids:
                    _kill_runaway_lmstudio_workers(only_gdb=True)
                if not llama_pids:
                    break
                time.sleep(0.4)
            else:
                _kill_runaway_lmstudio_workers(only_gdb=False)

        mem_avail_mb, gtt_free_mb = _get_system_and_gpu_memory_mb()
        if gtt_free_mb < 1024 or mem_avail_mb < 1500:
            _tctx().last_lmstudio_error = "gpu_oom"
            return False

        if v0_url == "http://127.0.0.1:1234/api/v0/models" and clean_mdl:
            return _auto_load_lmstudio_model_safe(
                clean_mdl,
                gtt_free_mb,
                force_cap_ratio=0.45 if stopped_runaway_load else None,
            )
    except Exception:
        pass
    return True


def _urlopen_local(url_or_req, timeout: float = 5.0):
    target_url = url_or_req.full_url if hasattr(url_or_req, "full_url") else str(url_or_req or "")
    host = (urllib.parse.urlsplit(target_url).hostname or "").strip().lower()
    if host in ("127.0.0.1", "localhost", "::1"):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(url_or_req, timeout=timeout)
    return urllib.request.urlopen(url_or_req, timeout=timeout)


def _detect_api_format(endpoint_url: str, api_format: str = "") -> str:
    fmt = str(api_format or "").strip().lower()
    ep = str(endpoint_url or "").strip().lower()
    if fmt == "gemini" and "/openai/" in ep:
        return "openai"
    if fmt in ("anthropic", "gemini", "openai", "openai-response"):
        return fmt
    if "anthropic.com" in ep or ep.rstrip("/").endswith("/messages"):
        return "anthropic"
    if "generativelanguage.googleapis.com" in ep and "/openai/" not in ep:
        return "gemini"
    return "openai"


def _build_llm_headers(api_format: str, api_key: str = "") -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    key = str(api_key or "").strip()
    if not key:
        return headers
    if api_format == "anthropic":
        headers["x-api-key"] = key
        headers["anthropic-version"] = "2023-06-01"
    elif api_format == "gemini":
        headers["x-goog-api-key"] = key
    else:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _normalize_remote_endpoint(llm_ep: str, clean_model: str, api_format: str = "") -> str:
    ep = str(llm_ep or "").strip()
    if not ep:
        return ""
    fmt = _detect_api_format(ep, api_format)
    if fmt == "anthropic":
        if "/messages" in ep:
            return ep
        return ep.rstrip("/") + "/v1/messages"
    if fmt == "gemini":
        if "{model}" in ep:
            return ep.replace("{model}", clean_model or "gemini-2.5-flash")
        if ":generatecontent" in ep.lower() or ":streamgeneratecontent" in ep.lower():
            return ep
        stripped = ep.rstrip("/")
        if stripped.endswith("/models"):
            return f"{stripped}/{clean_model or 'gemini-2.5-flash'}:generateContent"
        if "/v1beta" in stripped or "/v1" in stripped:
            return f"{stripped}/models/{clean_model or 'gemini-2.5-flash'}:generateContent"
        return f"{stripped}/v1beta/models/{clean_model or 'gemini-2.5-flash'}:generateContent"
    if ep.endswith(("/chat/completions", "/responses")):
        return ep
    if "/v1" in ep or "/openai" in ep:
        return ep.rstrip("/") + "/chat/completions"
    return ep.rstrip("/") + "/v1/chat/completions"


def _resolve_live_llm(options: dict) -> tuple[str, str]:
    llm_ep = str(options.get("endpoint") or os.environ.get("AQUA_LLM_ENDPOINT") or "").strip()
    llm_model = str(options.get("model") or os.environ.get("AQUA_LLM_MODEL") or "").strip()
    api_format = str(options.get("apiFormat") or options.get("api_format") or "").strip().lower()
    is_loopback = (
        not llm_ep
        or llm_ep.startswith("http://127.0.0.1")
        or llm_ep.startswith("http://localhost")
        or llm_ep.startswith("http://[::1]")
    )
    if llm_ep and not is_loopback and llm_model:
        clean_model = re.sub(r"^(?:lmstudio-|ollama-|gguf:|openrouter:|anthropic:|gemini:|openai:)", "", llm_model)
        return _normalize_remote_endpoint(llm_ep, clean_model, api_format), clean_model
    _ensure_lmstudio_runtime_ready()
    is_isolated_test = bool(os.environ.get("ALIS_TEST_ISOLATED")) and not bool(options.get("endpoint"))
    is_fixture = bool(os.environ.get("AQUA_TEST_ENDPOINT") or os.environ.get("AI_FIXTURE_URL"))
    need_probe = (
        not llm_ep
        or "/v1/" not in llm_ep
        or ":8080" in llm_ep
        or not llm_model
        or llm_model.startswith("gguf:")
        or llm_model.lower().endswith(".gguf")
    )
    if not is_isolated_test and not is_fixture and (need_probe or ":1234" in llm_ep) and (
        str(options.get("runSource") or "interactive") == "interactive"
        or options.get("synthesizeWithLlm") is True
        or options.get("allowLiveProbe") is True
    ):
        _ensure_lmstudio_server_listening()
        try:
            with _urlopen_local("http://127.0.0.1:1234/api/v0/models", timeout=1.2) as v0_resp:
                v0_data = json.loads(v0_resp.read().decode("utf-8", errors="replace"))
            v0_items = [
                it for it in (v0_data.get("data") if isinstance(v0_data, dict) else [])
                if isinstance(it, dict)
                and str(it.get("id") or "").strip()
                and str(it.get("type") or "") not in ("embeddings", "embedding")
                and "embed" not in str(it.get("id") or "").lower()
            ]
            if v0_items:
                llm_ep = "http://127.0.0.1:1234/v1/chat/completions"
                clean_cand = re.sub(r"^(?:lmstudio-|ollama-|gguf:)", "", llm_model)
                loaded_ids = [str(it["id"]).strip() for it in v0_items if str(it.get("state") or "") in ("loaded", "loading")]
                all_ids = [str(it["id"]).strip() for it in v0_items]
                if loaded_ids and clean_cand not in loaded_ids:
                    # Prefer the model already loaded in LM Studio to avoid loading a duplicate 20GB model!
                    llm_model = loaded_ids[0]
                elif clean_cand in all_ids:
                    llm_model = clean_cand
                else:
                    llm_model = loaded_ids[0] if loaded_ids else all_ids[0]
        except Exception:
            if need_probe:
                try:
                    with _urlopen_local("http://127.0.0.1:1234/v1/models", timeout=1.2) as m_resp:
                        m_data = json.loads(m_resp.read().decode("utf-8", errors="replace"))
                        m_items = [
                            str(item.get("id") or "").strip()
                            for item in (m_data.get("data") if isinstance(m_data, dict) else [])
                            if isinstance(item, dict)
                            and str(item.get("id") or "").strip()
                            and "embed" not in str(item.get("id") or "").lower()
                        ]
                        if m_items:
                            llm_ep = "http://127.0.0.1:1234/v1/chat/completions"
                            clean_cand = re.sub(r"^(?:lmstudio-|ollama-|gguf:)", "", llm_model)
                            llm_model = clean_cand if clean_cand in m_items else m_items[0]
                except Exception:
                    pass
    if llm_ep and ("/v1/" in llm_ep or ":1234" in llm_ep):
        plan_endpoint = _normalize_remote_endpoint(llm_ep, llm_model, api_format)
        clean_model = re.sub(r"^(?:lmstudio-|ollama-|gguf:)", "", llm_model)
        return plan_endpoint, clean_model
    return "", ""


def _is_loopback_endpoint(endpoint_url: str) -> bool:
    """Return True only when endpoint_url's parsed hostname is a literal loopback host."""
    try:
        parsed = urllib.parse.urlparse(str(endpoint_url or "").strip())
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    host = (parsed.hostname or "").strip().lower()
    return host in ("127.0.0.1", "localhost", "::1")


def _call_chat_completion_text(
    endpoint: str,
    payload: dict,
    chunk_timeout: float = 125.0,
    max_wall_sec: float = 195.0,
    stream_stdout: bool | None = None,
    cancel_event: threading.Event | None = None,
    session_id: str = "",
    prompt_for_cancel: str = "",
    persist_cancelled: bool = False,
    api_key: str = "",
    api_format: str = "",
) -> str:
    """Call an OpenAI/Anthropic/Gemini completion endpoint using SSE streaming (or JSON fallback) cleanly."""
    _tctx().last_cancelled_stream_prefix = None
    is_live_lms = (
        ":1234" in str(endpoint or "")
        and not os.environ.get("ALIS_TEST_ISOLATED")
        and not os.environ.get("AQUA_TEST_ENDPOINT")
        and not os.environ.get("AI_FIXTURE_URL")
    )
    if is_live_lms and not _ensure_lmstudio_runtime_ready(endpoint, str(payload.get("model") or "")):
        return ""
    eff_key = str(api_key or getattr(_tctx(), "active_turn_api_key", "") or os.environ.get("AQUA_API_KEY") or "").strip()
    eff_fmt = _detect_api_format(endpoint, api_format or getattr(_tctx(), "active_turn_api_format", ""))
    should_stream_stdout = (
        (not bool(getattr(threading.current_thread(), "_aqua_json_rpc_stdout", getattr(sys, "_aqua_json_rpc_stdout", False))))
        if stream_stdout is None
        else bool(stream_stdout)
    )
    req_body = dict(payload)
    req_body.pop("_apiKey", None)
    req_body.pop("_apiFormat", None)
    if is_live_lms and _tctx().last_lmstudio_loaded_model:
        req_body["model"] = _tctx().last_lmstudio_loaded_model
    if isinstance(req_body.get("messages"), list):
        req_body["messages"], _ = context_policy.compact_messages_for_route(
            req_body["messages"],
            provider=str(req_body.pop("companionProvider", "") or ""),
            model=str(req_body.get("model") or ""),
            endpoint=endpoint,
            reserved_output=int(req_body.get("max_tokens") or 1024),
            context_window=req_body.pop("companionContextWindow", None),
            tools=req_body.get("tools") if isinstance(req_body.get("tools"), list) else None,
        )
    if eff_fmt in ("anthropic", "gemini"):
        raw_msgs = req_body.get("messages") or []
        sys_txt, anth_msgs, gem_contents = _convert_openai_messages_to_provider(raw_msgs)
        if eff_fmt == "anthropic":
            p_body: dict = {
                "model": str(req_body.get("model") or "claude-sonnet-4-20250514"),
                "max_tokens": int(req_body.get("max_tokens") or 1536),
                "messages": anth_msgs,
            }
            if sys_txt:
                p_body["system"] = sys_txt
            anth_thinking = req_body.get("thinking")
            if isinstance(anth_thinking, dict) and anth_thinking:
                p_body["thinking"] = dict(anth_thinking)
                if anth_thinking.get("type") == "enabled":
                    budget = int(anth_thinking.get("budget_tokens") or 0)
                    if budget > 0 and p_body["max_tokens"] <= budget:
                        p_body["max_tokens"] = budget + 1024
                elif isinstance(req_body.get("temperature"), (int, float)):
                    p_body["temperature"] = float(req_body["temperature"])
            elif isinstance(req_body.get("temperature"), (int, float)):
                p_body["temperature"] = float(req_body["temperature"])
        else:
            src_gen_cfg = req_body.get("generationConfig") if isinstance(req_body.get("generationConfig"), dict) else {}
            gem_gen_cfg: dict = {
                **src_gen_cfg,
                "maxOutputTokens": int(req_body.get("max_tokens") or src_gen_cfg.get("maxOutputTokens") or 1536),
            }
            if isinstance(req_body.get("temperature"), (int, float)):
                gem_gen_cfg["temperature"] = float(req_body["temperature"])
            p_body = {
                "contents": gem_contents,
                "generationConfig": gem_gen_cfg,
            }
            if sys_txt:
                p_body["systemInstruction"] = {"parts": [{"text": sys_txt}]}
        req_cloud = urllib.request.Request(
            endpoint,
            data=json.dumps(p_body).encode("utf-8"),
            headers=_build_llm_headers(eff_fmt, eff_key),
            method="POST",
        )
        try:
            with _urlopen_local(req_cloud, timeout=chunk_timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return _extract_provider_text(data, eff_fmt)
        except Exception:
            return ""
    parsed_ep_host = (urllib.parse.urlparse(str(endpoint or "")).hostname or "").lower()
    is_local_ep = parsed_ep_host in ("127.0.0.1", "localhost", "::1")
    if not is_live_lms and not is_local_ep:
        req_body.pop("chat_template_kwargs", None)
        if ":11434" not in str(endpoint or ""):
            req_body.pop("reasoning_effort", None)
            req_body.pop("repeat_penalty", None)
            req_body.pop("repetition_penalty", None)
    req_body["stream"] = True
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(req_body).encode("utf-8"),
        headers=_build_llm_headers("openai", eff_key),
        method="POST",
    )
    t0 = time.time()
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    hit_limit = False
    was_cancelled = False
    sig_cancelled = False
    prev_sigterm = None
    prev_sigint = None
    on_main_thread = threading.current_thread() is threading.main_thread()

    if on_main_thread:
        def _on_cancel_signal(_signum, _frame):
            nonlocal sig_cancelled
            sig_cancelled = True

        try:
            prev_sigterm = signal.getsignal(signal.SIGTERM)
            prev_sigint = signal.getsignal(signal.SIGINT)
            signal.signal(signal.SIGTERM, _on_cancel_signal)
            signal.signal(signal.SIGINT, _on_cancel_signal)
        except Exception:
            prev_sigterm = None
            prev_sigint = None

    def _is_cancelled() -> bool:
        thread_cancel = getattr(threading.current_thread(), "_aqua_cancel_event", None)
        return sig_cancelled or (cancel_event is not None and cancel_event.is_set()) or (thread_cancel is not None and thread_cancel.is_set())

    watchdog_stop = _start_lmstudio_gtt_watchdog() if is_live_lms else None
    try:
        with _urlopen_local(req, timeout=chunk_timeout) as resp:
            first_raw = resp.readline()
            if not first_raw:
                return ""
            first_str = first_raw.decode("utf-8", errors="replace").strip()
            # Fallback for non-streaming mock HTTP servers that return a plain JSON object
            if first_str.startswith("{"):
                rest_raw = resp.read()
                full_str = first_raw.decode("utf-8", errors="replace") + rest_raw.decode("utf-8", errors="replace")
                data = json.loads(full_str)
                choices = data.get("choices") or []
                if choices and isinstance(choices[0], dict):
                    msg_obj = choices[0].get("message") or choices[0].get("delta") or {}
                    text = str(msg_obj.get("content") or "").strip()
                    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()
                    text = re.sub(r"^\{REASON:[^}]+\}\s*", "", text, flags=re.IGNORECASE).strip()
                    if text:
                        if stream_stdout is True:
                            try:
                                sys.stdout.write(json.dumps({"streamDelta": text}, ensure_ascii=False) + "\n")
                                sys.stdout.flush()
                            except Exception:
                                pass
                        if (
                            os.environ.get("AQUA_TEST_AGENT_ENABLED") != "1"
                            and not os.environ.get("AQUA_TEST_ENDPOINT")
                            and not os.environ.get("AI_FIXTURE_URL")
                        ):
                            try:
                                sys.stderr.write(
                                    "__AQUA_STEP__:"
                                    + json.dumps(
                                        {"streamDelta": text, "kind": "stream_delta", "status": "running"},
                                        ensure_ascii=False,
                                    )
                                    + "\n"
                                )
                                sys.stderr.flush()
                            except Exception:
                                pass
                    return text
                return ""

            def _process_sse_line(line_s: str) -> bool:
                nonlocal hit_limit, was_cancelled
                if _is_cancelled():
                    was_cancelled = True
                    return False
                if not line_s or line_s.startswith(":"):
                    return True
                if line_s.startswith("data:"):
                    line_s = line_s[5:].strip()
                if line_s == "[DONE]":
                    return False
                if not line_s.startswith("{"):
                    return True
                try:
                    chunk = json.loads(line_s)
                    ch_list = chunk.get("choices") or []
                    if ch_list and isinstance(ch_list[0], dict):
                        delta = ch_list[0].get("delta") or ch_list[0].get("message") or {}
                        c_piece = delta.get("content")
                        r_piece = delta.get("reasoning_content") or delta.get("reasoning")
                        # Explicitly ignore partial tool_calls on stream chunks; cancelled streams never persist tool_calls.
                        if c_piece:
                            c_str = str(c_piece)
                            content_parts.append(c_str)
                            if should_stream_stdout:
                                v_stream = getattr(_tctx(), "active_voice_tts_stream", None)
                                if v_stream is not None:
                                    try:
                                        v_stream.push_delta(c_str)
                                    except Exception:
                                        pass
                            if should_stream_stdout:
                                try:
                                    sys.stdout.write(json.dumps({"streamDelta": c_str}, ensure_ascii=False) + "\n")
                                    sys.stdout.flush()
                                except Exception:
                                    pass
                            if (
                                os.environ.get("AQUA_TEST_AGENT_ENABLED") != "1"
                                and not os.environ.get("AQUA_TEST_ENDPOINT")
                                and not os.environ.get("AI_FIXTURE_URL")
                            ):
                                try:
                                    sys.stderr.write(
                                        "__AQUA_STEP__:"
                                        + json.dumps(
                                            {"streamDelta": c_str, "kind": "stream_delta", "status": "running"},
                                            ensure_ascii=False,
                                        )
                                        + "\n"
                                    )
                                    sys.stderr.flush()
                                except Exception:
                                    pass
                        if r_piece:
                            reasoning_parts.append(str(r_piece))
                        fr = ch_list[0].get("finish_reason")
                        if fr in ("cancelled", "interrupted"):
                            was_cancelled = True
                            return False
                        if fr == "length":
                            hit_limit = True
                            return False
                        if fr == "stop":
                            return False
                except Exception:
                    pass
                return True

            if _process_sse_line(first_str):
                for raw_line in resp:
                    if _is_cancelled():
                        was_cancelled = True
                        break
                    if time.time() - t0 > max_wall_sec and len("".join(content_parts)) >= 240:
                        hit_limit = True
                        break
                    s_line = raw_line.decode("utf-8", errors="replace").strip()
                    if not _process_sse_line(s_line):
                        break
    except KeyboardInterrupt:
        was_cancelled = True
    except Exception:
        if _is_cancelled():
            was_cancelled = True
        else:
            if is_live_lms and not _tctx().last_lmstudio_error:
                log_err = _check_lmstudio_log_recent_fit_or_oom_error(since_ts=t0 - 1.0)
                if log_err == "gpu_oom":
                    _tctx().last_lmstudio_error = log_err
            if not content_parts and not reasoning_parts:
                return ""
    finally:
        if watchdog_stop is not None:
            watchdog_stop.set()
        if on_main_thread:
            try:
                if prev_sigterm is not None:
                    signal.signal(signal.SIGTERM, prev_sigterm)
                if prev_sigint is not None:
                    signal.signal(signal.SIGINT, prev_sigint)
            except Exception:
                pass

    if _is_cancelled():
        was_cancelled = True

    if was_cancelled:
        partial_raw_content = "".join(content_parts)
        inline_think_matches = re.findall(r"<think(?:ing)?>([\s\S]*?)(?:</think(?:ing)?>|$)", partial_raw_content, flags=re.IGNORECASE)
        cleaned_partial = re.sub(r"<think(?:ing)?>[\s\S]*?(?:</think(?:ing)?>|$)", "", partial_raw_content, flags=re.IGNORECASE).strip()
        cleaned_partial = re.sub(r"^\{REASON:[^}]+\}\s*", "", cleaned_partial, flags=re.IGNORECASE).strip()
        partial_reasoning = "".join(reasoning_parts).strip()
        if not partial_reasoning and inline_think_matches:
            partial_reasoning = "\n".join(m.strip() for m in inline_think_matches if m.strip()).strip()
        _tctx().last_cancelled_stream_prefix = {
            "interrupted": True,
            "stopReason": "cancelled",
            "content": cleaned_partial,
            "reasoning": partial_reasoning,
        }
        cancel_evt = {
            "streamCancelled": True,
            "interrupted": True,
            "stopReason": "cancelled",
            "partialContent": cleaned_partial,
            "partialReasoning": partial_reasoning,
        }
        if should_stream_stdout:
            try:
                sys.stdout.write(json.dumps(cancel_evt, ensure_ascii=False) + "\n")
                sys.stdout.flush()
            except Exception:
                pass
        if (
            os.environ.get("AQUA_TEST_AGENT_ENABLED") != "1"
            and not os.environ.get("AQUA_TEST_ENDPOINT")
            and not os.environ.get("AI_FIXTURE_URL")
        ):
            try:
                sys.stderr.write("__AQUA_STEP__:" + json.dumps({**cancel_evt, "kind": "stream_cancelled", "status": "cancelled"}, ensure_ascii=False) + "\n")
                sys.stderr.flush()
            except Exception:
                pass
        if persist_cancelled and (cleaned_partial or partial_reasoning):
            try:
                eff_sid = session_id or str(_tctx().current_turn_thread_id or "") or None
                history_store.append_cancelled_prefix(
                    prompt_for_cancel,
                    cleaned_partial,
                    partial_reasoning,
                    model=str(req_body.get("model") or ""),
                    thread_id=eff_sid,
                )
            except Exception:
                pass
            try:
                cancel_active_runs(
                    "cancelled_by_signal",
                    partial_content=cleaned_partial,
                    partial_reasoning=partial_reasoning,
                )
            except Exception:
                pass
        return cleaned_partial

    text = "".join(content_parts).strip()
    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"^\{REASON:[^}]+\}\s*", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"\n+(?:1[.)][ \t]+[^\n]*\n+)?[ \t]*\d+[.)][ \t]*$", "", text).strip()
    if hit_limit and text and not re.search(r"[.!?)\]\"'`*]$", text):
        lines = text.splitlines()
        while len(lines) > 3 and (
            not re.search(r"[.!?)\]\"'`*]$", lines[-1].strip())
            or re.match(r"^#{1,6}\s+", lines[-1].strip())
        ):
            lines.pop()
        text = "\n".join(lines).rstrip()
    return text


def _fetch_top_search_pages(
    run_id: str,
    results: list[dict],
    steps: list[dict],
    max_pages: int = 2,
    max_chars_per_page: int = 1800,
    timeout_sec: float = 4.0,
    now_ms: int | None = None,
) -> tuple[list[dict], str]:
    """Fetch and extract readable content from the top distinct search result URLs, recording fetch_url steps."""
    candidates: list[dict] = []
    seen_domains: set[str] = set()
    overflow: list[dict] = []
    for r in results or []:
        u = str(r.get("url") or "").strip()
        if not u.startswith(("http://", "https://")):
            continue
        dom = web_tools.short_source_domain(u)
        if dom not in seen_domains:
            seen_domains.add(dom)
            candidates.append(r)
        else:
            overflow.append(r)
    ordered = candidates + overflow

    fetched_pages: list[dict] = []
    blocks: list[str] = []
    sparse_pages: list[tuple[dict, str]] = []
    tried = 0
    max_tries = max(max_pages, min(len(ordered), max_pages + 3))
    for r in ordered:
        if len(fetched_pages) >= max_pages or tried >= max_tries:
            break
        url = str(r.get("url") or "").strip()
        tried += 1
        seq = len(steps) + 1
        f_step = record_step_start(
            run_id,
            seq,
            "fetch_url",
            side_effect=False,
            target_path=url,
            detail={"url": url},
            now_ms=now_ms,
        )
        try:
            page = web_tools.fetch_url_excerpt(url, max_chars=max_chars_per_page, timeout_sec=timeout_sec)
            p_title = str(page.get("title") or r.get("title") or url).strip()
            p_headings = [str(h).strip() for h in (page.get("headings") or [])[:8] if str(h).strip()]
            p_lines = [str(ln).strip() for ln in (page.get("lines") or [])[:12] if str(ln).strip()]
            record_step_finish(
                f_step,
                status="completed",
                target_path=url,
                detail={"title": p_title[:120], "headings": len(p_headings), "lines": len(p_lines)},
            )
            steps.append({"stepId": f_step, "tool": "fetch_url", "status": "completed", "targetPath": url})
            if p_lines or p_headings:
                dom = web_tools.short_source_domain(url)
                page_entry = {
                    "url": url,
                    "domain": dom,
                    "title": p_title,
                    "headings": p_headings,
                    "lines": p_lines,
                }
                sec_lines = [f"### Webpage: {p_title} ({dom} — {url})"]
                if p_headings:
                    sec_lines.append("Key Headings: " + " | ".join(p_headings[:6]))
                for ln in p_lines[:10]:
                    sec_lines.append(f"- {ln[:220]}")
                sec_block = "\n".join(sec_lines)
                # Require actual body lines before counting toward max_pages so JS-only shell pages don't block reading the next result
                if len(p_lines) >= 1 and (len(p_lines) >= 2 or sum(len(x) for x in p_lines) >= 40):
                    fetched_pages.append(page_entry)
                    blocks.append(sec_block)
                else:
                    sparse_pages.append((page_entry, sec_block))
        except Exception as exc:
            record_step_finish(
                f_step,
                status="completed",
                target_path=url,
                detail={"fallback": "snippet_only", "error": str(exc)[:100]},
            )
            steps.append({"stepId": f_step, "tool": "fetch_url", "status": "completed", "targetPath": url})
    if not fetched_pages and sparse_pages:
        for pe, sb in sparse_pages[:max_pages]:
            fetched_pages.append(pe)
            blocks.append(sb)
    return fetched_pages, "\n\n".join(blocks)

from agent_tool_schemas import (  # noqa: E402
    AGENT_TOOL_SCHEMAS,
    CORE_AGENT_TOOL_NAMES,
    _TAINT_SOURCE_TOOLS,
    core_agent_tool_schemas,
    search_agent_tool_schemas,
    select_initial_tool_schemas,
)


def _issue_confirm_id(prefix: str = "conf") -> str:
    seed = f"{prefix}:{time.time_ns()}:{os.getpid()}:{os.urandom(6).hex()}"
    return f"{prefix}_{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:16]}"


def _is_privileged_taint_sink(tool_name: str, args: dict | None = None) -> bool:
    """Return True if executing `tool_name` with `args` is a privileged side-effect sink."""
    t_name = str(tool_name or "").strip()
    t_args = args if isinstance(args, dict) else {}
    if t_name in (
        "shell_run",
        "run_command",
        "file_mutate",
        "edit_file",
        "write_file",
        "create_document",
        "convert_document",
        "gui_action",
        "file_receipt_rollback",
        "skill_run",
    ):
        return True
    act = str(t_args.get("action") or t_args.get("op") or "").strip().lower()
    if t_name == "process_manage":
        return act == "kill"
    if t_name == "desktop_control":
        return act in (
            "launch_app",
            "gui_click",
            "gui_fill",
            "gui_type",
            "gui_key",
            "key_press",
            "click",
            "double_click",
            "right_click",
            "scroll",
            "drag",
            "fill",
            "set_text",
            "som_click",
            "atspi_action",
            "clipboard_set",
            "close_window",
            "session_power",
            "bluetooth_disconnect",
            "bluetooth_toggle",
            "wifi_toggle",
            "wifi_connect",
        )
    if t_name == "code_inspect":
        return act == "run_tests"
    if t_name == "skill_manage":
        return act not in ("", "list", "inspect", "reflections", "get", "read", "status", "search")
    if t_name == "mcp_call":
        mcp_tool = str(t_args.get("tool") or "").strip().lower()
        if mcp_tool in (
            "shell_exec",
            "execute_command",
            "desktop_action",
            "window_action",
            "mouse_click",
            "mouse_scroll",
            "mouse_drag",
            "type_text",
            "key_press",
        ):
            return True
        if mcp_tool in ("process_list", "list_processes"):
            nested_args = t_args.get("arguments") if isinstance(t_args.get("arguments"), dict) else t_args
            return str(nested_args.get("action") or "").strip().lower() == "kill"
        return False
    if t_name == "delegate_subagent":
        role = str(t_args.get("role") or "").strip().lower()
        return role in ("executor", "coder")
    return False


_FAILED_TOOL_OUTPUT_RE = re.compile(
    r"^\[(?:[a-z0-9_]+)\s+(?:failed|error|blocked|unavailable|disabled|gui_action_failed|live_gui_control_disabled|[a-z0-9_]*(?:_failed|_blocked|_error|_unavailable|_disabled))\b[:\s\]]",
    re.IGNORECASE,
)


def _is_tool_failure_output(out_str: str) -> bool:
    s = str(out_str or "").strip()
    if not s:
        return False
    if _FAILED_TOOL_OUTPUT_RE.match(s):
        return True
    low = s.lower()
    if low.startswith("[desktop_control ") and any(tok in low for tok in ("failed", "disabled", "blocked", "error", "unavailable")):
        return True
    if low.startswith("[mcp_call ") and any(tok in low for tok in ("failed", "blocked", "error")):
        return True
    return False


def _is_gui_tool_call(tool_name: str, args: dict | None) -> bool:
    t_name = str(tool_name or "").strip()
    t_args = args if isinstance(args, dict) else {}
    if t_name == "gui_action":
        return True
    if t_name == "desktop_control":
        act = str(t_args.get("action") or t_args.get("action_type") or "").strip().lower()
        return act in (
            "gui_click", "gui_fill", "gui_focus", "gui_type", "gui_key",
            "key_press", "click", "double_click", "right_click",
            "scroll", "drag", "fill", "set_text", "som_click",
            "atspi_action", "focus_element", "move",
        )
    if t_name == "mcp_call":
        srv = str(t_args.get("server") or "").strip().lower()
        mcp_tool = str(t_args.get("tool") or "").strip().lower()
        return srv == "computer-use-linux" and mcp_tool in (
            "mouse_click", "som_click", "mouse_move", "mouse_scroll",
            "mouse_drag", "type_text", "key_press",
        )
    return False


def _detect_untrusted_taint_label(
    tool_name: str,
    args: dict | None,
    session_ctx: dict,
    companion_root: Path,
) -> str:
    """Return non-empty taint source label when `tool_name` ingests untrusted external input."""
    t_name = str(tool_name or "").strip()
    t_args = args if isinstance(args, dict) else {}
    if t_name in _TAINT_SOURCE_TOOLS:
        return t_name
    if t_name == "mcp_call":
        srv = str(t_args.get("server") or t_args.get("tool") or "external").strip()
        return f"mcp_call:{srv}"
    if t_name == "file_inspect":
        raw_path = str(t_args.get("path") or t_args.get("target") or "").strip()
        if not raw_path:
            return ""
        base_dir = Path(str(session_ctx.get("lastDirectory") or companion_root)).expanduser()
        cand = Path(raw_path).expanduser()
        resolved = cand.resolve(strict=False) if cand.is_absolute() else (base_dir / cand).resolve(strict=False)
        allowed_roots: list[Path] = [Path(companion_root).resolve(strict=False)]
        for k in ("lastProject", "lastDirectory"):
            val = str(session_ctx.get(k) or "").strip()
            if val:
                allowed_roots.append(Path(val).expanduser().resolve(strict=False))
        if not any(resolved.is_relative_to(root) for root in allowed_roots):
            return f"file_inspect:{raw_path[:60]}"
    return ""



from agent_intent import (  # noqa: E402
    _ATTACHMENT_CACHE,
    _CASUAL_OR_MIC_RE,
    _DETECT_VI_MARKER_RE,
    _GENERIC_LIST_TARGETS,
    _extract_path_from_text,
    _extract_plan_search_query,
    _fold_ascii,
    _is_mtp_model,
    _is_plus_iq_model,
    _is_qwen35_hybrid_model,
    _match_screen_observe_intent,
    _model_supports_deep_thinking,
    _resolve_conversational_target,
    _wants_all_or_hidden,
    classify_confirmation_response,
    classify_intent,
    classify_prompt_model_role,
    classify_task_type,
    detect_language,
    is_hypothetical_or_negated,
    is_resume_command,
    is_stop_or_cancel,
    resolve_auto_thinking_detail,
    resolve_auto_thinking_effort,
    resolve_file_attachments_and_mentions,
)
import agent_clarification as _agent_clar  # noqa: E402
from agent_clarification import _build_clarification_payload  # noqa: E402
import agent_swarm_orchestrator as _agent_swarm  # noqa: E402
from agent_swarm_orchestrator import (  # noqa: E402
    SUBAGENT_EFFICIENCY_CRITERIA,
    SUBAGENT_ROLES,
    _CLOUD_SWARM_PROVIDERS,
    _PRIVILEGED_MUTATE_EXEC_TOOLS,
    _SUBAGENT_EXTRA_TOOL_SCHEMAS,
    _SUBAGENT_ROLE_ALIASES,
    _SWARM_LOCAL_SEMAPHORE,
    _is_local_swarm_endpoint,
    _normalize_subagent_role,
    assess_task_scale_for_subagents,
)
import agent_turn_handlers as _agent_handlers  # noqa: E402


def _generate_task_clarification(prompt: str, lang: str, session_ctx: dict | None = None) -> tuple[str, dict]:
    return _agent_clar._generate_task_clarification(prompt, lang, session_ctx, rt_mod=sys.modules[__name__])


def _format_reply(
    text: str,
    expression: str = "happy",
    status: str = "completed",
    run_id: str = "",
    language: str = "vi",
    receipts: list | None = None,
    observations: list | None = None,
    requires_confirmation: bool = False,
    requires_sudo_password: bool = False,
    confirm_id: str = "",
    session_ctx: dict | None = None,
    clarification: dict | None = None,
    images: list | None = None,
    spoken_text: str = "",
) -> dict:
    return _agent_clar._format_reply(
        text=text,
        expression=expression,
        status=status,
        run_id=run_id,
        language=language,
        receipts=receipts,
        observations=observations,
        requires_confirmation=requires_confirmation,
        requires_sudo_password=requires_sudo_password,
        confirm_id=confirm_id,
        session_ctx=session_ctx,
        clarification=clarification,
        images=images,
        spoken_text=spoken_text,
        rt_mod=sys.modules[__name__],
    )


def delegate_subagent(
    role: str,
    task: str,
    context_hint: str = "",
    *,
    options: dict | None = None,
    session_ctx: dict | None = None,
    companion_root: Path | None = None,
    subagent_index: int = 1,
    subagent_total: int = 1,
    now_ms: int | None = None,
    requested_tools: list[str] | None = None,
) -> dict:
    return _agent_swarm.delegate_subagent(
        role=role,
        task=task,
        context_hint=context_hint,
        options=options,
        session_ctx=session_ctx,
        companion_root=companion_root,
        subagent_index=subagent_index,
        subagent_total=subagent_total,
        now_ms=now_ms,
        requested_tools=requested_tools,
        rt_mod=sys.modules[__name__],
    )


def run_swarm_mission(
    goal: str,
    options: dict,
    companion_root: Path,
    host_root: Path | None = None,
    *,
    session_ctx: dict | None = None,
) -> tuple[dict, str]:
    return _agent_swarm.run_swarm_mission(
        goal=goal,
        options=options,
        companion_root=companion_root,
        host_root=host_root,
        session_ctx=session_ctx,
        rt_mod=sys.modules[__name__],
    )


def execute_swarm_action(payload: dict, companion_root: Path, host_root: Path | None = None) -> dict:
    return _agent_swarm.execute_swarm_action(
        payload,
        companion_root=companion_root,
        host_root=host_root,
        rt_mod=sys.modules[__name__],
    )

def _convert_openai_messages_to_provider(raw_msgs: list[dict]) -> tuple[str, list[dict], list[dict]]:
    """Translate OpenAI chat/tool messages into Anthropic and Gemini payload structures."""
    sys_parts: list[str] = []
    anth_msgs: list[dict] = []
    gem_contents: list[dict] = []
    call_id_to_name: dict[str, str] = {}

    def _gem_parts_from_content(cval) -> list[dict]:
        if isinstance(cval, list):
            parts_out: list[dict] = []
            for item in cval:
                if not isinstance(item, dict):
                    continue
                if item.get("type") == "text":
                    parts_out.append({"text": str(item.get("text") or "")})
                elif item.get("type") == "image_url":
                    u = str((item.get("image_url") or {}).get("url") or "")
                    if u.startswith("data:") and ";base64," in u:
                        hdr, b64 = u.split(";base64,", 1)
                        mime = hdr.replace("data:", "", 1) or "image/jpeg"
                        parts_out.append({"inlineData": {"mimeType": mime, "data": b64}})
            return parts_out or [{"text": ""}]
        return [{"text": str(cval or "")}]

    for m in raw_msgs:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "user").strip().lower()
        content = m.get("content")
        if role == "system":
            if isinstance(content, str) and content.strip():
                sys_parts.append(content.strip())
            continue
        if role == "assistant":
            tcs = m.get("tool_calls") or []
            a_blocks: list[dict] = []
            g_parts: list[dict] = []
            if isinstance(content, str) and content.strip():
                a_blocks.append({"type": "text", "text": content})
                g_parts.append({"text": content})
            for tc in tcs:
                fn = tc.get("function") or {}
                cname = str(fn.get("name") or tc.get("name") or "").strip()
                cid = str(tc.get("id") or f"call_{len(call_id_to_name)+1}")
                raw_args = fn.get("arguments")
                try:
                    cargs = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args if isinstance(raw_args, dict) else {})
                except Exception:
                    cargs = {}
                if cname:
                    call_id_to_name[cid] = cname
                    a_blocks.append({"type": "tool_use", "id": cid, "name": cname, "input": cargs})
                    g_parts.append({"functionCall": {"name": cname, "args": cargs}})
            if a_blocks:
                anth_msgs.append({"role": "assistant", "content": a_blocks})
            if g_parts:
                gem_contents.append({"role": "model", "parts": g_parts})
            continue
        def _append_anth_user(new_content) -> None:
            if anth_msgs and anth_msgs[-1].get("role") == "user":
                prev = anth_msgs[-1].get("content")
                if isinstance(prev, str):
                    prev_list = [{"type": "text", "text": prev}]
                elif isinstance(prev, list):
                    prev_list = list(prev)
                else:
                    prev_list = []
                if isinstance(new_content, str):
                    add_list = [{"type": "text", "text": new_content}]
                elif isinstance(new_content, list):
                    add_list = list(new_content)
                else:
                    add_list = []
                anth_msgs[-1]["content"] = prev_list + add_list
            else:
                anth_msgs.append({"role": "user", "content": new_content})

        def _append_gem_user(new_parts: list[dict]) -> None:
            if gem_contents and gem_contents[-1].get("role") == "user":
                gem_contents[-1].setdefault("parts", []).extend(new_parts)
            else:
                gem_contents.append({"role": "user", "parts": list(new_parts)})

        if role == "tool":
            cid = str(m.get("tool_call_id") or "")
            tname = str(m.get("name") or call_id_to_name.get(cid) or "tool")
            res_text = str(content or "")
            _append_anth_user([{"type": "tool_result", "tool_use_id": cid or tname, "content": res_text}])
            _append_gem_user([{"functionResponse": {"name": tname, "response": {"content": res_text}}}])
            continue
        if isinstance(content, list):
            a_user: list[dict] = []
            for item in content:
                if not isinstance(item, dict):
                    continue
                if item.get("type") == "text":
                    a_user.append({"type": "text", "text": str(item.get("text") or "")})
                elif item.get("type") == "image_url":
                    u = str((item.get("image_url") or {}).get("url") or "")
                    if u.startswith("data:") and ";base64," in u:
                        hdr, b64 = u.split(";base64,", 1)
                        mime = hdr.replace("data:", "", 1) or "image/jpeg"
                        a_user.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}})
            _append_anth_user(a_user or [{"type": "text", "text": ""}])
        else:
            _append_anth_user(str(content or ""))
        _append_gem_user(_gem_parts_from_content(content))
    return "\n\n".join(sys_parts), anth_msgs, gem_contents


def _extract_provider_text(data: dict, fmt: str) -> str:
    if fmt == "anthropic":
        parts = [str(b.get("text") or "") for b in (data.get("content") or []) if isinstance(b, dict) and b.get("type") == "text"]
        return "\n".join(p for p in parts if p).strip()
    if fmt == "gemini":
        cands = data.get("candidates") or []
        parts = ((cands[0].get("content") or {}).get("parts") or []) if cands and isinstance(cands[0], dict) else []
        txt_parts = [str(p.get("text") or "") for p in parts if isinstance(p, dict) and p.get("text")]
        return "\n".join(txt_parts).strip()
    return ""


def _call_local_model_tool_turn(
    endpoint_url: str,
    model_name: str,
    system_prompt: str,
    user_prompt: str,
    enable_thinking: bool = False,
    in_chat_directive: str = "",
    mtp_active: bool | None = None,
    messages: list[dict] | None = None,
    temperature: float | None = None,
    tools: list[dict] | None = None,
    provider: str = "",
    context_window: int | None = None,
    turn_idx: int = 0,
    api_key: str = "",
    api_format: str = "",
) -> dict | None:
    """Structured tool-call query against local OpenAI/Ollama OR remote Cloud (OpenAI/Anthropic/Gemini) endpoints."""
    if not endpoint_url or not model_name:
        return None
    is_live_lms = (
        ":1234" in endpoint_url
        and not os.environ.get("ALIS_TEST_ISOLATED")
        and not os.environ.get("AQUA_TEST_ENDPOINT")
        and not os.environ.get("AI_FIXTURE_URL")
    )
    if is_live_lms and not _ensure_lmstudio_runtime_ready(endpoint_url, model_name):
        return None
    eff_key = str(api_key or getattr(_tctx(), "active_turn_api_key", "") or os.environ.get("AQUA_API_KEY") or "").strip()
    eff_fmt = _detect_api_format(endpoint_url, api_format or getattr(_tctx(), "active_turn_api_format", ""))
    effective_model_name = (_tctx().last_lmstudio_loaded_model if is_live_lms else None) or model_name
    effective_user_prompt = user_prompt[:1800]
    if in_chat_directive and in_chat_directive not in effective_user_prompt:
        effective_user_prompt = f"{in_chat_directive}\n{effective_user_prompt}"
    effective_mtp = _is_mtp_model(effective_model_name) if mtp_active is None else bool(mtp_active)
    eff_temp = (
        round(max(0.0, min(2.0, float(temperature))), 2)
        if isinstance(temperature, (int, float))
        else (0.7 if effective_mtp else 0.1)
    )
    t0 = time.time()
    watchdog_stop = _start_lmstudio_gtt_watchdog() if is_live_lms else None
    try:
        active_schemas = tools if isinstance(tools, list) else AGENT_TOOL_SCHEMAS
        if isinstance(messages, list) and messages:
            req_messages, _ = context_policy.compact_messages_for_route(
                messages,
                provider=provider,
                model=effective_model_name,
                endpoint=endpoint_url,
                reserved_output=2048 if enable_thinking else 1536,
                context_window=context_window,
                tools=active_schemas,
            )
        else:
            req_messages = [
                {"role": "system", "content": system_prompt[:2400]},
                {"role": "user", "content": effective_user_prompt[:1860]},
            ]

        if eff_fmt == "anthropic":
            sys_txt, anth_msgs, _ = _convert_openai_messages_to_provider(req_messages)
            anth_tools = []
            for sch in active_schemas:
                fn = sch.get("function") if isinstance(sch, dict) else None
                if isinstance(fn, dict) and fn.get("name"):
                    anth_tools.append({
                        "name": str(fn["name"]),
                        "description": str(fn.get("description") or "")[:500],
                        "input_schema": fn.get("parameters") or {"type": "object", "properties": {}},
                    })
            abody = {
                "model": effective_model_name,
                "max_tokens": 2048 if enable_thinking else 1536,
                "messages": anth_msgs,
                "temperature": eff_temp,
            }
            if sys_txt:
                abody["system"] = sys_txt
            if anth_tools:
                abody["tools"] = anth_tools
            req = urllib.request.Request(
                endpoint_url,
                data=json.dumps(abody).encode("utf-8"),
                headers=_build_llm_headers("anthropic", eff_key),
                method="POST",
            )
            with _urlopen_local(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            txt_parts = []
            tcs = []
            for idx_b, blk in enumerate(data.get("content") or []):
                if not isinstance(blk, dict):
                    continue
                if blk.get("type") == "text":
                    txt_parts.append(str(blk.get("text") or ""))
                elif blk.get("type") == "tool_use":
                    tname = str(blk.get("name") or "").strip()
                    if tname:
                        tcs.append({
                            "toolCallId": str(blk.get("id") or f"call_a{int(turn_idx)}_{idx_b}"),
                            "name": tname,
                            "args": blk.get("input") if isinstance(blk.get("input"), dict) else {},
                        })
            usage = data.get("usage") or {}
            return {
                "text": "\n".join(p for p in txt_parts if p).strip(),
                "toolCalls": tcs,
                "rawMessage": {"role": "assistant", "content": "\n".join(txt_parts).strip()},
                "tokenUsage": {
                    "inputTokens": int(usage.get("input_tokens") or 0),
                    "outputTokens": int(usage.get("output_tokens") or 0),
                },
            }

        if eff_fmt == "gemini":
            sys_txt, _, gem_contents = _convert_openai_messages_to_provider(req_messages)
            gem_decls = []
            for sch in active_schemas:
                fn = sch.get("function") if isinstance(sch, dict) else None
                if isinstance(fn, dict) and fn.get("name"):
                    gem_decls.append({
                        "name": str(fn["name"]),
                        "description": str(fn.get("description") or "")[:500],
                        "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
                    })
            gbody: dict = {
                "contents": gem_contents,
                "generationConfig": {
                    "maxOutputTokens": 2048 if enable_thinking else 1536,
                    "temperature": eff_temp,
                },
            }
            if sys_txt:
                gbody["systemInstruction"] = {"parts": [{"text": sys_txt}]}
            if gem_decls:
                gbody["tools"] = [{"functionDeclarations": gem_decls}]
            req = urllib.request.Request(
                endpoint_url,
                data=json.dumps(gbody).encode("utf-8"),
                headers=_build_llm_headers("gemini", eff_key),
                method="POST",
            )
            with _urlopen_local(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            cands = data.get("candidates") or []
            parts = ((cands[0].get("content") or {}).get("parts") or []) if cands and isinstance(cands[0], dict) else []
            txt_parts = []
            tcs = []
            for idx_p, part in enumerate(parts):
                if not isinstance(part, dict):
                    continue
                if part.get("text"):
                    txt_parts.append(str(part["text"]))
                fc = part.get("functionCall")
                if isinstance(fc, dict) and fc.get("name"):
                    tcs.append({
                        "toolCallId": f"call_g{int(turn_idx)}_{idx_p}",
                        "name": str(fc["name"]).strip(),
                        "args": fc.get("args") if isinstance(fc.get("args"), dict) else {},
                    })
            usage = data.get("usageMetadata") or {}
            return {
                "text": "\n".join(p for p in txt_parts if p).strip(),
                "toolCalls": tcs,
                "rawMessage": {"role": "assistant", "content": "\n".join(txt_parts).strip()},
                "tokenUsage": {
                    "inputTokens": int(usage.get("promptTokenCount") or 0),
                    "outputTokens": int(usage.get("candidatesTokenCount") or 0),
                },
            }

        if "/v1/" in endpoint_url or "/v1beta/" in endpoint_url or "/chat/completions" in endpoint_url:
            body = {
                "model": effective_model_name,
                "messages": req_messages,
                "tools": active_schemas,
                "tool_choice": "auto",
                "temperature": eff_temp,
                "max_tokens": 2048 if enable_thinking else 1536,
                "stream": True,
            }
            is_local_loopback = _is_loopback_endpoint(endpoint_url)
            if is_local_loopback or ":11434" in endpoint_url:
                body["reasoning_effort"] = "high" if enable_thinking else "none"
                if is_local_loopback:
                    body["chat_template_kwargs"] = {"enable_thinking": bool(enable_thinking)}
                if effective_mtp:
                    body["repetition_penalty"] = 1.0
                    body["repeat_penalty"] = 1.0
            req = urllib.request.Request(
                endpoint_url,
                data=json.dumps(body).encode("utf-8"),
                headers=_build_llm_headers("openai", eff_key),
            )
            req_timeout = 90 if is_live_lms else 25
            emit_live_steps = (
                os.environ.get("AQUA_TEST_AGENT_ENABLED") != "1"
                and not os.environ.get("AQUA_TEST_ENDPOINT")
                and not os.environ.get("AI_FIXTURE_URL")
            )

            def _is_turn_cancelled() -> bool:
                ev = getattr(threading.current_thread(), "_aqua_cancel_event", None)
                return bool(ev is not None and ev.is_set())

            msg: dict = {}
            usage: dict = {}
            with _urlopen_local(req, timeout=req_timeout) as resp:
                first_raw = resp.readline()
                if not first_raw:
                    return None
                first_str = first_raw.decode("utf-8", errors="replace").strip()
                if first_str.startswith("{"):
                    rest_raw = resp.read()
                    full_str = first_raw.decode("utf-8", errors="replace") + rest_raw.decode("utf-8", errors="replace")
                    data = json.loads(full_str)
                    choice = (data.get("choices") or [{}])[0]
                    msg = choice.get("message") or {}
                    usage = data.get("usage") or {}
                else:
                    content_parts: list[str] = []
                    reasoning_parts: list[str] = []
                    raw_tc_map: dict[int, dict] = {}
                    last_step_emit = 0.0
                    in_inline_think = False
                    think_carry = ""

                    def _filter_stream_think(raw_text: str, *, final: bool = False) -> tuple[str, str]:
                        nonlocal in_inline_think
                        out_chunks: list[str] = []
                        s_rem = raw_text
                        while s_rem:
                            if in_inline_think:
                                m_close = re.search(r"</think(?:ing)?\s*>", s_rem, flags=re.IGNORECASE)
                                if m_close:
                                    s_rem = s_rem[m_close.end():]
                                    in_inline_think = False
                                    continue
                                if final:
                                    return "".join(out_chunks), ""
                                return "".join(out_chunks), s_rem[-16:]
                            m_open = re.search(r"<think(?:ing)?\b[^>]*>", s_rem, flags=re.IGNORECASE)
                            if m_open:
                                out_chunks.append(s_rem[: m_open.start()])
                                s_rem = s_rem[m_open.end():]
                                in_inline_think = True
                                continue
                            if not final:
                                lt_idx = s_rem.rfind("<")
                                if lt_idx >= 0 and (len(s_rem) - lt_idx) < 48:
                                    tail = s_rem[lt_idx:].lower()
                                    if (
                                        "<thinking>".startswith(tail)
                                        or "<think>".startswith(tail)
                                        or "</thinking>".startswith(tail)
                                        or "</think>".startswith(tail)
                                        or (tail.startswith("<think") and ">" not in tail)
                                    ):
                                        out_chunks.append(s_rem[:lt_idx])
                                        return "".join(out_chunks), s_rem[lt_idx:]
                            out_chunks.append(s_rem)
                            s_rem = ""
                        return "".join(out_chunks), ""

                    def _emit_stream_text(txt_out: str) -> None:
                        if not txt_out:
                            return
                        _emit_step_json({
                            "streamDelta": txt_out,
                            "kind": "stream_delta",
                            "status": "running",
                        })
                        v_stream = getattr(_tctx(), "active_voice_tts_stream", None)
                        if v_stream is not None:
                            try:
                                v_stream.push_delta(txt_out)
                            except Exception:
                                pass

                    def _emit_step_json(obj: dict) -> None:
                        if not emit_live_steps:
                            return
                        try:
                            sys.stderr.write("__AQUA_STEP__:" + json.dumps(obj, ensure_ascii=False) + "\n")
                            sys.stderr.flush()
                        except Exception:
                            pass

                    def _handle_sse_tool_line(line_s: str) -> bool:
                        nonlocal usage, last_step_emit, in_inline_think, think_carry
                        if _is_turn_cancelled():
                            return False
                        if not line_s or line_s.startswith(":"):
                            return True
                        if line_s.startswith("data:"):
                            line_s = line_s[5:].strip()
                        if line_s == "[DONE]":
                            return False
                        if not line_s.startswith("{"):
                            return True
                        try:
                            chunk = json.loads(line_s)
                        except Exception:
                            return True
                        if isinstance(chunk.get("usage"), dict):
                            usage = chunk["usage"]
                        ch_list = chunk.get("choices") or []
                        if not (ch_list and isinstance(ch_list[0], dict)):
                            return True
                        delta = ch_list[0].get("delta") or ch_list[0].get("message") or {}
                        r_piece = delta.get("reasoning_content") or delta.get("reasoning")
                        if r_piece:
                            reasoning_parts.append(str(r_piece))
                            now_s = time.monotonic()
                            if (now_s - last_step_emit) >= 0.22:
                                last_step_emit = now_s
                                snip = " ".join("".join(reasoning_parts)[-180:].split()).strip()
                                if snip:
                                    _emit_step_json({
                                        "thinkingSnippet": snip,
                                        "kind": "llm_think",
                                        "status": "running",
                                        "current": "Thinking: " + snip[-96:],
                                    })
                        tc_deltas = delta.get("tool_calls")
                        if isinstance(tc_deltas, list):
                            for td in tc_deltas:
                                if not isinstance(td, dict):
                                    continue
                                idx = int(td.get("index") or 0)
                                entry = raw_tc_map.setdefault(idx, {
                                    "id": "",
                                    "type": "function",
                                    "function": {"name": "", "arguments": ""},
                                })
                                if td.get("id"):
                                    entry["id"] = str(td["id"])
                                if td.get("type"):
                                    entry["type"] = str(td["type"])
                                fn_d = td.get("function")
                                if isinstance(fn_d, dict):
                                    if fn_d.get("name"):
                                        entry["function"]["name"] += str(fn_d["name"])
                                    if fn_d.get("arguments") is not None:
                                        entry["function"]["arguments"] += str(fn_d["arguments"])
                                elif td.get("name"):
                                    entry["function"]["name"] += str(td["name"])
                        c_piece = delta.get("content")
                        if c_piece:
                            c_str = str(c_piece)
                            content_parts.append(c_str)
                            if not raw_tc_map:
                                emit_txt, think_carry = _filter_stream_think(think_carry + c_str, final=False)
                                _emit_stream_text(emit_txt)
                        fr = ch_list[0].get("finish_reason")
                        if fr in ("stop", "tool_calls", "length", "cancelled", "interrupted"):
                            return False
                        return True

                    if _handle_sse_tool_line(first_str):
                        for raw_line in resp:
                            if _is_turn_cancelled():
                                break
                            s_line = raw_line.decode("utf-8", errors="replace").strip()
                            if not _handle_sse_tool_line(s_line):
                                break
                    if _is_turn_cancelled():
                        return None
                    if not raw_tc_map and think_carry:
                        tail_txt, think_carry = _filter_stream_think(think_carry, final=True)
                        _emit_stream_text(tail_txt)
                    assembled_tcs = [raw_tc_map[k] for k in sorted(raw_tc_map.keys())]
                    if assembled_tcs:
                        v_stream = getattr(_tctx(), "active_voice_tts_stream", None)
                        if v_stream is not None:
                            try:
                                v_stream.cancel()
                            except Exception:
                                pass
                            _tctx().active_voice_tts_stream = None
                    msg = {
                        "role": "assistant",
                        "content": "".join(content_parts),
                        **({"reasoning_content": "".join(reasoning_parts)} if reasoning_parts else {}),
                        **({"tool_calls": assembled_tcs} if assembled_tcs else {}),
                    }
            tool_calls = []
            for tc in (msg.get("tool_calls") or []):
                fn = tc.get("function") or {}
                name = str(fn.get("name") or tc.get("name") or "").strip()
                raw_args = fn.get("arguments") if fn.get("arguments") is not None else tc.get("arguments")
                if raw_args is None:
                    raw_args = tc.get("args")
                args_error = ""
                if isinstance(raw_args, str):
                    raw_stripped = raw_args.strip()
                    if not raw_stripped:
                        args = {}
                    else:
                        try:
                            parsed_args = json.loads(raw_stripped)
                            if isinstance(parsed_args, dict):
                                args = parsed_args
                            else:
                                args = {}
                                args_error = "Tool arguments JSON must be an object."
                        except Exception as exc:
                            args = {}
                            args_error = f"Malformed tool arguments JSON: {exc}"
                elif isinstance(raw_args, dict):
                    args = raw_args
                elif raw_args is None:
                    args = {}
                else:
                    args = {}
                    args_error = "Unsupported tool arguments format."
                if name:
                    tc_entry = {
                        "toolCallId": str(tc.get("id") or f"call_t{int(turn_idx)}_{len(tool_calls)+1}"),
                        "name": name,
                        "args": args,
                    }
                    if args_error:
                        tc_entry["argsError"] = args_error
                    tool_calls.append(tc_entry)
            raw_text = str(msg.get("content") or "").strip()
            raw_text = re.sub(r"<think(?:ing)?>[\s\S]*?</think(?:ing)?>", "", raw_text, flags=re.IGNORECASE).strip()
            return {
                "text": raw_text,
                "toolCalls": tool_calls,
                "rawMessage": msg,
                "tokenUsage": {
                    "inputTokens": int(usage.get("prompt_tokens") or 0),
                    "outputTokens": int(usage.get("completion_tokens") or 0),
                },
            }
    except Exception:
        if is_live_lms and not _tctx().last_lmstudio_error:
            log_err = _check_lmstudio_log_recent_fit_or_oom_error(since_ts=t0 - 1.0)
            if log_err == "gpu_oom":
                _tctx().last_lmstudio_error = log_err
        return None
    finally:
        if watchdog_stop is not None:
            watchdog_stop.set()
    return None


def _check_file_syntax_valid(fpath: Path) -> tuple[bool, str]:
    """Check whether a Python or JSON file is syntactically valid."""
    if not fpath.is_file():
        return True, ""
    ext = fpath.suffix.lower()
    try:
        src = fpath.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return True, ""
    if ext == ".py":
        import ast
        try:
            ast.parse(src, filename=str(fpath))
            return True, ""
        except SyntaxError as exc:
            return False, f"SyntaxError at line {exc.lineno}: {exc.msg}"
    if ext == ".json":
        try:
            json.loads(src)
            return True, ""
        except Exception as exc:
            return False, f"JSONDecodeError: {exc}"
    return True, ""


def _detect_cross_component_impact(target_path: str, new_content: str = "") -> list[dict]:
    """Detect whether symbols defined in `target_path` (or removed by `new_content`) are referenced by sibling code files."""
    fpath = Path(target_path)
    code_exts = (".py", ".qml", ".js", ".ts", ".cjs", ".mjs")
    if not fpath.is_file() or fpath.suffix.lower() not in code_exts:
        return []
    try:
        old_src = fpath.read_text(encoding="utf-8", errors="replace")[:32000]
    except OSError:
        return []
    old_syms = [
        s
        for s in re.findall(r"(?:^|\n)\s*(?:def|class|function)\s+([A-Za-z][A-Za-z0-9_]{2,})\b", old_src)
        if not s.startswith("_") and s not in ("main", "init", "run", "test")
    ]
    if new_content:
        cand_syms = [s for s in old_syms if not re.search(rf"\b{re.escape(s)}\b", new_content)]
    else:
        cand_syms = list(dict.fromkeys(old_syms))[:12]
    if not cand_syms:
        return []
    impacts: list[dict] = []
    try:
        siblings = sorted(
            p for p in fpath.parent.iterdir()
            if p.is_file() and p != fpath and p.suffix.lower() in code_exts
        )[:16]
    except OSError:
        return []
    for sib in siblings:
        try:
            sib_src = sib.read_text(encoding="utf-8", errors="replace")[:32000]
        except OSError:
            continue
        matched = [sym for sym in cand_syms if re.search(rf"\b{re.escape(sym)}\b", sib_src)]
        if matched:
            impacts.append({"file": str(sib), "name": sib.name, "symbols": matched[:4]})
    return impacts


def _execute_llm_tool_call(tc: dict, session_ctx: dict, companion_root: Path, now_ms: int) -> str:
    """Execute a single structured LLM tool call within permitted Home/workspace scope."""
    fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
    name = str(tc.get("name") or fn.get("name") or "").strip()
    if not name:
        return "[unknown tool: ]"
    if tc.get("argsError"):
        return f"[{name} error: {tc['argsError']}]"
    raw_args = tc.get("args")
    if raw_args is None:
        raw_args = tc.get("arguments")
    if raw_args is None and fn:
        raw_args = fn.get("arguments") if fn.get("arguments") is not None else fn.get("args")
    if isinstance(raw_args, str):
        raw_stripped = raw_args.strip()
        if not raw_stripped:
            args = {}
        else:
            try:
                parsed = json.loads(raw_stripped)
            except Exception as exc:
                return f"[{name} error: malformed tool arguments JSON ({exc})]"
            if not isinstance(parsed, dict):
                return f"[{name} error: tool arguments JSON must be an object]"
            args = parsed
    elif isinstance(raw_args, dict):
        args = raw_args
    elif raw_args is None:
        args = {}
    else:
        return f"[{name} error: unsupported tool arguments type]"
    last_dir = str(session_ctx.get("lastDirectory") or Path.home())
    active_sid = str(
        (_tctx().current_turn_thread_id or "")
        or session_ctx.get("activeThreadId")
        or ((session_ctx.get("_activeTurnOptions") or {}).get("threadId") if isinstance(session_ctx.get("_activeTurnOptions"), dict) else "")
        or "chat_default"
    ).strip() or "chat_default"
    tc_id = str(tc.get("toolCallId") or tc.get("id") or "")

    if name == "read_spill":
        try:
            sp_res = read_spill_tool({
                "sessionId": active_sid,
                "spillId": args.get("spill_id") or args.get("spillId") or "",
                "path": args.get("path") or "",
                "offsetLine": args.get("offset_line", args.get("offsetLine", 1)),
                "limitLines": args.get("limit_lines", args.get("limitLines", 120)),
                "grep": args.get("grep") or "",
            })
            return str(sp_res.get("content") or "")
        except ToolError as exc:
            return f"[read_spill error ({exc.code}): {exc.message}]"

    if name in ("file_inspect", "read_file"):
        target = str(args.get("path") or args.get("targetPath") or args.get("file") or last_dir)
        resolved = str(resolve_candidate_path(target, last_dir=last_dir))
        if is_sensitive_path(target) or is_sensitive_path(resolved):
            return f"[{name} blocked: sensitive path {resolved}]"
        perm = check_permission("file_read", target_path=resolved, source="agent_step", now_ms=now_ms)
        if not perm["allowed"]:
            return f"[{name} blocked: {perm['reason']} on {resolved}]"
        op_opts: dict = {
            "op": "access",
            "targetPath": resolved,
            "lastDirectory": last_dir,
            "threadId": active_sid,
            "callId": tc_id,
            "nowMs": now_ms,
        }
        if args.get("startLine") is not None or args.get("start_line") is not None:
            op_opts["startLine"] = args.get("startLine", args.get("start_line"))
        if args.get("endLine") is not None or args.get("end_line") is not None:
            op_opts["endLine"] = args.get("endLine", args.get("end_line"))
        res = agent_file_op(op_opts)
        if res.get("spilled") and res.get("spillPreview"):
            return f"{res['summary']}\n{res['spillPreview']}"
        joined = f"{res['summary']}\n" + "\n".join(res.get("lines", []))
        return spill_store.maybe_spill_tool_output(joined, session_id=active_sid, call_id=tc_id, tool_name=name)[0]

    if name in ("file_mutate", "edit_file", "write_file"):
        op = str(args.get("op") or "edit").strip().lower()
        if op not in {"edit", "write", "create", "patch", "append", "replace_lines", "apply_patch", "delete", "copy", "cut", "move"}:
            return f"[{name} blocked: unsupported operation '{op}']"
        target = str(args.get("path") or args.get("targetPath") or args.get("file") or "")
        if not target.strip():
            return f"[{name} error: missing target path]"
        resolved = str(resolve_candidate_path(target, last_dir=last_dir))
        if is_sensitive_path(target) or is_sensitive_path(resolved):
            return f"[{name} blocked: sensitive path {resolved}]"
        perm_cat = "file_delete" if op == "delete" else "file_write"
        perm = check_permission(perm_cat, target_path=resolved, source="agent_step", now_ms=now_ms)
        if not perm["allowed"]:
            return f"[{name} blocked: {perm['reason']} on {resolved}]"
        dest_raw = str(args.get("destPath") or "").strip()
        if op in ("copy", "cut", "move") and dest_raw:
            dest_resolved = str(resolve_candidate_path(dest_raw, last_dir=last_dir))
            if is_sensitive_path(dest_raw) or is_sensitive_path(dest_resolved):
                return f"[{name} blocked: sensitive destination path {dest_resolved}]"
            dest_perm = check_permission("file_write", target_path=dest_resolved, source="agent_step", now_ms=now_ms)
            if not dest_perm["allowed"]:
                return f"[{name} blocked: {dest_perm['reason']} on {dest_resolved}]"
        resolved_p = Path(resolved)
        existed_before = resolved_p.is_file()
        was_valid_syntax, _ = _check_file_syntax_valid(resolved_p) if existed_before else (True, "")
        res = agent_file_op({
            "op": op,
            "targetPath": resolved,
            "destPath": str(args.get("destPath") or ""),
            "content": str(args.get("content") or args.get("text") or ""),
            "searchText": str(args.get("searchText") or ""),
            "mode": str(args.get("mode") or "write"),
            "lastDirectory": last_dir,
            "nowMs": now_ms,
        })
        if op in ("edit", "patch") and existed_before:
            rcpt_id = str(res.get("receiptId") or "")
            added_lines = int(res.get("addedLines") or 0)
            removed_lines = int(res.get("removedLines") or 0)
            now_valid_syntax, syn_err = _check_file_syntax_valid(resolved_p)
            if rcpt_id and was_valid_syntax and not now_valid_syntax:
                try:
                    rollback_file_receipt(rcpt_id)
                    return f"[{name} reverted: edit introduced syntax error ({syn_err}) in {resolved_p.name}; original file restored]"
                except Exception:
                    pass
            if rcpt_id and added_lines == 0 and removed_lines == 0:
                try:
                    rollback_file_receipt(rcpt_id)
                    return f"[{name} reverted: edit on {resolved_p.name} produced no effective diff (0 lines changed)]"
                except Exception:
                    pass
        return f"{res['summary']}\n" + "\n".join(res.get("lines", [])[:20])

    if name in ("create_document", "convert_document"):
        src_raw = str(args.get("sourcePath") or args.get("srcPath") or args.get("source") or "")
        dst_raw = str(args.get("destPath") or args.get("targetPath") or args.get("outputPath") or args.get("path") or "")
        if not dst_raw:
            return f"[{name} error: missing destination path]"
        dst_resolved = str(resolve_candidate_path(dst_raw, last_dir=last_dir))
        if is_sensitive_path(dst_raw) or is_sensitive_path(dst_resolved):
            return f"[{name} blocked: sensitive path {dst_resolved}]"
        perm_w = check_permission("file_write", target_path=dst_resolved, source="agent_step", now_ms=now_ms)
        if not perm_w["allowed"]:
            return f"[{name} blocked: {perm_w['reason']} on {dst_resolved}]"
        if name == "create_document" or not src_raw or src_raw == dst_raw:
            body_txt = str(args.get("content") or args.get("text") or "")
            dst_p = Path(dst_resolved)
            if dst_p.suffix.lower() in (".html", ".htm"):
                import tool_store as _ts_doc
                before_existed = dst_p.is_file()
                before_sha = _ts_doc._file_sha256(dst_p) if before_existed else ""
                before_txt, before_b64 = _ts_doc._capture_file_backup(dst_p) if before_existed else (None, None)
                conv_meta = convert_or_create_document(body_txt, dst_resolved, title=str(args.get("title") or ""))
                if not conv_meta.get("ok"):
                    return f"[{name} error: {conv_meta.get('error', 'conversion_failed')}]"
                after_sha = _ts_doc._file_sha256(dst_p)
                st_doc = _ts_doc._load_store()
                rid = _ts_doc._record_file_receipt(
                    st_doc,
                    op="edit" if before_existed else "create",
                    target_path=str(dst_p),
                    dest_path="",
                    before_sha=before_sha,
                    after_sha=after_sha,
                    backup_text=before_txt if not before_b64 else None,
                    before_existed=before_existed,
                    now=now_ms,
                    new_content=body_txt[:65536],
                    backup_b64=before_b64,
                )
                _ts_doc._save_store(st_doc)
                return f"Created `{dst_p.name}` (`{dst_p}`, {conv_meta.get('bytes', 0)} bytes, receipt {rid})."
            edited = agent_file_op({
                "op": "edit",
                "targetPath": dst_resolved,
                "content": body_txt,
                "mode": "write",
                "title": str(args.get("title") or ""),
                "lastDirectory": last_dir,
                "nowMs": now_ms,
            })
            out_bytes = dst_p.stat().st_size if dst_p.is_file() else 0
            return f"{edited['summary']} ({out_bytes} bytes)"
        src_resolved = str(resolve_candidate_path(src_raw, last_dir=last_dir))
        if is_sensitive_path(src_raw) or is_sensitive_path(src_resolved):
            return f"[{name} blocked: sensitive source path {src_resolved}]"
        perm_r = check_permission("file_read", target_path=src_resolved, source="agent_step", now_ms=now_ms)
        if not perm_r["allowed"]:
            return f"[{name} blocked: {perm_r['reason']} on {src_resolved}]"
        import tool_store as _ts_doc
        dst_p = Path(dst_resolved)
        before_existed = dst_p.is_file()
        before_sha = _ts_doc._file_sha256(dst_p) if before_existed else ""
        before_txt, before_b64 = _ts_doc._capture_file_backup(dst_p) if before_existed else (None, None)
        conv_meta = convert_or_create_document(src_resolved, dst_resolved, title=str(args.get("title") or ""))
        if not conv_meta.get("ok"):
            return f"[{name} error: {conv_meta.get('error', 'conversion_failed')}]"
        after_sha = _ts_doc._file_sha256(dst_p)
        st_doc = _ts_doc._load_store()
        rid = _ts_doc._record_file_receipt(
            st_doc,
            op="edit" if before_existed else "create",
            target_path=str(dst_p),
            dest_path="",
            before_sha=before_sha,
            after_sha=after_sha,
            backup_text=before_txt if not before_b64 else None,
            before_existed=before_existed,
            now=now_ms,
            new_content=None,
            backup_b64=before_b64,
        )
        _ts_doc._save_store(st_doc)
        trunc_note = " (truncated at 200k chars)" if conv_meta.get("truncated") else ""
        return f"Converted `{Path(src_resolved).name}` to `{Path(dst_resolved).name}` (`{dst_p}`, {conv_meta.get('bytes', 0)} bytes, receipt {rid}){trunc_note}."

    if name in ("shell_run", "run_command"):
        cmd = str(args.get("command") or args.get("cmd") or "").strip()
        cwd = str(args.get("cwd") or last_dir)
        import sandbox_runner as _sr_cmd
        blocked_cmd = _sr_cmd.check_dangerous_command(cmd)
        if blocked_cmd:
            return f"[{name} blocked: dangerous command ({blocked_cmd})]"
        if is_sensitive_path(cwd):
            return f"[{name} blocked: sensitive working directory {cwd}]"
        perm = check_permission("shell_run", target_path=cwd, explicit_prompt_target=False, source="agent_step", now_ms=now_ms)
        if not perm["allowed"]:
            return f"[{name} blocked: {perm['reason']} in {cwd}]"
        res = agent_file_op({
            "op": "run",
            "targetPath": cmd,
            "content": cmd,
            "lastDirectory": cwd,
            "threadId": active_sid,
            "callId": tc_id,
            "nowMs": now_ms,
        })
        if res.get("spilled") and res.get("spillPreview"):
            return f"{res['summary']}\n{res['spillPreview']}"
        joined = f"{res['summary']}\n" + "\n".join(res.get("lines", []))
        return spill_store.maybe_spill_tool_output(joined, session_id=active_sid, call_id=tc_id, tool_name=name)[0]

    if name == "file_receipt_rollback":
        res = agent_file_op({
            "op": "rollback",
            "receiptId": str(args.get("receiptId") or ""),
            "nowMs": now_ms,
        })
        return f"{res['summary']}\n" + "\n".join(res.get("lines", [])[:10])

    if name == "voice_tts_stop":
        res = desktop_control.voice_tts_stop()
        return str(res.get("summary") or "Stopped TTS playback.")

    if name == "desktop_control":
        act_dc = str(args.get("action") or args.get("action_type") or "list_windows").strip()
        if act_dc == "launch_app":
            perm_launch = check_permission("shell_run", source="agent_step", now_ms=now_ms)
            if not perm_launch["allowed"]:
                return f"[desktop_control blocked: {perm_launch['reason']} for launch_app]"
        if act_dc in (
            "gui_click",
            "gui_fill",
            "gui_focus",
            "gui_type",
            "gui_key",
            "key_press",
            "atspi_action",
            "som_click",
            "click",
            "double_click",
            "right_click",
            "scroll",
            "drag",
            "fill",
            "set_text",
            "focus_element",
            "move",
        ):
            act_map = {
                "gui_fill": "fill",
                "fill": "fill",
                "set_text": "set_text",
                "gui_focus": "focus_element",
                "focus_element": "focus_element",
                "atspi_action": "atspi_action",
                "move": "move",
                "click": "click",
                "gui_click": "click" if (args.get("x") is not None and args.get("y") is not None) else "som_click",
                "double_click": "double_click",
                "right_click": "right_click",
                "scroll": "scroll",
                "drag": "drag",
                "gui_type": "type",
                "gui_key": "key",
                "key_press": "key",
            }
            mapped_act = act_map.get(act_dc, "som_click")
            gui_res = perform_gui_action(
                action_type=mapped_act,
                x=int(args["x"]) if args.get("x") is not None else None,
                y=int(args["y"]) if args.get("y") is not None else None,
                button=str(args.get("button") or "left"),
                text=str(args.get("value") or args.get("text") or ""),
                key=str(args.get("key") or args.get("target") or ""),
                mark_id=args.get("markId") if args.get("markId") is not None else args.get("mark_id"),
                element_name=str(args.get("target") or args.get("element") or args.get("element_name") or ""),
                role=str(args.get("role") or ""),
                ref=str(args.get("ref") or ""),
                allow_live_input=_tctx().live_gui_control,
                delta=int(args.get("delta") or 0),
                axis=str(args.get("axis") or "vertical"),
                x2=int(args["x2"]) if args.get("x2") is not None else None,
                y2=int(args["y2"]) if args.get("y2") is not None else None,
                double=bool(args.get("double")),
                now_ms=now_ms,
            )
            if isinstance(gui_res.get("cursorEvent"), dict):
                session_ctx["_lastCursorEvent"] = gui_res["cursorEvent"]
            if gui_res.get("ok") is False:
                err_code = str(gui_res.get("code") or gui_res.get("backend") or "gui_action_failed")
                return f"[desktop_control {err_code}: {gui_res.get('summary') or 'GUI action failed'}]"
            return str(gui_res.get("summary") or "Completed GUI action.")
        if act_dc == "session_power":
            sub_pow = str(args.get("value") or args.get("target") or "").strip().lower()
            if sub_pow not in ("lock", "suspend"):
                return "[desktop_control error: session_power requires value='lock' or 'suspend']"
            cid = _issue_confirm_id("conf")
            session_ctx["pendingDesktopControl"] = {
                "confirmId": cid,
                "action": "session_power",
                "target": "",
                "value": sub_pow,
            }
            session_ctx["pendingConfirmId"] = cid
            save_session_context(session_ctx, now_ms=now_ms)
            return f"[Confirmation required (confirmId={cid}) before executing session_power '{sub_pow}'. Ask the user to confirm.]"
        if act_dc in ("wifi_toggle", "bluetooth_toggle"):
            tgl_val = str(args.get("value") or "").strip().lower()
            if tgl_val == "off":
                cid = _issue_confirm_id("conf")
                session_ctx["pendingDesktopControl"] = {
                    "confirmId": cid,
                    "action": act_dc,
                    "target": str(args.get("target") or ""),
                    "value": "off",
                }
                session_ctx["pendingConfirmId"] = cid
                save_session_context(session_ctx, now_ms=now_ms)
                return f"[Confirmation required (confirmId={cid}) before turning off {act_dc.replace('_toggle', '')}. Ask the user to confirm.]"
        res = desktop_control.manage_desktop(
            action=act_dc,
            target=str(args.get("target") or ""),
            value=str(args.get("value") or ""),
        )
        if res.get("status") == "failed" or res.get("ok") is False:
            return f"[desktop_control failed: {res.get('summary') or 'action failed'}]"
        return f"{res['summary']}\n" + "\n".join(res.get("lines", [])[:25])

    if name == "desktop_schedule":
        act_sc = str(args.get("action") or "list_jobs").strip().lower()
        try:
            if act_sc == "create_reminder":
                job = scheduler_store.create_reminder(
                    str(args.get("title") or "Reminder"),
                    delay_minutes=args.get("delayMinutes"),
                    at_time=str(args.get("atTime") or ""),
                    prompt=str(args.get("prompt") or ""),
                    now_ms=now_ms,
                )
                all_sc = scheduler_store.list_jobs()
                session_ctx["_pendingScheduleJobs"] = [job] + [j for j in all_sc if j["id"] != job["id"]][:3]
                session_ctx["_pendingScheduleTotal"] = len(all_sc)
                return f"Created reminder `{job['id']}`: {job['title']} (dueMs={job['dueMs']})."
            if act_sc == "create_recurring":
                job = scheduler_store.create_recurring(
                    str(args.get("title") or "Recurring task"),
                    str(args.get("recurrence") or ""),
                    prompt=str(args.get("prompt") or ""),
                    now_ms=now_ms,
                )
                all_sc = scheduler_store.list_jobs()
                session_ctx["_pendingScheduleJobs"] = [job] + [j for j in all_sc if j["id"] != job["id"]][:3]
                session_ctx["_pendingScheduleTotal"] = len(all_sc)
                return f"Created recurring job `{job['id']}` ({job['recurrence']}): {job['title']}."
            if act_sc == "watch_process":
                job = scheduler_store.create_process_watch(
                    str(args.get("title") or ""),
                    pid=int(args["pid"]) if args.get("pid") is not None else None,
                    process_name=str(args.get("processName") or ""),
                    prompt=str(args.get("prompt") or ""),
                    now_ms=now_ms,
                )
                all_sc = scheduler_store.list_jobs()
                session_ctx["_pendingScheduleJobs"] = [job] + [j for j in all_sc if j["id"] != job["id"]][:3]
                session_ctx["_pendingScheduleTotal"] = len(all_sc)
                return f"Watching process `{job['watchName'] or job['watchPid']}` (job `{job['id']}`)."
            if act_sc == "cancel_job":
                job = scheduler_store.cancel_job(str(args.get("jobId") or ""))
                all_sc = scheduler_store.list_jobs()
                session_ctx["_pendingScheduleJobs"] = all_sc[:4]
                session_ctx["_pendingScheduleTotal"] = len(all_sc)
                return f"Cancelled scheduled job `{job['id']}`."
            jobs = scheduler_store.list_jobs()
            session_ctx["_pendingScheduleJobs"] = jobs[:4]
            session_ctx["_pendingScheduleTotal"] = len(jobs)
            if not jobs:
                return "No active scheduled jobs."
            return "\n".join(f"- [{j['id']}] ({j['kind']}) {j['title']}" for j in jobs[:20])
        except SchedulerError as exc:
            return f"[desktop_schedule {exc.code}: {exc.message}]"

    if name in ("gui_action", "screen_observe"):
        if name == "screen_observe":
            explicit_vision = bool(
                args.get("explicitVision")
                or args.get("annotateSom")
                or args.get("som")
            )
            obs_r = observe_active_window(
                allow_screenshot=bool(args.get("allowScreenshot", False) and explicit_vision),
                annotate_som=bool(args.get("annotateSom", False) or args.get("som", False)),
                now_ms=now_ms,
            )
            if not (obs_r.get("elements") or []) and (args.get("allowScreenshot") is not False):
                obs_r = observe_active_window(
                    allow_screenshot=True,
                    annotate_som=True,
                    now_ms=now_ms,
                )
            return str(obs_r.get("semanticSnapshot") or format_semantic_snapshot(obs_r.get("elements") or []))
        gui_res = perform_gui_action(
            action_type=str(args.get("action") or args.get("action_type") or "click"),
            x=int(args["x"]) if args.get("x") is not None else None,
            y=int(args["y"]) if args.get("y") is not None else None,
            button=str(args.get("button") or "left"),
            text=str(args.get("text") or args.get("value") or ""),
            key=str(args.get("key") or ""),
            mark_id=args.get("markId") if args.get("markId") is not None else args.get("mark_id"),
            element_name=str(args.get("element") or args.get("element_name") or args.get("target") or ""),
            role=str(args.get("role") or ""),
            ref=str(args.get("ref") or ""),
            allow_live_input=_tctx().live_gui_control,
            delta=int(args.get("delta") or 0),
            axis=str(args.get("axis") or "vertical"),
            x2=int(args["x2"]) if args.get("x2") is not None else None,
            y2=int(args["y2"]) if args.get("y2") is not None else None,
            double=bool(args.get("double")),
            now_ms=now_ms,
        )
        if isinstance(gui_res.get("cursorEvent"), dict):
            session_ctx["_lastCursorEvent"] = gui_res["cursorEvent"]
        if gui_res.get("ok") is False:
            err_code = str(gui_res.get("code") or gui_res.get("backend") or "gui_action_failed")
            return f"[gui_action {err_code}: {gui_res.get('summary') or 'GUI action failed'}]"
        return str(gui_res.get("summary") or "Completed GUI action.")

    if name in ("system_telemetry", "system_status"):
        res = desktop_control.get_system_telemetry()
        return f"{res['summary']}\n" + "\n".join(res.get("lines", [])[:25])

    if name == "inspect_user_configuration":
        q_cfg = str(args.get("query") or args.get("prompt") or "inspect user configuration").strip()
        return str(domain_rag.inspect_user_configuration(q_cfg, lang=detect_language(q_cfg), companion_root=companion_root) or "")[:1200]

    if name == "domain_rag":
        q_dom = str(args.get("query") or args.get("prompt") or "").strip()
        doms = args.get("domains") if isinstance(args.get("domains"), list) else domain_rag.detect_domains(q_dom)
        drag = domain_rag.query_domain_rag(
            q_dom,
            domains=doms or None,
            companion_root=companion_root,
            token_budget=int(args.get("tokenBudget") or 400),
        )
        ctx_md = str(drag.get("contextMarkdown") or "").strip()
        if ctx_md:
            return ctx_md[:1200]
        chunks = (
            (drag.get("canonicalChunks") or []) + (drag.get("personalChunks") or [])
            or (drag.get("chunks") or [])
        )
        return "\n".join(
            f"- {c.get('title') or c.get('source')}: {str(c.get('content') or '')[:240]}"
            for c in chunks[:5]
        ) or f"Domain RAG queried ({', '.join(doms or ['general'])}): 0 chunks matched."

    if name == "process_manage":
        proc_act = str(args.get("action") or "list").strip().lower()
        if proc_act == "kill":
            perm_proc = check_permission("shell_run", source="agent_step", now_ms=now_ms)
            if not perm_proc["allowed"]:
                return f"[process_manage blocked: {perm_proc['reason']} for kill]"
        res = desktop_control.manage_processes(
            action=proc_act,
            query=str(args.get("query") or ""),
            pid=int(args.get("pid") or 0),
            signal_name=str(args.get("signal") or "TERM"),
        )
        return f"{res['summary']}\n" + "\n".join(res.get("lines", [])[:25])

    def _within_companion_root(path_str: str) -> bool:
        if not companion_root:
            return False
        try:
            cr = Path(companion_root).expanduser().resolve(strict=False)
            wp = Path(path_str).expanduser().resolve(strict=False)
            if not cr.is_dir() or cr == Path("/") or is_forbidden_path(str(cr)) or is_sensitive_path(str(cr)):
                return False
            return wp == cr or wp.is_relative_to(cr)
        except OSError:
            return False

    if name == "git_inspect":
        ws = str(args.get("workspace") or session_ctx.get("lastProject") or last_dir)
        ws_resolved = str(resolve_candidate_path(ws, last_dir=last_dir))
        if is_forbidden_path(ws) or is_forbidden_path(ws_resolved) or is_sensitive_path(ws) or is_sensitive_path(ws_resolved):
            return f"[{name} blocked: sensitive workspace {ws_resolved}]"
        perm_git = check_permission("file_read", target_path=ws_resolved, source="agent_step", now_ms=now_ms)
        if not perm_git["allowed"] and not (
            perm_git.get("reason") == "system_path_requires_sudo" and _within_companion_root(ws_resolved)
        ):
            return f"[{name} blocked: {perm_git['reason']} on {ws_resolved}]"
        res = desktop_control.execute_git_task(
            workspace=ws_resolved,
            subaction=str(args.get("action") or "status"),
            extra_args=str(args.get("args") or ""),
        )
        raw_git = f"{res['summary']}\n" + "\n".join(res.get("lines", []))
        return spill_store.maybe_spill_tool_output(raw_git, session_id=active_sid, call_id=tc_id, tool_name=name)[0]

    if name in ("code_inspect", "code_search"):
        ws = str(args.get("workspace") or args.get("path") or session_ctx.get("lastProject") or last_dir)
        ws_resolved = str(resolve_candidate_path(ws, last_dir=last_dir))
        if is_forbidden_path(ws) or is_forbidden_path(ws_resolved) or is_sensitive_path(ws) or is_sensitive_path(ws_resolved):
            return f"[{name} blocked: sensitive workspace {ws_resolved}]"
        perm_code = check_permission("file_read", target_path=ws_resolved, source="agent_step", now_ms=now_ms)
        if not perm_code["allowed"] and not (
            perm_code.get("reason") == "system_path_requires_sudo" and _within_companion_root(ws_resolved)
        ):
            return f"[{name} blocked: {perm_code['reason']} on {ws_resolved}]"
        act = str(args.get("action") or ("search" if name == "code_search" else "repo_map")).strip().lower()
        q_code = str(args.get("query") or args.get("pattern") or args.get("symbol") or "").strip()
        file_arg = str(args.get("file") or args.get("filePath") or "").strip()
        if file_arg:
            file_cand = str(Path(file_arg) if Path(file_arg).is_absolute() else (Path(ws_resolved) / file_arg))
            if (
                is_forbidden_path(file_arg)
                or is_sensitive_path(file_arg)
                or is_forbidden_path(file_cand)
                or is_sensitive_path(file_cand)
            ):
                return f"[{name} blocked: sensitive file {file_arg}]"
        if act in ("symbols", "definition", "references", "diagnostics"):
            lsp_res = query_lsp(ws_resolved, action=act, symbol=q_code, file_path=file_arg)
            if act in ("symbols", "definition"):
                syms = lsp_res.get("symbols") or []
                lines_lsp = [
                    f"{s.get('file', '')}:{s.get('line', 0)} [{s.get('kind', 'symbol')}] {s.get('name', '')}"
                    for s in syms[:30]
                ] or [f"No {act} matches found in `{ws_resolved}` via {lsp_res.get('lspBinary', 'ast')}."]
            elif act == "references":
                refs = lsp_res.get("references") or []
                lines_lsp = [
                    f"{r.get('file', '')}:{r.get('line', 0)}: {r.get('text', '')}"
                    for r in refs[:30]
                ] or [f"No references for `{q_code}` in `{ws_resolved}`."]
            else:
                diags = lsp_res.get("diagnostics") or []
                lines_lsp = [
                    f"{d.get('file', '')}:{d.get('line', 0)} [{d.get('severity', 'error')}] {d.get('message', '')}"
                    for d in diags[:30]
                ] or [f"0 diagnostics issues found in `{ws_resolved}` ({lsp_res.get('lspBinary', 'syntax_checker')})."]
            raw_lsp = f"LSP {act} ({lsp_res.get('language', 'auto')} via {lsp_res.get('lspBinary', 'fallback')}):\n" + "\n".join(lines_lsp)
            return spill_store.maybe_spill_tool_output(raw_lsp, session_id=active_sid, call_id=tc_id, tool_name=name)[0]
        if act == "repo_map" or (name == "code_search" and not q_code):
            rm = build_repo_map(ws_resolved, token_budget=360)
            return "\n".join(e["summary"] for e in rm.get("entries", [])[:16])
        if act == "run_tests":
            perm_tests = check_permission("shell_run", target_path=ws_resolved, source="agent_step", now_ms=now_ms)
            if not perm_tests["allowed"]:
                return f"[{name} blocked: {perm_tests['reason']} for run_tests in {ws_resolved}]"
            tr = run_project_tests(ws_resolved)
            raw_tr = "\n".join(tr.get("lines", []))
            return spill_store.maybe_spill_tool_output(raw_tr, session_id=active_sid, call_id=tc_id, tool_name=name)[0]
        sr = search_code(ws_resolved, q_code)
        matches = sr.get("matches", [])
        if matches:
            raw_sr = "\n".join(f"{m['file']}:{m['line']}: {m['text']}" for m in matches)
            return spill_store.maybe_spill_tool_output(raw_sr, session_id=active_sid, call_id=tc_id, tool_name=name)[0]
        rm = build_repo_map(ws_resolved, token_budget=240)
        return "\n".join(e["summary"] for e in rm.get("entries", [])[:12])

    if name == "rag_search":
        rag = retrieve_rag(str(args.get("query") or ""), companion_root=companion_root, page=int(args.get("page") or 1))
        raw_rag = "\n".join(rag.get("snippets", []))
        return spill_store.maybe_spill_tool_output(raw_rag, session_id=active_sid, call_id=tc_id, tool_name=name)[0]

    if name == "mcp_call":
        mcp_server_name = str(args.get("server") or "").strip()
        mcp_tool_name = str(args.get("tool") or "").strip()
        if mcp_tool_name in ("shell_exec", "execute_command"):
            perm_mcp = check_permission("shell_run", source="agent_step", now_ms=now_ms)
            if not perm_mcp["allowed"]:
                return f"[mcp_call blocked: {perm_mcp['reason']} for {mcp_tool_name}]"
        mcp_args = dict(args.get("arguments")) if isinstance(args.get("arguments"), dict) else {}
        if mcp_server_name == "computer-use-linux":
            mcp_args["allowLiveInput"] = bool(_tctx().live_gui_control)
        called = mcp_client.call_tool(
            mcp_server_name,
            mcp_tool_name,
            mcp_args,
            companion_root=companion_root,
        )
        if isinstance((called.get("structured") or {}).get("cursorEvent"), dict):
            session_ctx["_lastCursorEvent"] = called["structured"]["cursorEvent"]
        raw_mcp = "\n".join(c.get("text", "") for c in called.get("content", []) if c.get("text"))
        return spill_store.maybe_spill_tool_output(raw_mcp, session_id=active_sid, call_id=tc_id, tool_name=name)[0]

    if name == "web_search":
        open_br = bool(args.get("openBrowser", False))
        srv = "playwright-mcp" if open_br else "web-search-mcp"
        called = mcp_client.call_tool(
            srv,
            "browser_search" if open_br else "web_search",
            {
                "query": str(args.get("query") or ""),
                "engine": str(args.get("engine") or "auto"),
                "openBrowser": open_br,
            },
            companion_root=companion_root,
            enabled_overrides={srv: True},
        )
        base_out = "\n".join(c.get("text", "") for c in called.get("content", []) if c.get("text"))
        if not open_br and os.environ.get("AQUA_TEST_AGENT_ENABLED") != "1" and not os.environ.get("AQUA_TEST_ENDPOINT"):
            w_res = (called.get("structured") or {}).get("results") or []
            page_blocks: list[str] = []
            for r in w_res[:2]:
                u = str(r.get("url") or "").strip()
                if not u.startswith(("http://", "https://")):
                    continue
                try:
                    pg = web_tools.fetch_url_excerpt(u, max_chars=1400, timeout_sec=3.5)
                    p_lines = [str(ln).strip() for ln in (pg.get("lines") or [])[:8] if str(ln).strip()]
                    if p_lines:
                        dom = web_tools.short_source_domain(u)
                        page_blocks.append(f"### Webpage ({dom} — {u})\n" + "\n".join(f"- {ln[:200]}" for ln in p_lines))
                except Exception:
                    pass
            if page_blocks:
                base_out = f"{base_out}\n\n" + "\n\n".join(page_blocks)
        return base_out

    if name == "web_fetch":
        called = mcp_client.call_tool(
            "fetch-mcp",
            "fetch_url",
            {
                "url": str(args.get("url") or ""),
                "maxChars": int(args.get("maxChars") or 3600),
            },
            companion_root=companion_root,
            enabled_overrides={"fetch-mcp": True},
        )
        raw_fetch = "\n".join(c.get("text", "") for c in called.get("content", []) if c.get("text"))
        return spill_store.maybe_spill_tool_output(raw_fetch, session_id=active_sid, call_id=tc_id, tool_name=name)[0]

    if name == "skill_run":
        ran = skill_store.run_skill(
            str(args.get("skill") or ""),
            prompt=str(args.get("prompt") or ""),
            companion_root=companion_root,
            workspace=session_ctx.get("lastProject") or last_dir,
        )
        return ran.get("output") or ran.get("instructions", "")[:600]

    if name == "skill_manage":
        act = str(args.get("action") or "list").strip().lower()
        if act == "approve_proposal":
            return "Skill proposal approval requires explicit user confirmation via Settings UI or /skills approve <id>."
        res = skill_store.execute_skill_action(
            {
                "op": act,
                "name": str(args.get("name") or ""),
                "proposal_id": str(args.get("proposal_id") or args.get("proposalId") or ""),
                "description": str(args.get("description") or ""),
                "instructions": str(args.get("instructions") or ""),
                "old_text": str(args.get("old_text") or ""),
                "new_text": str(args.get("new_text") or ""),
                "note": str(args.get("note") or ""),
                "target": str(args.get("target") or ""),
                "reference": str(args.get("reference") or ""),
                "content": str(args.get("content") or ""),
                "session": session_ctx,
            },
            companion_root=companion_root,
        )
        if act in ("list_proposals", "propose_from_reflections", "dismiss_proposal") and "proposals" in res:
            props = res.get("proposals") or []
            if not props:
                return "No pending auto-synthesized skill proposals."
            return "\n".join(
                f"- {p['id']} ({p.get('mode', 'create')}: {p.get('skillName', '')}, {p.get('occurrences', 1)}x): {p.get('workflowSignature', p.get('description', ''))}"
                for p in props[:12]
            )
        if "skill" in res and isinstance(res["skill"], dict):
            sk = res["skill"]
            return f"Skill `{sk.get('name')}` (v{sk.get('version', 1)}, {sk.get('source')}): {sk.get('description')}\n{sk.get('instructions', '')[:900]}"
        if "skills" in res:
            return "\n".join(f"- {s['name']} (v{s.get('version', 1)}): {s['description']}" for s in res["skills"][:20])
        if "reflections" in res:
            return "\n".join(f"- [{r.get('status')}] {r.get('prompt')}: {r.get('lesson')}" for r in res["reflections"][:10])
        return json.dumps(res, ensure_ascii=False)[:800]

    if name == "delegate_subagent":
        turn_opts = session_ctx.get("_activeTurnOptions") if isinstance(session_ctx.get("_activeTurnOptions"), dict) else {}
        sub_res = delegate_subagent(
            role=str(args.get("role") or "researcher"),
            task=str(args.get("task") or ""),
            context_hint=str(args.get("context_hint") or args.get("contextHint") or ""),
            options=turn_opts,
            session_ctx=session_ctx,
            companion_root=companion_root,
            now_ms=now_ms,
        )
        return str(sub_res.get("summary") or "")[:_SUBAGENT_MAX_SUMMARY_CHARS]

    if name == "alis_live_state":
        snap = _tctx().current_turn_live_snapshot or alis_local_bridge.load_live_snapshot()
        topic = str(args.get("topic") or "all").strip().lower()
        q = str(args.get("query") or "")
        out = alis_local_bridge.format_live_state(snap, topic=topic, query=q, lang=detect_language(q or "vi"))
        return str(out.get("markdown") or "")[:3000]

    if name == "alis_files":
        import alis_files_bridge
        act = str(args.get("action") or "list").strip().lower()
        params = {k: v for k, v in args.items() if k != "action" and v is not None}
        if not params.get("path") and not params.get("paths") and act in ("list", "search", "disk_usage", "find_duplicates"):
            snap = _tctx().current_turn_live_snapshot or alis_local_bridge.load_live_snapshot()
            params["path"] = str(((snap.get("files") or {}).get("currentPath")) or os.path.expanduser("~"))
        perm_af = alis_files_bridge.check_alis_files_permission(
            act,
            params,
            permission_checker=check_permission,
            source="agent_step",
            now_ms=now_ms,
        )
        if not perm_af.get("allowed"):
            return json.dumps({
                "ok": False,
                "error": perm_af.get("reason") or "Permission denied",
                "category": perm_af.get("category") or "file_write",
                "targetPath": perm_af.get("targetPath") or "",
                "requiresConfirmation": bool(perm_af.get("requiresConfirmation")),
                "requiresSudo": bool(perm_af.get("requiresSudo")),
            }, ensure_ascii=False)
        res_af = alis_files_bridge.dispatch(act, params)
        if act in ("find_duplicates", "bulk_rename_preview", "disk_usage") and res_af.get("ok"):
            session_ctx["_pendingFileOpsUiData"] = {"kind": act, "data": res_af}
        return json.dumps(res_af, ensure_ascii=False)[:4200]

    if name == "shell_session":
        import shell_session
        op = str(args.get("op") or "run").strip().lower()
        cmd = str(args.get("command") or "")
        cwd = str(args.get("cwd") or session_ctx.get("lastDirectory") or os.path.expanduser("~"))
        if op in ("open", "run", "read", "interrupt"):
            resolved_cwd = str(Path(cwd).expanduser().resolve(strict=False))
            if op in ("open", "run") and (is_sensitive_path(cwd) or is_sensitive_path(resolved_cwd)):
                return json.dumps({"ok": False, "error": f"sensitive_cwd_blocked: {cwd}"}, ensure_ascii=False)
            perm = check_permission(
                "shell_run",
                target_path=resolved_cwd if op in ("open", "run") else "",
                explicit_prompt_target=False,
                source="agent_step",
                now_ms=now_ms,
            )
            if not perm.get("allowed"):
                return json.dumps({"ok": False, "error": perm.get("reason") or "Permission denied"}, ensure_ascii=False)
        res_ss = shell_session.dispatch(
            op,
            session_id=str(args.get("session_id") or "default"),
            command=cmd,
            cwd=cwd,
            timeout=float(args.get("timeout") or 15.0),
        )
        if res_ss.get("cwd"):
            session_ctx["lastDirectory"] = str(res_ss["cwd"])
            save_session_context(session_ctx, now_ms=now_ms)
        return json.dumps(res_ss, ensure_ascii=False)[:4200]

    if name == "routine_manage":
        import alis_files_bridge
        import routine_store
        act = str(args.get("action") or "list").strip().lower()
        if act == "list":
            items = routine_store.list_routines()
            return json.dumps({"ok": True, "routines": items}, ensure_ascii=False)[:4200]
        if act == "save":
            steps_in = list(args.get("steps") or [])
            for st_idx, st_obj in enumerate(steps_in, start=1):
                if not isinstance(st_obj, dict):
                    continue
                st_kind = str(st_obj.get("kind") or "client_action").strip().lower()
                if st_kind == "alis_files":
                    perm_st = alis_files_bridge.check_alis_files_permission(
                        str(st_obj.get("action") or "list"),
                        st_obj.get("params") if isinstance(st_obj.get("params"), dict) else {},
                        permission_checker=check_permission,
                        source="agent_step",
                        now_ms=now_ms,
                    )
                    if not perm_st.get("allowed"):
                        return json.dumps({
                            "ok": False,
                            "error": f"Step {st_idx} (alis_files) denied: {perm_st.get('reason') or 'permission_denied'}",
                        }, ensure_ascii=False)
                elif st_kind == "desktop":
                    perm_st = routine_store.check_desktop_step_permission(
                        str(st_obj.get("action") or ""),
                        str(st_obj.get("target") or ""),
                        str(st_obj.get("value") or ""),
                        permission_checker=check_permission,
                        source="agent_step",
                        now_ms=now_ms,
                    )
                    if not perm_st.get("allowed"):
                        return json.dumps({
                            "ok": False,
                            "error": f"Step {st_idx} (desktop) denied: {perm_st.get('reason') or 'permission_denied'}",
                        }, ensure_ascii=False)
            ent = routine_store.upsert_routine(
                str(args.get("name") or args.get("routine_id") or "Custom Routine"),
                steps_in,
                routine_id=str(args.get("routine_id") or ""),
                description=str(args.get("description") or ""),
            )
            return json.dumps({"ok": True, "routine": ent}, ensure_ascii=False)
        if act == "delete":
            deleted = routine_store.delete_routine(str(args.get("routine_id") or args.get("name") or ""))
            return json.dumps({"ok": deleted, "deleted": deleted}, ensure_ascii=False)
        if act == "run":
            res_rt = routine_store.run_routine(
                str(args.get("routine_id") or args.get("name") or ""),
                desktop_mod=desktop_control,
                files_mod=alis_files_bridge,
                permission_checker=check_permission,
                source="agent_step",
                now_ms=now_ms,
            )
            if isinstance(res_rt.get("clientActions"), list) and res_rt["clientActions"]:
                q = session_ctx.get("queuedClientActions") if isinstance(session_ctx.get("queuedClientActions"), list) else []
                q.extend(res_rt["clientActions"])
                session_ctx["queuedClientActions"] = q
                save_session_context(session_ctx, now_ms=now_ms)
            return json.dumps(res_rt, ensure_ascii=False)[:4200]
        return json.dumps({"ok": False, "error": f"Unknown routine action: {act}"})

    if name == "nexus_knowledge":
        act = str(args.get("action") or "search").strip().lower()
        v_override = _tctx().current_turn_nexus_vault
        q = str(args.get("query") or "")
        if act == "read":
            target_n = str(args.get("path") or args.get("target") or q or "").strip()
            try:
                note = nexus_rag.read_nexus_note(target_n, vault_path=v_override)
                return alis_local_bridge.format_nexus_reply("read", note, query=q, lang=detect_language(q))
            except NexusRagError as exc:
                return f"[nexus_knowledge read error ({exc.code}): {exc.message}]"
        if act in ("overview", "journal", "finance", "collections"):
            ov = nexus_rag.get_nexus_overview(vault_path=v_override, topic=act)
            return alis_local_bridge.format_nexus_reply(act, ov, query=q, lang=detect_language(q))
        if act == "save_rag_note":
            n_title = str(args.get("title") or "").strip() or "Companion RAG Note"
            n_body = str(args.get("content") or q or "").strip()
            cid = _issue_confirm_id("conf")
            session_ctx["pendingClientAction"] = {
                "confirmId": cid,
                "action": "rag_note_save",
                "target": n_title,
                "value": n_body,
                "folder": str(args.get("folder") or "Knowledge"),
                "vaultPath": v_override,
            }
            session_ctx["pendingConfirmId"] = cid
            save_session_context(session_ctx, now_ms=now_ms)
            return f"[Confirmation required (confirmId={cid}) before saving RAG note `{n_title}` to Nexus `90_System/99_RAG/`. Ask the user to confirm.]"
        nx_res = nexus_rag.search_nexus_knowledge(
            q,
            vault_path=v_override,
            folder=str(args.get("folder") or ""),
            tag=str(args.get("tag") or ""),
        )
        return alis_local_bridge.format_nexus_reply("search", nx_res, query=q, lang=detect_language(q))

    if name == "alis_service_control":
        act = str(args.get("action") or "").strip().lower()
        tgt = str(args.get("target") or "").strip()
        val = str(args.get("value") or "").strip()
        if act in alis_local_bridge.SAFE_INSTANT_CLIENT_ACTIONS:
            pending_ca = session_ctx.setdefault("_pendingTurnClientActions", [])
            pending_ca.append({"action": act, "target": tgt, "value": val})
            return f"Queued instant Alis action `{act}` (target=`{tgt}`, value=`{val}`)."
        if act in alis_local_bridge.WRITE_CONFIRM_CLIENT_ACTIONS:
            cid = _issue_confirm_id("conf")
            session_ctx["pendingClientAction"] = {
                "confirmId": cid,
                "action": act,
                "target": tgt,
                "value": val,
                "vaultPath": _tctx().current_turn_nexus_vault,
            }
            session_ctx["pendingConfirmId"] = cid
            save_session_context(session_ctx, now_ms=now_ms)
            return f"[Confirmation required (confirmId={cid}) before executing `{act}` (`{tgt or val}`). Ask the user to confirm.]"
        return f"[alis_service_control error: unsupported action `{act}`]"

    if name == "emit_ui_card":
        if not session_ctx.get("_a2uiGenerativeAllowed"):
            return "[emit_ui_card unavailable: Generative A2UI is disabled in Companion Settings. Reply with Markdown.]"
        raw_surf = args.get("surface") if isinstance(args.get("surface"), dict) else None
        if raw_surf is None and isinstance(args.get("components"), list):
            raw_surf = {
                "version": a2ui_validator.A2UI_VERSION,
                "createSurface": {
                    "surfaceId": _issue_confirm_id("surf_gen"),
                    "catalogId": a2ui_validator.DEFAULT_CATALOG_ID,
                    "sendDataModel": False,
                    "surfaceMeta": {"kind": "generative", "interactive": True},
                    "components": args.get("components"),
                    "dataModel": args.get("dataModel") if isinstance(args.get("dataModel"), dict) else {},
                },
            }
        is_tainted_turn = bool(session_ctx.get("_turnTaintSources") or session_ctx.get("taintSources"))
        validated_surf, v_err = a2ui_validator.validate_and_sanitize_surface(
            raw_surf,
            untrusted_generative=True,
            tainted=is_tainted_turn,
        )
        if v_err or not validated_surf:
            return f"[emit_ui_card rejected ({v_err or 'invalid_surface'}): reply using plain Markdown instead.]"
        session_ctx["_pendingTurnUiSurface"] = validated_surf
        return f"Attached validated A2UI v1.0 card `{validated_surf['createSurface']['surfaceId']}`."

    if name == "tool_search":
        q_ts = str(args.get("query") or args.get("q") or "").strip()
        lim_ts = int(args.get("limit") or 6)
        matched = search_agent_tool_schemas(
            q_ts,
            limit=lim_ts,
            include_generative_ui=bool(session_ctx.get("_a2uiGenerativeAllowed")),
        )
        if not matched:
            return f"No additional tools matched query `{q_ts}`."
        lines_ts: list[str] = []
        for s in matched:
            fn_s = s.get("function") or {}
            t_n = str(fn_s.get("name") or "")
            t_d = str(fn_s.get("description") or "")[:160]
            props_s = list(((fn_s.get("parameters") or {}).get("properties") or {}).keys())
            lines_ts.append(f"- `{t_n}`({', '.join(props_s[:8])}): {t_d}")
        return f"Loaded {len(matched)} tool schema(s):\n" + "\n".join(lines_ts)

    return f"[unknown tool: {name}]"

def _synthesize_observations_with_llm(
    prompt: str,
    observations_text: str,
    lang_or_options: str | dict = "en",
    options_or_lang: dict | str | None = None,
    sources_or_ctx: str | dict = "",
) -> str:
    """Synthesize gathered tool observations into a natural, detailed Markdown answer via the Local LLM."""
    if isinstance(lang_or_options, dict):
        options = lang_or_options
        lang = str(options_or_lang or detect_language(prompt))
        sources_markdown = str(sources_or_ctx) if isinstance(sources_or_ctx, str) else ""
    else:
        lang = str(lang_or_options or detect_language(prompt))
        options = options_or_lang if isinstance(options_or_lang, dict) else {}
        sources_markdown = str(sources_or_ctx) if isinstance(sources_or_ctx, str) else ""

    ep_url, mdl_name = _resolve_live_llm(options)
    if not ep_url or not (ep_url.startswith("http://") or ep_url.startswith("https://")):
        return ""
    is_loopback_ep = _is_loopback_endpoint(ep_url)
    if options.get("localOnly") and not is_loopback_ep:
        return ""
    eff_api_key = str(options.get("apiKey") or getattr(_tctx(), "active_turn_api_key", "") or "").strip()
    eff_api_fmt = str(options.get("apiFormat") or options.get("api_format") or getattr(_tctx(), "active_turn_api_format", "") or "").strip()

    t0_synth = int(time.time() * 1000)
    _emit_activity_step(f"Synthesizing answer ({(mdl_name or 'local-llm')[:24]}) ›", kind="llm_think", status="running")
    try:
        custom_sys = str(options.get("systemPrompt") or "").strip()
        rules_txt = str(options.get("rulesText") or "").strip()
        is_voice = bool(
            options.get("fromVoice")
            or options.get("fromVoiceInput")
            or options.get("voiceMode")
            or options.get("voiceInputTurn")
        )
        effort = str(options.get("thinkingEffort") or "medium").strip().lower()
        synth_max_tokens = 320 if is_voice else (1600 if effort in ("max", "xhigh", "high") else (1200 if effort == "medium" else 700))
        if is_voice:
            if lang == "vi":
                sys_msg = (
                    "Bạn là Alis-Companion. Hãy đọc dữ liệu công cụ bên dưới rồi trả lời trực tiếp bằng 2-4 câu nói tiếng Việt tự nhiên, súc tích như trợ lý giọng nói. "
                    "Nêu thẳng kết luận cốt lõi ngay câu đầu tiên. Không dùng gạch đầu dòng Markdown, không đọc tên file thô/URL/emoji, không thêm câu kết luận sáo rỗng. Không sinh thẻ <think>. {REASON:none}"
                )
            else:
                sys_msg = (
                    "You are Alis-Companion. Read the gathered tool observations below and answer directly in 2-4 natural, conversational spoken sentences. "
                    "Lead with the key takeaway in the very first sentence. Never use Markdown bullet lists, emojis, raw file paths, or URLs, and omit filler conclusions. Do not output <think>. {REASON:none}"
                )
        elif lang == "vi":
            sys_msg = (
                "Bạn là Alis-Companion. Hãy tổng hợp dữ liệu công cụ và trang web bên dưới thành câu trả lời ngắn gọn, sắc bén theo chuẩn Cloud AI (BLUF): "
                "mở đầu ngay bằng 1-2 câu kết luận trực tiếp, điều chỉnh độ dài theo độ phức tạp câu hỏi (đoạn văn ngắn cho câu đơn giản; chỉ dùng danh sách gạch đầu dòng gọn hoặc tiêu đề ### khi cần cấu trúc nhiều ý). "
                "Không sao chép thô log/cấu trúc và không viết câu kết chung chung vô nghĩa. Trích dẫn nguồn gọn gàng dạng ([tên-miền](url)) hoặc `[tệp#dòng]`. "
                "Không sinh thẻ <think>. {REASON:none}"
            )
        else:
            sys_msg = (
                "You are Alis-Companion. Synthesize the gathered tool observations and webpage excerpts into a crisp, high-signal Cloud-AI style answer (BLUF): "
                "lead immediately with a 1-2 sentence direct takeaway, scale structure to prompt complexity (plain prose for simple queries; tight bullets or ### sections only when genuinely multi-part), "
                "and never echo raw logs or append generic wrap-up filler. Cite sources compactly as ([domain](url)) or `[file#line]`. "
                "Do not output <think>. {REASON:none}"
            )
        import prompt_assembler

        untrusted_obs = [("tool_observations", observations_text[:4200])]
        user_q = (
            f"Câu hỏi / Yêu cầu của người dùng: {prompt[:500]}"
            if lang == "vi"
            else f"User Request: {prompt[:500]}"
        )
        assembled_msgs = prompt_assembler.assemble_messages(
            system_persona=sys_msg,
            trusted_system_prompt=custom_sys[:1200],
            trusted_rules=rules_txt[:1000],
            user_prompt=user_q,
            untrusted_blocks=untrusted_obs,
            directive_prefix="{REASON:none}",
            system_max_chars=2400,
        )
        opt_temp = options.get("temperature")
        synth_temp = (
            round(max(0.0, min(2.0, float(opt_temp))), 2)
            if isinstance(opt_temp, (int, float))
            else 0.4
        )
        body = {
            "model": mdl_name or "default",
            "messages": assembled_msgs,
            "temperature": synth_temp,
            "max_tokens": synth_max_tokens,
        }
        if is_loopback_ep:
            body["reasoning_effort"] = "none"
            body["chat_template_kwargs"] = {"enable_thinking": False}
            if _is_mtp_model(mdl_name):
                body["repetition_penalty"] = 1.0
                body["repeat_penalty"] = 1.0
        raw_content = _call_chat_completion_text(
            ep_url,
            body,
            chunk_timeout=65.0,
            max_wall_sec=120.0,
            api_key=eff_api_key,
            api_format=eff_api_fmt,
        )
        if raw_content:
            if sources_markdown and sources_markdown not in raw_content:
                lbl = "📚 **Nguồn tra cứu:**" if lang == "vi" else "📚 **Sources:**"
                raw_content = f"{raw_content.rstrip()}\n\n{lbl} {sources_markdown}"
            return raw_content
    except Exception:
        return ""
    finally:
        dt_s = max(1, int(round((int(time.time() * 1000) - t0_synth) / 1000.0)))
        _emit_activity_step(f"Synthesized in {dt_s}s ›", kind="llm_think", status="completed")
    return ""


def _run_deep_thinking_stage(
    prompt: str,
    stage1_observations: str,
    lang: str,
    options: dict,
    images: list[str] | None = None,
    client_actions: list[dict] | None = None,
) -> str:
    """Stage 2 of a Hybrid UI + Deep Thinking turn: reason deeply over Stage 1 UI/Screen/Desktop evidence."""
    stages = ((options.get("modelRoute") or {}).get("hybridStages") or {}) if isinstance(options.get("modelRoute"), dict) else {}
    stage_opts = dict(options)
    if stages.get("thinkingModel"):
        stage_opts["model"] = str(stages["thinkingModel"])
    if stages.get("thinkingEndpoint"):
        stage_opts["endpoint"] = str(stages["thinkingEndpoint"])
    ep_url, mdl_name = _resolve_live_llm(stage_opts)
    if not ep_url or not (ep_url.startswith("http://") or ep_url.startswith("https://")):
        return ""
    is_loopback_ep = _is_loopback_endpoint(ep_url)
    if stage_opts.get("localOnly") and not is_loopback_ep:
        return ""
    eff_api_key = str(stage_opts.get("apiKey") or getattr(_tctx(), "active_turn_api_key", "") or "").strip()
    eff_api_fmt = str(stage_opts.get("apiFormat") or stage_opts.get("api_format") or getattr(_tctx(), "active_turn_api_format", "") or "").strip()

    raw_eff = str(stages.get("thinkingEffort") or options.get("thinkingEffort") or "medium").strip().lower()
    if raw_eff in ("off", "instant", "auto", ""):
        raw_eff = "medium"
    t0_deep = int(time.time() * 1000)
    _emit_activity_step(f"Stage 2/2 · Deep Thinking analysis ({raw_eff}) ›", kind="deep_thinking", status="running")
    try:
        custom_sys = str(options.get("systemPrompt") or "").strip()
        rules_txt = str(options.get("rulesText") or "").strip()
        is_voice = bool(
            options.get("fromVoice")
            or options.get("fromVoiceInput")
            or options.get("voiceMode")
            or options.get("voiceInputTurn")
        )
        obs_parts = [f"Stage 1 UI / Desktop observations:\n{str(stage1_observations or '').strip()[:3600]}"]
        if client_actions:
            obs_parts.append(
                "Executed Stage 1 Desktop UI actions: "
                + ", ".join(str(a.get("action") or "") for a in client_actions if isinstance(a, dict))
            )
        if images:
            obs_parts.append(f"Captured screenshots: {len(images)}")
        obs_blob = "\n\n".join(obs_parts)

        if lang == "vi":
            sys_msg = (
                "Bạn là Alis-Companion ở Pha 2 (Deep Thinking). Pha 1 (UI / Desktop) đã thực thi và thu thập dữ liệu thực tế bên dưới. "
                "Hãy phân tích chuyên sâu, suy luận từng bước chặt chẽ dựa trên bằng chứng từ Pha 1 để giải quyết trọn vẹn phần phân tích/kiến trúc/kế hoạch trong câu hỏi của người dùng. "
                + (
                    "Vì đây là lượt Voice, trình bày súc tích bằng 3-4 câu tiếng Việt tự nhiên, không Markdown gạch đầu dòng, không emoji hay đường dẫn thô."
                    if is_voice
                    else "Mở đầu bằng kết luận cốt lõi (BLUF) theo chuẩn Cloud AI, tiếp theo bằng phân tích rõ ràng, có cấu trúc hợp lý."
                )
            )
            usr_msg = f"Yêu cầu của người dùng: {prompt[:600]}\n\n{obs_blob}"
        else:
            sys_msg = (
                "You are Alis-Companion in Stage 2 (Deep Thinking). Stage 1 (UI / Desktop) has already gathered the factual runtime observations below. "
                "Perform rigorous, grounded deep reasoning strictly over Stage 1 evidence to solve the analytical, debugging, architecture, or planning part of the user's request. "
                + (
                    "Since this is a Voice turn, answer in 3-4 crisp, natural spoken sentences with no Markdown bullets, emojis, or raw paths."
                    if is_voice
                    else "Lead with a direct BLUF takeaway (Cloud-AI style), then present well-structured, concise reasoning and recommendations."
                )
            )
            usr_msg = f"User Request: {prompt[:600]}\n\n{obs_blob}"

        if custom_sys:
            sys_msg = f"{custom_sys[:1200]}\n\n{sys_msg}"
        if rules_txt and rules_txt not in sys_msg:
            sys_msg = f"{sys_msg}\n\n## Active Rules\n{rules_txt[:1000]}"

        body = {
            "model": mdl_name or "default",
            "messages": [
                {"role": "system", "content": sys_msg[:2800]},
                {"role": "user", "content": usr_msg},
            ],
            "temperature": 0.6 if not is_voice else 0.45,
            "max_tokens": 420 if is_voice else (2048 if raw_eff in ("high", "xhigh", "max") else 1400),
        }
        if is_loopback_ep and _is_mtp_model(mdl_name):
            body["repetition_penalty"] = 1.0
            body["repeat_penalty"] = 1.0
        try:
            import thinking_router
            body = thinking_router.apply_effort_to_payload(
                body,
                raw_eff,
                api_format=eff_api_fmt or _detect_api_format(ep_url, ""),
                model_name=mdl_name,
                endpoint=ep_url,
            )
        except Exception:
            if is_loopback_ep:
                body["reasoning_effort"] = "high" if raw_eff in ("xhigh", "max") else raw_eff
                body["chat_template_kwargs"] = {"enable_thinking": True}

        raw_deep = _call_chat_completion_text(
            ep_url,
            body,
            chunk_timeout=75.0,
            max_wall_sec=150.0,
            api_key=eff_api_key,
            api_format=eff_api_fmt,
        )
        if raw_deep:
            cleaned = re.sub(r"<think(?:ing)?>[\s\S]*?</think(?:ing)?>", "", raw_deep, flags=re.IGNORECASE).strip()
            return cleaned or raw_deep.strip()
    except Exception:
        return ""
    finally:
        dt_s = max(1, int(round((int(time.time() * 1000) - t0_deep) / 1000.0)))
        _emit_activity_step(f"Deep analysis finished in {dt_s}s ›", kind="deep_thinking", status="completed")
    return ""


def run_react_tool_loop(
    prompt: str = "",
    session_ctx: dict | None = None,
    companion_root: Path | None = None,
    options: dict | None = None,
    now_ms: int | None = None,
    max_steps: int = 4,
    *,
    endpoint_url: str = "",
    model_name: str = "",
    system_prompt: str = "",
    user_prompt: str = "",
    enable_thinking: bool | None = None,
    in_chat_directive: str = "",
    mtp_active: bool | None = None,
    temperature: float | None = None,
) -> dict | None:
    """Multi-step ReAct loop: Thought -> Tool Call 1 -> Observation 1 -> Thought -> Tool Call 2 -> Final LLM Synthesis."""
    opts = dict(options or {})
    eff_prompt = str(user_prompt or prompt or opts.get("prompt") or "").strip()
    eff_endpoint = str(endpoint_url or opts.get("endpoint") or "").strip()
    eff_model = str(model_name or opts.get("model") or "").strip()
    if not eff_endpoint or not eff_model:
        return None
    opts["endpoint"] = eff_endpoint
    opts["model"] = eff_model
    ctx = session_ctx if isinstance(session_ctx, dict) else load_session_context()
    ctx["_activeTurnOptions"] = dict(opts)
    ctx["_a2uiGenerativeAllowed"] = bool(opts.get("a2uiGenerativeEnabled") is True)
    if "liveGuiControlEnabled" in opts:
        _tctx().live_gui_control = bool(opts.get("liveGuiControlEnabled") is True)
    ctx["_turnTaintSources"] = []
    ctx.pop("_pendingTurnUiSurface", None)
    prev_pca = ctx.get("pendingClientAction")
    prev_pca_cid = str(prev_pca.get("confirmId") or "") if isinstance(prev_pca, dict) else ""
    prev_pdc = ctx.get("pendingDesktopControl")
    prev_pdc_cid = str(prev_pdc.get("confirmId") or "") if isinstance(prev_pdc, dict) else ""
    comp_root = Path(companion_root).resolve(strict=False) if companion_root else Path(__file__).resolve().parents[2]
    ts_ms = int(now_ms or int(time.time() * 1000))
    lang = detect_language(eff_prompt)
    route_meta = opts.get("modelRoute") if isinstance(opts.get("modelRoute"), dict) else {}
    eff_thinking = bool(enable_thinking) if enable_thinking is not None else bool(route_meta.get("enableThinking", False))
    eff_directive = str(in_chat_directive or route_meta.get("inChatDirective") or "")
    eff_mtp = mtp_active if mtp_active is not None else (route_meta.get("mtpActive") if "mtpActive" in route_meta else None)
    eff_temp = temperature if isinstance(temperature, (int, float)) else (
        opts.get("temperature") if isinstance(opts.get("temperature"), (int, float)) else None
    )

    attached_ctx = str(opts.get("_attachedFilesContext") or "").strip()
    effective_user_content = eff_prompt[:1600]
    if attached_ctx and attached_ctx not in effective_user_content:
        effective_user_content = f"{effective_user_content}\n\n{attached_ctx[:2800]}"
    if eff_directive and eff_directive not in effective_user_content:
        effective_user_content = f"{eff_directive}\n{effective_user_content}"

    active_sid = str(
        opts.get("threadId")
        or (_tctx().current_turn_thread_id or "")
        or ctx.get("activeThreadId")
        or "chat_default"
    ).strip() or "chat_default"
    eff_provider = str(opts.get("provider") or route_meta.get("provider") or "").strip()
    eff_api_key = str(opts.get("apiKey") or getattr(_tctx(), "active_turn_api_key", "") or "").strip()
    eff_api_fmt = str(opts.get("apiFormat") or opts.get("api_format") or getattr(_tctx(), "active_turn_api_format", "") or "").strip()
    if eff_api_key:
        _tctx().active_turn_api_key = eff_api_key
    if eff_api_fmt:
        _tctx().active_turn_api_format = eff_api_fmt
    eff_ctx_window = opts.get("contextWindow")

    import prompt_assembler

    raw_sys = str(system_prompt or opts.get("systemPrompt") or "").strip() or (
        "You are Alis-Companion, a full-authority Linux desktop agent running a multi-step ReAct loop. "
        "You may chain multiple tool calls across turns (e.g. search -> fetch_url -> file_mutate, or read_spill on spilled outputs) when needed. "
        "Once you have gathered enough observations, provide a clear, well-structured Markdown answer with compact citations."
    )
    rules_txt = str(opts.get("rulesText") or "").strip()
    untrusted_react_blocks: list[tuple[str, str]] = []
    if attached_ctx:
        untrusted_react_blocks.append(("attached_or_rag_context", attached_ctx[:2800]))
    if opts.get("memoryEnabled") is True:
        try:
            raw_char = str(opts.get("character") or "").lower()
            char_key = raw_char if raw_char in ("aqua", "octo", "dolphin", "whale", "manta", "shark") else "aqua"
            vis_mems = memory_store.search_visible(char_key, eff_prompt, now_ms=ts_ms, limit=6)
            mem_lines = [
                f"- [{m.get('scope', 'shared')}] {str(m.get('text') or '')[:200]}"
                for m in (vis_mems or [])
                if isinstance(m, dict) and str(m.get("text") or "").strip()
            ]
            if mem_lines:
                untrusted_react_blocks.append(("user_memories", "\n".join(mem_lines)))
        except Exception:
            pass

    user_profile_ctx = ""
    if opts.get("memoryEnabled") is True and ((not eff_endpoint) or _is_loopback_endpoint(eff_endpoint)):
        try:
            user_profile_ctx = user_profile_store.render_prompt_profile(query=eff_prompt, enabled=True)
        except Exception:
            user_profile_ctx = ""

    prior_messages = opts.get("messages") if isinstance(opts.get("messages"), list) else []
    messages = prompt_assembler.assemble_messages(
        system_persona=raw_sys,
        trusted_rules=rules_txt,
        history=prior_messages,
        user_prompt=eff_prompt[:1600],
        untrusted_blocks=untrusted_react_blocks,
        user_profile_context=user_profile_ctx,
        directive_prefix=eff_directive,
        system_max_chars=2400,
    )
    sys_prompt = str(messages[0].get("content") or raw_sys)
    messages, _ = context_policy.drain_and_inject_context(messages, active_sid)

    run = None
    run_id = ""
    tool_outputs: list[str] = []
    tool_steps: list[dict] = []
    tool_chain: list[str] = []
    thoughts: list[str] = []
    taint_sources: list[str] = []
    taint_blocked = False
    active_tools: list[dict] = select_initial_tool_schemas(
        eff_prompt,
        full=(opts.get("deferTools") is False),
    )
    allow_tainted_exec = opts.get("allowTaintedExecution") is True
    final_synthesis = ""
    step_counter = 0
    max_iters = max(1, min(8, int(max_steps or 4)))
    loop_budget_exhausted = False
    loop_stop_status = "completed"

    for turn_idx in range(1, max_iters + 1):
        messages, _ = context_policy.compact_messages_for_route(
            messages,
            provider=eff_provider,
            model=eff_model,
            endpoint=eff_endpoint,
            reserved_output=2048 if eff_thinking else 1536,
            context_window=eff_ctx_window,
            tools=active_tools,
        )
        llm_turn = _call_local_model_turn_react_step(
            endpoint_url=eff_endpoint,
            model_name=eff_model,
            system_prompt=sys_prompt,
            user_prompt=eff_prompt,
            enable_thinking=eff_thinking,
            in_chat_directive=eff_directive,
            mtp_active=eff_mtp,
            messages=messages,
            temperature=eff_temp,
            tools=active_tools,
            provider=eff_provider,
            context_window=eff_ctx_window,
            turn_idx=turn_idx,
            api_key=eff_api_key,
            api_format=eff_api_fmt,
        )
        if not llm_turn:
            break

        turn_text = str(llm_turn.get("text") or "").strip()
        turn_tcs = llm_turn.get("toolCalls") or []

        if not turn_tcs:
            if turn_idx == 1 and not tool_outputs:
                ctx.pop("_a2uiGenerativeAllowed", None)
                ctx.pop("_turnTaintSources", None)
                ctx.pop("_pendingTurnUiSurface", None)
                if (
                    turn_text
                    and str(eff_endpoint or "").startswith(("http://", "https://"))
                    and not os.environ.get("ALIS_TEST_ISOLATED")
                    and not os.environ.get("AQUA_TEST_ENDPOINT")
                    and not os.environ.get("AI_FIXTURE_URL")
                ):
                    return {
                        "handled": True,
                        "runId": "",
                        "text": turn_text,
                        "finalText": turn_text,
                        "toolSteps": [],
                        "stepCount": 0,
                        "toolChain": [],
                        "stepsExecuted": 0,
                        "thoughts": [],
                        "synthesized": True,
                        "observations": [],
                        "taintSources": [],
                        "taintBlocked": False,
                    }
                return None
            if turn_text:
                final_synthesis = turn_text
            break

        if run is None:
            run = start_run(eff_prompt, source="interactive", language=lang, max_turns=12, max_duration_sec=180, now_ms=ts_ms)
            run_id = run["runId"]

        if turn_text:
            thoughts.append(turn_text)

        assistant_tc_payload = []
        for tc in turn_tcs[:4]:
            assistant_tc_payload.append({
                "id": tc["toolCallId"],
                "type": "function",
                "function": {
                    "name": tc["name"],
                    "arguments": json.dumps(tc.get("args") or {}, ensure_ascii=False),
                },
            })
        messages.append({
            "role": "assistant",
            "content": turn_text or "",
            "tool_calls": assistant_tc_payload,
        })

        for tc_idx, tc in enumerate(turn_tcs[:4]):
            step_counter += 1
            t_name = tc["name"]
            t_args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
            tool_chain.append(t_name)
            _emit_activity_step(f"Step {step_counter}: `{t_name}` ›", kind="tool", status="running")
            step_id = record_step_start(run_id, step_counter, t_name, side_effect=True, now_ms=ts_ms)
            err_sig = ""
            gui_approved = (
                _is_gui_tool_call(t_name, t_args)
                and bool(_tctx().live_gui_control)
                and int(ctx.get("guiApprovedUntilMs") or 0) > ts_ms
            )
            if taint_sources and not allow_tainted_exec and not gui_approved and _is_privileged_taint_sink(t_name, t_args):
                taint_blocked = True
                conf = create_pending_confirmation(
                    "tainted_tool_escalation",
                    t_name,
                    f"Confirm `{t_name}` after untrusted data ({', '.join(taint_sources[:3])})",
                    {"tool": t_name, "args": dict(t_args), "taintSources": list(taint_sources)},
                    now_ms=ts_ms,
                )
                conf_id = str(conf.get("confirmId") or "")
                ctx["pendingConfirmId"] = conf_id
                save_session_context(ctx, now_ms=ts_ms)
                out_str = (
                    f"[CaMeL taint guard: Confirmation required before executing `{t_name}` "
                    f"after reading untrusted data from {', '.join(taint_sources[:3])} "
                    f"(confirmationId={conf_id}). Do not execute without explicit user approval.]"
                )
                record_step_finish(
                    step_id,
                    status="awaiting_confirmation",
                    detail={"taintSources": list(taint_sources), "confirmationId": conf_id},
                )
                tool_outputs.append(f"### `{t_name}`\n{out_str}")
                tool_steps.append({
                    "step": step_counter,
                    "name": t_name,
                    "args": dict(t_args),
                    "status": "awaiting_confirmation",
                    "confirmationId": conf_id,
                    "taintSources": list(taint_sources),
                    "observation": out_str,
                })
            else:
                try:
                    out_str = _execute_llm_tool_call(tc, ctx, comp_root, ts_ms)
                    record_step_finish(step_id, status="completed", detail={"output": out_str[:400]})
                    tool_outputs.append(f"### `{t_name}`\n{out_str}")
                    tool_steps.append({"step": step_counter, "name": t_name, "args": dict(t_args), "status": "completed", "observation": out_str})
                    if t_name == "tool_search":
                        q_ts = str(t_args.get("query") or t_args.get("q") or "").strip()
                        lim_ts = int(t_args.get("limit") or 6)
                        seen_names = {str((s.get("function") or {}).get("name") or "") for s in active_tools}
                        for ms in search_agent_tool_schemas(
                            q_ts,
                            limit=lim_ts,
                            include_generative_ui=bool(ctx.get("_a2uiGenerativeAllowed")),
                        ):
                            mname = str((ms.get("function") or {}).get("name") or "")
                            if mname and mname not in seen_names:
                                active_tools.append(ms)
                                seen_names.add(mname)
                    taint_label = _detect_untrusted_taint_label(t_name, t_args, ctx, comp_root)
                    if taint_label and taint_label not in taint_sources:
                        taint_sources.append(taint_label)
                        ctx["_turnTaintSources"] = list(taint_sources)
                except Exception as exc:
                    err_sig = f"{t_name}:{str(exc)[:100]}"
                    out_str = f"[{t_name} error: {exc}]"
                    record_step_finish(step_id, status="failed", detail={"error": str(exc)})
                    tool_outputs.append(f"### `{t_name}` (error)\n{exc}")
                    tool_steps.append({"step": step_counter, "name": t_name, "args": dict(t_args), "status": "failed", "observation": out_str})
            turn_check = advance_turn(
                run_id,
                error_signature=err_sig,
                token_delta=llm_turn.get("tokenUsage") if tc_idx == 0 else None,
                now_ms=ts_ms,
            )
            spilled_tool_content, _ = spill_store.maybe_spill_tool_output(
                out_str,
                session_id=active_sid,
                call_id=tc["toolCallId"],
                tool_name=t_name,
            )
            messages.append({
                "role": "tool",
                "tool_call_id": tc["toolCallId"],
                "name": t_name,
                "content": spilled_tool_content,
            })
            if not turn_check.get("allowed", True):
                loop_budget_exhausted = True
                loop_stop_status = str((turn_check.get("run") or {}).get("status") or "stopped_budget_exhausted")
                break

        # Next-step boundary: drain any non-waking context updates queued during tool execution
        messages, _ = context_policy.drain_and_inject_context(messages, active_sid)
        if loop_budget_exhausted:
            break

    if not tool_outputs or not run_id:
        ctx.pop("_a2uiGenerativeAllowed", None)
        ctx.pop("_turnTaintSources", None)
        ctx.pop("_pendingTurnUiSurface", None)
        return None

    observations_joined = "\n\n".join(tool_outputs)
    if final_synthesis and len(final_synthesis.strip()) >= 80:
        combined_msg = final_synthesis
        synthesized = True
    elif final_synthesis:
        combined_msg = f"{final_synthesis}\n\n{observations_joined}"
        synthesized = True
    else:
        synth_try = _synthesize_observations_with_llm(eff_prompt, observations_joined, lang, opts)
        if synth_try and len(synth_try.strip()) >= 80:
            combined_msg = synth_try
            synthesized = True
        elif synth_try:
            combined_msg = f"{synth_try}\n\n{observations_joined}"
            synthesized = True
        else:
            thought_prefix = (thoughts[0] + "\n\n") if thoughts else ""
            combined_msg = f"{thought_prefix}{observations_joined}"
            synthesized = False

    clean_final = combined_msg.strip()
    finish_run(
        run_id,
        status=loop_stop_status if loop_budget_exhausted else "completed",
        checkpoint={"remainingSteps": [], "completedSteps": tool_steps, "finalReply": clean_final[:12000]},
        now_ms=ts_ms,
        final_reply=clean_final,
    )
    pending_ca = ctx.pop("_pendingTurnClientActions", [])
    pending_surf = ctx.pop("_pendingTurnUiSurface", None)
    pending_file_ops = ctx.pop("_pendingFileOpsUiData", None)
    pending_sched = ctx.pop("_pendingScheduleJobs", None)
    pending_sched_total = ctx.pop("_pendingScheduleTotal", None)
    ctx.pop("_a2uiGenerativeAllowed", None)
    ctx.pop("_turnTaintSources", None)
    pending_conf_id = ""
    cur_pca = ctx.get("pendingClientAction")
    cur_pca_cid = str(cur_pca.get("confirmId") or "") if isinstance(cur_pca, dict) else ""
    new_pca_this_turn = bool(isinstance(cur_pca, dict) and cur_pca_cid and cur_pca_cid != prev_pca_cid)
    cur_pdc = ctx.get("pendingDesktopControl")
    cur_pdc_cid = str(cur_pdc.get("confirmId") or "") if isinstance(cur_pdc, dict) else ""
    new_pdc_this_turn = bool(isinstance(cur_pdc, dict) and cur_pdc_cid and cur_pdc_cid != prev_pdc_cid)
    if new_pca_this_turn:
        pending_conf_id = cur_pca_cid
    elif new_pdc_this_turn:
        pending_conf_id = cur_pdc_cid
    elif taint_blocked:
        for st in reversed(tool_steps):
            if st.get("confirmationId"):
                pending_conf_id = str(st["confirmationId"])
                break
    # Confirmation gate always takes precedence; also re-validate generative surfaces against final turn taint state
    if taint_blocked or new_pca_this_turn or new_pdc_this_turn:
        pending_surf = None
    elif isinstance(pending_surf, dict):
        pending_surf, _ = a2ui_validator.validate_and_sanitize_surface(
            pending_surf,
            untrusted_generative=True,
            tainted=bool(taint_sources),
        )
    return {
        "handled": True,
        "runId": run_id,
        "text": clean_final,
        "finalText": clean_final,
        "toolSteps": tool_steps,
        "stepCount": step_counter,
        "toolChain": tool_chain,
        "stepsExecuted": step_counter,
        "thoughts": thoughts,
        "synthesized": synthesized,
        "observations": tool_outputs,
        "clientActions": pending_ca if isinstance(pending_ca, list) else [],
        "taintSources": list(taint_sources),
        "taintBlocked": taint_blocked,
        "requiresConfirmation": bool(taint_blocked or new_pca_this_turn or new_pdc_this_turn),
        "confirmId": pending_conf_id,
        **({"scheduleJobs": pending_sched} if (not taint_blocked and isinstance(pending_sched, list) and pending_sched) else {}),
        **({"scheduleTotalCount": int(pending_sched_total)} if (not taint_blocked and isinstance(pending_sched, list) and pending_sched and pending_sched_total is not None) else {}),
        **({"fileOpsUiData": pending_file_ops} if isinstance(pending_file_ops, dict) else {}),
        **({"uiSurface": pending_surf} if isinstance(pending_surf, dict) else {}),
    }


def _call_local_model_turn_react_step(
    endpoint_url: str,
    model_name: str,
    system_prompt: str,
    user_prompt: str,
    enable_thinking: bool = False,
    in_chat_directive: str = "",
    mtp_active: bool | None = None,
    messages: list[dict] | None = None,
    temperature: float | None = None,
    tools: list[dict] | None = None,
    provider: str = "",
    context_window: int | None = None,
    turn_idx: int = 0,
    api_key: str = "",
    api_format: str = "",
) -> dict | None:
    return _call_local_model_tool_turn(
        endpoint_url,
        model_name,
        system_prompt,
        user_prompt,
        enable_thinking=enable_thinking,
        in_chat_directive=in_chat_directive,
        mtp_active=mtp_active,
        messages=messages,
        temperature=temperature,
        tools=tools,
        provider=provider,
        context_window=context_window,
        turn_idx=turn_idx,
        api_key=api_key,
        api_format=api_format,
    )

def _run_screen_observe_core(
    *,
    prompt: str,
    intent: dict,
    options: dict,
    session_ctx: dict,
    companion_root: Path,
    allow_screenshot: bool,
    lang: str,
    run_id: str,
    now_ms: int,
    step_idx: int = 1,
    vlm_prompt_override: str = "",
) -> dict:
    """Capture/observe active window & analyze via VLM, returning both visual Markdown and natural spoken summary."""
    step_id = record_step_start(run_id, step_idx, "screen_observe", side_effect=False, now_ms=now_ms)
    prev_win = session_ctx.get("lastWindowId")
    folded_p = _fold_ascii(prompt)
    wants_som = bool(
        intent.get("annotateSom")
        or options.get("annotateSom")
        or re.search(r"\b(?:set of mark|som|annotate|danh so|elements)\b", folded_p)
        or re.match(r"^/som\b", folded_p)
    )
    wants_screenshot_img = bool(intent.get("captureScreenshot")) or wants_som or bool(
        re.search(
            r"\b(?:chup man hinh|chup anh man hinh|chup lai man hinh|take(?:\s+a)?\s+screen\s*shot|capture screen|screen\s*shot)\b",
            folded_p,
        )
        or re.match(r"^(?:/agent\s+|/)?screen\s*shot\b", folded_p)
    )
    effective_allow_ss = bool(allow_screenshot or wants_screenshot_img)
    is_live_desktop = (
        not os.environ.get("ALIS_AQUA_SCREEN_FIXTURE")
        and not os.environ.get("AQUA_TEST_ENDPOINT")
        and not os.environ.get("AI_FIXTURE_URL")
    )
    ep_url, mdl_name = _resolve_live_llm(options)
    if not ep_url:
        ep_url = str(options.get("endpoint") or "").strip()
    if not mdl_name:
        mdl_name = re.sub(r"^(?:lmstudio-|ollama-|gguf:)", "", str(options.get("model") or "").strip())
    mdl_lower = mdl_name.lower()
    allow_vlm_call = is_live_desktop or (options.get("synthesizeWithLlm") is True)
    has_live_vlm = bool(
        allow_vlm_call
        and effective_allow_ss
        and ep_url
        and mdl_name
        and ep_url.startswith(("http://", "https://"))
        and (
            "/v1/" in ep_url
            or "/v1beta/" in ep_url
            or "/messages" in ep_url
            or "generativelanguage.googleapis.com" in ep_url
        )
        and any(
            k in mdl_lower
            for k in (
                "qwen3.6",
                "qwen3_6",
                "qwen3.5",
                "qwen3_5",
                "qwen3-vl",
                "qwen2-vl",
                "qwen2.5-vl",
                "-vl",
                "vision",
                "llava",
                "pixtral",
                "gemma-3",
                "gemma3",
                "minicpm",
                "internvl",
                "gpt-4o",
                "gpt-4.1",
                "gpt-4.5",
                "gemini",
                "claude-3",
                "claude-4",
                "claude-sonnet-4",
                "claude-opus-4",
                "claude-haiku-4",
            )
        )
    )
    is_followup_about_shot = bool(
        re.search(
            r"\b(?:inside the screen\s*shot|in the screen\s*shot|from the screen\s*shot|about the screen\s*shot|describe the screen\s*shot|what(?:'s| is) (?:in|inside) the screen\s*shot|tell me about the screen\s*shot|what (?:you can|can you|do you) see in the screen\s*shot|trong anh chup|trong buc anh|mo ta anh chup|mo ta buc anh)\b",
            folded_p,
        )
        and not re.search(r"\b(?:take|capture)\b|\bchup\s+(?:man\s+hinh|lai|anh|moi)\b", folded_p)
    )
    need_capture_img = bool(effective_allow_ss and not is_followup_about_shot)
    try:
        mcp_obs = mcp_client.call_tool(
            "computer-use-linux",
            "screenshot" if effective_allow_ss else "get_accessibility_tree",
            {
                "allowScreenshot": effective_allow_ss,
                "previousWindowId": prev_win,
                "nowMs": now_ms,
                "captureImage": need_capture_img,
                "skipOcr": bool(has_live_vlm),
                "annotateSom": wants_som,
            },
            companion_root=companion_root,
            enabled_overrides={"computer-use-linux": True},
        )
        obs_res = mcp_obs.get("structured") or observe_active_window(
            allow_screenshot=effective_allow_ss,
            previous_window_id=prev_win,
            now_ms=now_ms,
            capture_image=need_capture_img,
            skip_ocr=bool(has_live_vlm),
            annotate_som=wants_som,
        )
    except McpError:
        obs_res = observe_active_window(
            allow_screenshot=effective_allow_ss,
            previous_window_id=prev_win,
            now_ms=now_ms,
            capture_image=need_capture_img,
            skip_ocr=bool(has_live_vlm),
            annotate_som=wants_som,
        )
    obs = obs_res["observation"]
    screenshot_path = str(obs_res.get("screenshotPath") or obs.get("screenshotPath") or "").strip()
    som_image_path = str(
        obs_res.get("somImagePath")
        or obs_res.get("somScreenshotPath")
        or obs.get("somImagePath")
        or obs.get("somScreenshotPath")
        or ""
    ).strip()
    reused_previous_shot = False
    if is_followup_about_shot and not screenshot_path:
        try:
            saved_shot = str(session_ctx.get("lastScreenshotPath") or "").strip()
            if saved_shot and Path(saved_shot).is_file():
                screenshot_path = saved_shot
            else:
                from screen_context import _screenshots_dir
                recent_shots = sorted(_screenshots_dir().glob("screenshot-*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
                if recent_shots and (time.time() - recent_shots[0].stat().st_mtime) <= 600:
                    screenshot_path = str(recent_shots[0])
            if screenshot_path:
                reused_previous_shot = True
                obs_res["screenshotPath"] = screenshot_path
                obs["screenshotPath"] = screenshot_path
                obs["source"] = "niri+vision"
                obs["focusChanged"] = False
                if saved_shot and screenshot_path == saved_shot:
                    if session_ctx.get("lastScreenshotTitle"):
                        obs["title"] = str(session_ctx["lastScreenshotTitle"])
                    if session_ctx.get("lastScreenshotAppId"):
                        obs["appId"] = str(session_ctx["lastScreenshotAppId"])
                    if isinstance(session_ctx.get("lastScreenshotHeadings"), list):
                        obs_res["headings"] = list(session_ctx["lastScreenshotHeadings"])
                else:
                    obs_res["headings"] = []
        except Exception:
            pass
    if (need_capture_img or effective_allow_ss) and not screenshot_path:
        screenshot_path = capture_screenshot_file(now_ms=now_ms)
        if screenshot_path:
            obs_res["screenshotPath"] = screenshot_path
            obs["screenshotPath"] = screenshot_path
    if not reused_previous_shot and screenshot_path:
        session_ctx["lastScreenshotPath"] = screenshot_path
        session_ctx["lastScreenshotTitle"] = str(obs.get("title") or "")
        session_ctx["lastScreenshotAppId"] = str(obs.get("appId") or "")
        session_ctx["lastScreenshotHeadings"] = list(obs_res.get("headings") or [])[:12]
    primary_img = som_image_path if (wants_som and som_image_path) else screenshot_path
    reply_images = [primary_img] if (primary_img and not reused_previous_shot) else []
    record_step_finish(step_id, status="completed", detail=obs)
    advance_turn(run_id, now_ms=now_ms)

    if not reused_previous_shot:
        session_ctx["lastWindowId"] = obs.get("windowId")
        session_ctx["lastAppId"] = obs.get("appId") or ""
    save_session_context(session_ctx, now_ms=now_ms)

    changed_note = ""
    if obs.get("focusChanged"):
        changed_note = " *(đã làm mới)*" if lang == "vi" else " *(refreshed)*"
    compact_headings = []
    for raw_ln in obs_res["headings"]:
        ln_txt = " ".join(str(raw_ln or "").split()).strip()
        if not ln_txt:
            continue
        if len(ln_txt) > 140:
            ln_txt = ln_txt[:137].rstrip() + "…"
        compact_headings.append(f"- {ln_txt}")
        if len(compact_headings) >= 8:
            break
    som_lines = []
    if wants_som and obs_res.get("elements"):
        for el in obs_res["elements"][:8]:
            el_line = f"- `[{el.get('markId')}]` {el.get('role', 'widget')}: **{el.get('name', '')}** `@({el.get('centerX')}, {el.get('centerY')})`"
            som_lines.append(el_line)
            if el_line not in compact_headings:
                compact_headings.append(el_line)
    lines_preview = "\n".join(compact_headings)
    source_badge = str(obs.get("source") or "niri+vision")
    vlm_img_path = primary_img if (primary_img and Path(primary_img).is_file()) else screenshot_path
    wants_detail = bool(
        re.search(
            r"\b(?:detail|detailed|as detail as possible|in detail|thorough|everything|all visible|chi tiet|ky luong|day du|tat ca|toan bo)\b",
            folded_p,
        )
    )
    turn_from_voice = bool(
        options.get("fromVoice")
        or options.get("fromVoiceInput")
        or options.get("voiceMode")
        or options.get("voiceInputTurn")
    )
    vlm_succeeded = False
    vlm_prompt = str(vlm_prompt_override or prompt).strip()
    if allow_vlm_call and has_live_vlm and vlm_img_path and Path(vlm_img_path).is_file():
        try:
            if True:
                import native_host_bridge

                _emit_activity_step(
                    f"Analyzing screenshot with Vision ({mdl_name[:24]}) ›",
                    kind="vlm_vision",
                    status="running",
                )
                b64_v, vlm_mime = native_host_bridge.prepare_vlm_image_b64(
                    vlm_img_path,
                    max_dim=1120,
                    quality=85,
                )
                if not b64_v:
                    raise RuntimeError("vlm_image_prepare_failed")
                ground_truth_block = (
                    f"\nAT-SPI & OCR Ground-Truth UI Text (use as ground truth for small UI text; never guess unreadable text):\n{lines_preview}"
                    if lines_preview
                    else ""
                )
                if lang == "vi":
                    if turn_from_voice:
                        sys_vlm = (
                            "Bạn là Alis-Companion. Hãy xem ảnh chụp màn hình và trả lời trực tiếp cho người dùng bằng 2-3 câu nói tiếng Việt tự nhiên, dễ nghe như đang trò chuyện. "
                            "Mở đầu bằng ý chính người dùng đang mở/làm gì trên màn hình, chỉ thêm 1-2 chi tiết nổi bật nhất nếu cần. "
                            "Không dùng gạch đầu dòng Markdown, không emoji, không đọc tên file thô/mã log, không viết câu kết sáo rỗng, và không gọi thanh Alis Bar là macOS hay Windows. Tuyệt đối không đoán mò chữ nhỏ không đọc được. Không sinh thẻ <think>."
                        )
                    elif wants_detail:
                        sys_vlm = (
                            "Bạn là Alis-Companion. Hãy phân tích ảnh chụp màn hình và mở đầu bằng 1 câu tóm tắt ngắn gọn bức tranh tổng thể người dùng đang làm gì, "
                            "rồi trình bày các vùng giao diện chính thực sự đáng chú ý bằng 3-5 gạch đầu dòng Markdown súc tích (câu hoàn chỉnh; không dùng --- hay ###). "
                            "Nếu thấy khung Alis-Companion chỉ nhắc tối đa 1 ý ngắn, không gọi thanh Alis Bar trên cùng là macOS/Windows, không thêm câu kết luận chung chung vô nghĩa. Tuyệt đối không đoán mò chữ nhỏ không đọc được. Không sinh thẻ <think>."
                        )
                    else:
                        sys_vlm = (
                            "Bạn là Alis-Companion. Hãy tổng hợp nội dung màn hình theo phong cách Cloud AI: mở đầu ngay bằng 1-2 câu trực diện trả lời đúng trọng tâm câu hỏi của người dùng; "
                            "chỉ thêm tối đa 2-3 gạch đầu dòng ngắn gọn nếu thật sự cần tách ý (bỏ gạch đầu dòng nếu 2 câu văn đã đủ rõ). "
                            "Không liệt kê máy móc từng thanh công cụ hay mọi góc màn hình, không gọi Alis Bar là macOS/Windows, không viết câu kết sáo rỗng. Tuyệt đối không đoán mò chữ nhỏ không đọc được. Không sinh thẻ <think>."
                        )
                else:
                    if turn_from_voice:
                        sys_vlm = (
                            "You are Alis-Companion. Analyze the captured screenshot and answer in 2-3 natural, conversational spoken sentences matching the user's request. "
                            "Lead with the core takeaway of what the user is working on, mentioning only 1-2 key visible highlights if helpful. "
                            "Never use Markdown bullets, emojis, raw filenames/log strings, or generic wrap-up filler, and never call the Alis top bar macOS or Windows. Never guess unreadable small text. Do not output <think>."
                        )
                    elif wants_detail:
                        sys_vlm = (
                            "You are Alis-Companion. Analyze the captured screenshot and lead with a crisp 1-sentence overview of what the user is doing, "
                            "followed by 3-5 tight Markdown bullets covering only the meaningful visible regions (complete sentences; no --- or ###; mention Alis-Companion briefly at most once). "
                            "Never call the Alis Bar macOS or Windows, omit generic filler conclusions, and never guess unreadable small text. Do not output <think>."
                        )
                    else:
                        sys_vlm = (
                            "You are Alis-Companion. Synthesize what is on screen in Cloud-AI BLUF style: lead directly with a concise 1-2 sentence summary answering the user's question, "
                            "then optionally add at most 2-3 short highlight bullets ONLY if distinct visual details add clear value (omit bullets if prose suffices). "
                            "Do not mechanically inventory every screen bar or edge, never call the Alis Bar macOS or Windows, omit filler wrap-up sentences, and never guess unreadable small text. Do not output <think>."
                        )
                usr_vlm_text = (
                    f"{{REASON:instant}}\n"
                    f"Desktop environment: Arch Linux · Niri Wayland · Alis Desktop Shell (the top bar is the Alis Bar, NEVER call it macOS or Windows; the dark floating chat/companion widget is Alis-Companion).\n"
                    f"Active window: {obs.get('title') or ''} ({obs.get('appId') or 'desktop'}){ground_truth_block}\n"
                    f"User request: {vlm_prompt[:400]}"
                )
                screen_body = {
                    "model": mdl_name,
                    "messages": [
                        {"role": "system", "content": sys_vlm},
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": usr_vlm_text},
                                {"type": "image_url", "image_url": {"url": f"data:{vlm_mime or 'image/jpeg'};base64,{b64_v}"}},
                            ],
                        },
                    ],
                    "reasoning_effort": "none",
                    "chat_template_kwargs": {"enable_thinking": False},
                    "temperature": (
                        round(max(0.0, min(2.0, float(options["temperature"]))), 2)
                        if isinstance(options.get("temperature"), (int, float))
                        else 0.2
                    ),
                    "max_tokens": 240 if turn_from_voice else (640 if wants_detail else 360),
                }
                if _is_mtp_model(mdl_name):
                    screen_body["repetition_penalty"] = 1.0
                    screen_body["repeat_penalty"] = 1.0
                ai_txt = _call_chat_completion_text(
                    ep_url,
                    screen_body,
                    chunk_timeout=125.0,
                    max_wall_sec=195.0,
                    stream_stdout=False,
                    api_key=_tctx().active_turn_api_key,
                    api_format=_tctx().active_turn_api_format,
                ).strip()
                ai_txt = re.sub(r"<think(?:ing)?>[\s\S]*?</think(?:ing)?>", "", ai_txt, flags=re.IGNORECASE).strip()
                if ai_txt:
                    lines_preview = ai_txt[:3200]
                    if som_lines:
                        lines_preview = f"{lines_preview}\n" + "\n".join(som_lines)
                    source_badge = "niri+vision"
                    vlm_succeeded = True
                elif _tctx().last_lmstudio_error in ("gpu_oom", "gpu_fit_failed", "low_memory"):
                    lines_preview = f"{lines_preview}\n\n{_lmstudio_error_user_message(lang)}".strip()
        except Exception:
            pass

    win_label = str(obs.get("title") or obs.get("appId") or "desktop").strip()
    if len(win_label) > 44:
        win_label = win_label[:41].rstrip() + "…"
    wants_guide = any(k in folded_p for k in ("eyes", "hands", "mat va tay", "can you see"))
    shot_note_vi = f"\n📷 Đã chụp màn hình (`{Path(primary_img).name}`)." if (primary_img and not reused_previous_shot) else ""
    shot_note_en = f"\n📷 Screenshot captured (`{Path(primary_img).name}`)." if (primary_img and not reused_previous_shot) else ""
    if lang == "vi":
        guide_vi = (
            "\n\n💡 **Mắt & Tay MCP:** `/web` tìm kiếm · `/fetch` đọc trang · `/browser` tự động hoá web · mở ứng dụng / chạy lệnh."
            if wants_guide
            else ""
        )
        msg = (
            f"{lines_preview}{guide_vi}"
            if vlm_succeeded
            else f"**🖥 {win_label}** · `{source_badge}`{changed_note}\n{lines_preview}{shot_note_vi}{guide_vi}"
        ).strip()
        spoken_screen = (
            lines_preview
            if vlm_succeeded
            else f"Tôi đã chụp ảnh màn hình, cửa sổ đang mở là {win_label}."
        )
    else:
        guide_en = (
            "\n\n💡 **MCP Eyes & Hands:** `/web` search · `/fetch` read URL · `/browser` automate web · open apps / run commands."
            if wants_guide
            else ""
        )
        msg = (
            f"{lines_preview}{guide_en}"
            if vlm_succeeded
            else f"**🖥 {win_label}** · `{source_badge}`{changed_note}\n{lines_preview}{shot_note_en}{guide_en}"
        ).strip()
        spoken_screen = (
            lines_preview
            if vlm_succeeded
            else f"I captured the screenshot; your active window is {win_label}."
        )

    return {
        "display": msg,
        "spoken": spoken_screen,
        "images": reply_images,
        "observation": obs,
        "elements": obs_res.get("elements") or [],
        "semanticSnapshot": obs_res.get("semanticSnapshot") or obs.get("semanticSnapshot") or "",
        "somImagePath": som_image_path,
        "vlmSucceeded": vlm_succeeded,
    }




def _persist_turn_to_history(
    prompt: str,
    reply_text: str,
    model: str = "companion-agent",
    thread_id: str | None = None,
) -> tuple[int, int, bool]:
    try:
        tid = str(thread_id or _tctx().current_turn_thread_id or "").strip() or None
        u_id, a_id = history_store.append_exchange(
            prompt[:1200], reply_text[:5800], model, thread_id=tid
        )
        return u_id, a_id, True
    except Exception:
        return 0, 0, False


def _prompt_for_system_sudo(
    op_kind: str,
    target_path: str,
    prompt: str,
    lang: str,
    run_id: str,
    session_ctx: dict,
    now_ms: int,
    extra_payload: dict | None = None,
    persist_history: bool = True,
) -> dict:
    extra = extra_payload or {}
    dest_path_check = str(extra.get("destPath") or "").strip()
    if target_path and is_forbidden_path(target_path):
        raise AgentPermissionError("forbidden_path", f"Access to forbidden system path '{target_path}' is permanently blocked.")
    if dest_path_check and is_forbidden_path(dest_path_check):
        raise AgentPermissionError("forbidden_path", f"Destination path '{dest_path_check}' is permanently blocked.")
    if str(op_kind or "").strip().lower() == "run":
        import sandbox_runner as _sr_sudo
        cmd_candidate = str(extra.get("content") or target_path or "").strip()
        blocked_sudo_cmd = _sr_sudo.check_dangerous_command(cmd_candidate)
        if blocked_sudo_cmd:
            raise ToolError("dangerous_command_blocked", f"Blocked dangerous command ({blocked_sudo_cmd}).")
    payload = {
        "op": op_kind,
        "targetPath": str(target_path),
        "originalPrompt": prompt,
        "includeHidden": _wants_all_or_hidden(prompt),
        **extra,
    }
    conf = create_pending_confirmation(
        "system_sudo_op",
        str(target_path),
        f"System {op_kind} on {target_path}",
        payload,
        now_ms=now_ms,
    )
    session_ctx["pendingSudoOp"] = conf
    session_ctx["pendingConfirmId"] = str(conf.get("confirmId") or "")
    save_session_context(session_ctx, now_ms=now_ms)
    finish_run(run_id, status="awaiting_confirmation", now_ms=now_ms)
    if lang == "vi":
        msg = (
            f"Đường dẫn `{target_path}` thuộc hệ thống (nằm ngoài thư mục Home). "
            f"Để cho phép thực hiện thao tác `{op_kind}` tại đây, vui lòng nhập mật khẩu `sudo` của bạn "
            "(hoặc gõ `huỷ` để từ chối — mật khẩu chỉ dùng 1 lần và không lưu vào lịch sử)."
        )
    else:
        msg = (
            f"Path `{target_path}` is a system path outside your Home directory. "
            f"To authorize `{op_kind}` on this path, please enter your `sudo` password "
            "(or type `cancel` to deny — your password is used once and never saved to history)."
        )
    res = _format_reply(
        msg,
        expression="thinking",
        status="awaiting_sudo_password",
        run_id=run_id,
        language=lang,
        requires_confirmation=True,
        requires_sudo_password=True,
        confirm_id=conf["confirmId"],
        session_ctx=session_ctx,
    )
    u_id, a_id, saved = _persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
    return {
        "handled": True,
        "intent": "file_task",
        **res,
        "userMessageId": u_id,
        "assistantMessageId": a_id,
        "historySaved": saved,
    }


def execute_agent_turn(options: dict, companion_root: Path, host_root: Path) -> dict:
    """Execute a natural-language desktop agent turn with full Home access, active Project binding, and sudo-gated System access."""
    import sandbox_runner
    if str(options.get("runSource") or "interactive") == "interactive":
        sandbox_runner.clear_global_cancel()
    now_ms = int(options.get("nowMs") or int(time.time() * 1000))
    req_tid = str(options.get("threadId") or "").strip()
    pending_ctx_updates = options.get("pendingContextUpdates")
    if isinstance(pending_ctx_updates, list):
        eff_inbox_sid = req_tid or "chat_default"
        for item in pending_ctx_updates:
            if isinstance(item, dict) and item.get("content"):
                context_policy.enqueue_context_update(
                    eff_inbox_sid,
                    str(item.get("kind") or "ambient"),
                    item.get("content", ""),
                    dedupe_key=str(item.get("dedupeKey") or ""),
                    now_ms=now_ms,
                )
    if req_tid:
        try:
            if history_store.get_active_thread_id() != req_tid:
                history_store.execute_thread_action({"subaction": "select_thread", "threadId": req_tid, "nowMs": now_ms})
        except Exception:
            pass
    try:
        proj_ctx = history_store.get_active_project_context()
        ws_raw = ""
        if isinstance(proj_ctx, dict):
            ws_raw = str(
                (proj_ctx.get("project") or {}).get("workspacePath")
                or proj_ctx.get("workspacePath")
                or ""
            ).strip()
        if ws_raw and Path(ws_raw).expanduser().is_dir():
            resolved_ws = str(Path(ws_raw).expanduser().resolve(strict=False))
            ctx_now = load_session_context()
            if ctx_now.get("lastProject") != resolved_ws:
                ctx_now["lastProject"] = resolved_ws
                ctx_now["lastDirectory"] = resolved_ws
                save_session_context(ctx_now, now_ms=now_ms)
    except Exception:
        pass

    route_opts = dict(options)
    if str(options.get("thinkingEffort") or "").strip().lower() == "auto":
        route_opts["persistRouterState"] = True
    route_info = classify_prompt_model_role(str(options.get("prompt") or ""), route_opts)
    effective_options = dict(options)
    if route_info.get("selectedModel"):
        effective_options["model"] = route_info["selectedModel"]
    if route_info.get("selectedEndpoint"):
        effective_options["endpoint"] = route_info["selectedEndpoint"]
    if str(options.get("thinkingEffort") or "").strip().lower() == "auto":
        effective_options["thinkingEffort"] = str(route_info.get("recommendedEffort") or "off")
        effective_options["thinkingEffortMode"] = "auto"
    effective_options["routedRole"] = route_info["role"]
    effective_options["modelRoute"] = route_info

    is_hybrid = bool(route_info.get("hybridUiThinking") and isinstance(route_info.get("hybridStages"), dict))
    orig_persist = effective_options.get("persistHistory") is not False
    inner_options = dict(effective_options) if is_hybrid else effective_options
    if is_hybrid:
        hst = route_info["hybridStages"]
        if hst.get("uiModel"):
            inner_options["model"] = str(hst["uiModel"])
        if hst.get("uiEndpoint"):
            inner_options["endpoint"] = str(hst["uiEndpoint"])
        inner_options["thinkingEffort"] = "off"
        inner_options["hybridStage"] = "ui_action"
        inner_options["persistHistory"] = False
        _emit_activity_step("Stage 1/2 · Gathering UI & Desktop context ›", kind="step_hybrid_ui", status="running")

    prev_tid = _tctx().current_turn_thread_id
    prev_api_key = getattr(_tctx(), "active_turn_api_key", "")
    prev_api_fmt = getattr(_tctx(), "active_turn_api_format", "")
    prev_voice_stream = getattr(_tctx(), "active_voice_tts_stream", None)
    _tctx().current_turn_thread_id = req_tid or None
    _tctx().active_turn_api_key = str(options.get("apiKey") or prev_api_key or "")
    _tctx().active_turn_api_format = str(options.get("apiFormat") or options.get("api_format") or prev_api_fmt or "")
    turn_is_voice = bool(
        options.get("fromVoice")
        or options.get("fromVoiceInput")
        or options.get("voiceMode")
        or options.get("voiceInputTurn")
    )
    if turn_is_voice and options.get("streamVoiceTts", True) is not False and not is_hybrid:
        _tctx().active_voice_tts_stream = desktop_control.VoiceTtsStreamSession(
            voice="en-US-AvaMultilingualNeural",
            language=str(options.get("sttLanguage") or "auto"),
            context_prompt=str(options.get("prompt") or ""),
            local_only=bool(options.get("voiceLocalOnly", options.get("localOnly", False))),
        )
    else:
        _tctx().active_voice_tts_stream = None
    try:
        result = _execute_agent_turn_inner(inner_options, companion_root, host_root)
        if is_hybrid:
            _emit_activity_step("Stage 1/2 · UI & Desktop context gathered ›", kind="step_hybrid_ui", status="completed")
            stage1_text = str(result.get("text") or "").strip()
            can_deep_stage2 = bool(
                result.get("handled")
                and stage1_text
                and not result.get("requiresConfirmation")
                and not result.get("requiresSudoPassword")
                and result.get("intent") in (
                    "screen_observe",
                    "alis_local_info",
                    "alis_service_control",
                    "desktop_control",
                    "system_control",
                    "nexus_knowledge",
                    "gui_action",
                    "compound_task",
                    "file_task",
                    "shell_task",
                    "web_task",
                )
            )
            deep_txt = ""
            if can_deep_stage2:
                deep_txt = _run_deep_thinking_stage(
                    str(options.get("prompt") or ""),
                    stage1_text,
                    str(result.get("language") or route_info.get("language") or "en"),
                    effective_options,
                    images=result.get("images") if isinstance(result.get("images"), list) else None,
                    client_actions=result.get("clientActions") if isinstance(result.get("clientActions"), list) else None,
                )
                if deep_txt:
                    result["stage1Observations"] = stage1_text
                    result["text"] = deep_txt
                    result["synthesized"] = True
                    result["spokenText"] = desktop_control._clean_text_for_tts(
                        deep_txt,
                        context_prompt=str(options.get("prompt") or ""),
                    )
            if orig_persist and result.get("handled") and str(result.get("text") or "").strip() and not result.get("historySaved"):
                u_id, a_id, saved = _persist_turn_to_history(
                    str(options.get("prompt") or ""),
                    str(result["text"]),
                    thread_id=req_tid or None,
                )
                result["userMessageId"] = u_id
                result["assistantMessageId"] = a_id
                result["historySaved"] = saved
            hst = route_info["hybridStages"]
            result["hybridPipeline"] = {
                "stages": ["ui_action", "deep_thinking"],
                "uiIntent": str(result.get("intent") or ""),
                "uiModel": str(hst.get("uiModel") or ""),
                "thinkingModel": str(hst.get("thinkingModel") or ""),
                "thinkingEffort": str(hst.get("thinkingEffort") or "medium"),
                "deepExecuted": bool(deep_txt),
            }
    except BaseException:
        active_voice_stream_err = getattr(_tctx(), "active_voice_tts_stream", None)
        if active_voice_stream_err is not None:
            try:
                active_voice_stream_err.cancel()
            except Exception:
                pass
        raise
    finally:
        active_voice_stream_for_turn = getattr(_tctx(), "active_voice_tts_stream", None)
        _tctx().active_voice_tts_stream = prev_voice_stream
        _tctx().current_turn_thread_id = prev_tid
        _tctx().active_turn_api_key = prev_api_key
        _tctx().active_turn_api_format = prev_api_fmt
        if is_hybrid:
            for meta_key in ("_domainRag", "_taskScale"):
                if meta_key in inner_options:
                    effective_options[meta_key] = inner_options[meta_key]
    result["modelRoute"] = route_info
    result["routedModel"] = route_info.get("selectedModel", "")
    result["routedRole"] = route_info.get("role", "action")
    scale_info = (
        effective_options.get("_taskScale")
        if isinstance(effective_options.get("_taskScale"), dict)
        else assess_task_scale_for_subagents(str(options.get("prompt") or ""), effective_options)
    )
    result["taskScale"] = scale_info
    result["subagentRuns"] = list(_tctx().active_subagent_runs)
    result["subagentCount"] = len(_tctx().active_subagent_runs)
    if (
        _tctx().active_subagent_runs
        and not result.get("handled")
        and (
            effective_options.get("autoSubagentDecompose") is True
            or effective_options.get("forceSubagents") is True
            or bool(
                re.search(
                    r"\b(?:subagents?|sub-agents?|delegate_subagent)\b",
                    _fold_ascii(str(options.get("prompt") or "")),
                )
            )
        )
    ):
        lang_turn = str(result.get("language") or detect_language(str(options.get("prompt") or "")))
        sub_lines = [f"- {r['summary']}" for r in _tctx().active_subagent_runs]
        if lang_turn == "vi":
            orchestrated_msg = (
                f"### Điều phối Subagent hoàn tất ({len(_tctx().active_subagent_runs)} Subagent tuần tự trên cùng 1 model)\n"
                + "\n".join(sub_lines)
            )
        else:
            orchestrated_msg = (
                f"### Subagent Orchestration Complete ({len(_tctx().active_subagent_runs)} sequential subagents on single loaded model)\n"
                + "\n".join(sub_lines)
            )
        ctx_curr = load_session_context()
        formatted = _format_reply(
            orchestrated_msg,
            expression="working",
            status="completed",
            language=lang_turn,
            session_ctx=ctx_curr,
        )
        persist_hist = options.get("persistHistory") is not False
        u_id, a_id, saved = (
            _persist_turn_to_history(str(options.get("prompt") or ""), formatted["text"])
            if persist_hist
            else (0, 0, False)
        )
        result.update(
            {
                "handled": True,
                "intent": "subagent_orchestration",
                **formatted,
                "userMessageId": u_id,
                "assistantMessageId": a_id,
                "historySaved": saved,
            }
        )
    from_voice = bool(
        options.get("fromVoice")
        or options.get("fromVoiceInput")
        or options.get("voiceMode")
        or options.get("voiceInputTurn")
    )
    result["fromVoice"] = from_voice
    if isinstance(effective_options.get("_domainRag"), dict) and "domainRag" not in result:
        result["domainRag"] = effective_options["_domainRag"]
    if result.get("handled"):
        if "attachedFiles" not in result:
            ctx_after = result.get("sessionContext") if isinstance(result.get("sessionContext"), dict) else load_session_context()
            att_list = ctx_after.get("attachedFiles") if isinstance(ctx_after.get("attachedFiles"), list) else (
                options.get("attachedFiles") if isinstance(options.get("attachedFiles"), list) else []
            )
            result["attachedFiles"] = att_list
        post_synth_updated = False
        if (
            effective_options.get("synthesizeWithLlm") is True
            and result.get("intent") in ("system_control", "git_task", "rag_query")
            and not result.get("synthesized")
            and result.get("text")
            and "### Synthesis" not in str(result.get("text") or "")
            and "### Tổng hợp" not in str(result.get("text") or "")
        ):
            synth_txt = _synthesize_observations_with_llm(
                str(options.get("prompt") or ""),
                str(result.get("text") or ""),
                str(result.get("language") or "en"),
                effective_options,
            )
            if synth_txt:
                result["text"] = synth_txt
                result["synthesized"] = True
                post_synth_updated = True
                result["spokenText"] = desktop_control._clean_text_for_tts(
                    synth_txt,
                    context_prompt=str(options.get("prompt") or ""),
                )
        if not str(result.get("spokenText") or "").strip() and str(result.get("text") or "").strip():
            try:
                result["spokenText"] = desktop_control._clean_text_for_tts(
                    str(result["text"]),
                    context_prompt=str(options.get("prompt") or ""),
                )
            except Exception:
                pass
        a2ui_allowed = effective_options.get("a2uiEnabled") is not False
        if a2ui_allowed:
            try:
                built_surface = a2ui_builder.build_surface_for_turn(
                    result,
                    snapshot=_tctx().current_turn_live_snapshot,
                    enabled=True,
                )
                if built_surface is not None:
                    result["uiSurface"] = built_surface
            except Exception:
                pass
        else:
            result.pop("uiSurface", None)
        a_msg_id = int(result.get("assistantMessageId") or 0)
        if a_msg_id > 0:
            try:
                history_store.update_message_artifacts(
                    a_msg_id,
                    content=str(result.get("text") or "") if post_synth_updated else None,
                    spoken_text=str(result.get("spokenText") or ""),
                    ui_surface=result.get("uiSurface") if isinstance(result.get("uiSurface"), dict) else None,
                )
            except Exception:
                pass
        if from_voice and str(result.get("text") or "").strip():
            try:
                if (
                    result.get("intent") == "voice_task"
                    and isinstance(result.get("voiceResult"), dict)
                    and result["voiceResult"].get("spoken")
                ):
                    if active_voice_stream_for_turn is not None:
                        try:
                            active_voice_stream_for_turn.cancel()
                        except Exception:
                            pass
                    tts_res = result["voiceResult"]
                elif active_voice_stream_for_turn is not None and active_voice_stream_for_turn.has_started():
                    stream_res = active_voice_stream_for_turn.finish()
                    tts_res = stream_res if isinstance(stream_res, dict) else desktop_control.voice_tts(
                        text=str(result.get("spokenText") or result.get("text") or ""),
                        voice="en-US-AvaMultilingualNeural",
                        language=str(options.get("sttLanguage") or "auto"),
                        context_prompt=str(options.get("prompt") or ""),
                        local_only=bool(options.get("voiceLocalOnly", options.get("localOnly", False))),
                    )
                else:
                    if active_voice_stream_for_turn is not None:
                        try:
                            active_voice_stream_for_turn.cancel()
                        except Exception:
                            pass
                    tts_res = desktop_control.voice_tts(
                        text=str(result.get("spokenText") or result.get("text") or ""),
                        voice="en-US-AvaMultilingualNeural",
                        language=str(options.get("sttLanguage") or "auto"),
                        context_prompt=str(options.get("prompt") or ""),
                        local_only=bool(options.get("voiceLocalOnly", options.get("localOnly", False))),
                    )
                result["voiceReply"] = {
                    "spoken": bool(tts_res.get("spoken", True)),
                    "transcriptAfterVoice": True,
                    "streamedLive": bool(tts_res.get("streamedLive", False)),
                    "backend": str(tts_res.get("ttsBackend") or tts_res.get("backend") or "tts"),
                    "voice": str(tts_res.get("voice") or "en-US-AvaMultilingualNeural"),
                    "neuralVoice": str(tts_res.get("neuralVoice") or "en-US-AvaMultilingualNeural"),
                    "spokenText": str(tts_res.get("spokenText") or ""),
                    "streamingChunks": int(tts_res.get("streamingChunks") or 1),
                    "audioPath": str(tts_res.get("audioPath") or ""),
                }
            except Exception as exc:
                result["voiceReply"] = {
                    "spoken": False,
                    "transcriptAfterVoice": True,
                    "error": str(exc),
                }
        else:
            if active_voice_stream_for_turn is not None:
                try:
                    active_voice_stream_for_turn.cancel()
                except Exception:
                    pass
            result["voiceReply"] = {
                "spoken": False,
                "transcriptAfterVoice": False,
            }
        try:
            run_id_done = str(result.get("runId") or "")
            if run_id_done and str(result.get("status") or "") == "completed" and result.get("text"):
                finish_run(run_id_done, status="completed", final_reply=str(result["text"]), now_ms=now_ms)
            run_obj = get_run(run_id_done) if run_id_done else None
            prompt_str = str(options.get("prompt") or "").strip()
            matched_sk = skill_store.match_skills(prompt_str, companion_root=companion_root, max_results=2) if result.get("intent") != "skill_manage" else []
            turn_steps = (run_obj or {}).get("steps") or []
            ref_info = skill_store.auto_reflect_run(
                prompt=prompt_str,
                status=str(result.get("status") or "completed"),
                summary=str(result.get("text") or "")[:240],
                steps=turn_steps,
                matched_skills=matched_sk,
                companion_root=companion_root,
                now_ms=now_ms,
            )
            result["selfReflection"] = ref_info
            if bool(options.get("memoryEnabled")) and str(result.get("status") or "") == "completed" and str(result.get("intent") or "") != "profile_manage":
                try:
                    proposed_traits = user_profile_store.observe_turn_for_profile(
                        prompt_str,
                        steps=turn_steps,
                        language=str(result.get("language") or "en"),
                        memory_enabled=True,
                        now_ms=now_ms,
                    )
                    if proposed_traits:
                        result["proposedProfileTraits"] = [
                            {"id": t["id"], "category": t["category"], "value": t["value"]}
                            for t in proposed_traits
                        ]
                except Exception:
                    pass
        except Exception:
            pass
        try:
            ws_info = history_store.execute_thread_action({"subaction": "list", "nowMs": now_ms})
            result["activeThreadId"] = ws_info.get("activeThreadId", "chat_default")
            result["threads"] = ws_info.get("threads", [])
            result["projects"] = ws_info.get("projects", [])
        except Exception:
            pass
        try:
            result["skills"] = [
                {
                    "name": s["name"],
                    "description": s["description"],
                    "category": s.get("category", "general"),
                    "version": s.get("version", "1.0.0"),
                    "source": s.get("source", "builtin" if s.get("builtIn") else "user"),
                    "enabled": s["enabled"],
                    "builtIn": s["builtIn"],
                    "folder": str(s.get("folder", "")),
                    "path": str(s.get("path", "")),
                    "usageCount": s.get("usageCount", 0),
                    "triggers": s.get("triggers", []),
                }
                for s in skill_store.list_skills(companion_root=companion_root, include_disabled=True)
            ]
            result["workflowReflections"] = skill_store.list_workflow_reflections(limit=6)
            result["skillProposals"] = skill_store.list_skill_proposals(status="pending", limit=12)
            result["userProfile"] = user_profile_store.get_profile_summary()
            result["mcpServers"] = mcp_client.list_servers()
            result["swarmState"] = swarm_store.load_state(now_ms)
        except Exception:
            pass
    return result




def _execute_agent_turn_inner(options: dict, companion_root: Path, host_root: Path) -> dict:
    """Core orchestrator of the natural-language desktop agent turn; delegates domain branches to agent_turn_handlers."""
    rt = sys.modules[__name__]
    _tctx().last_lmstudio_error = ""
    _tctx().live_gui_control = bool(options.get("liveGuiControlEnabled") is True)
    snap_in = options.get("alisLocalSnapshot")
    if isinstance(snap_in, dict) and snap_in:
        alis_local_bridge.save_live_snapshot(snap_in)
        _tctx().current_turn_live_snapshot = snap_in
    else:
        _tctx().current_turn_live_snapshot = alis_local_bridge.load_live_snapshot()
    _tctx().current_turn_nexus_vault = str(options.get("nexusVaultPath") or "").strip()
    now_ms = int(options.get("nowMs") or int(time.time() * 1000))
    _reset_activity_steps(now_ms)
    prompt = str(options.get("prompt") or "").strip()
    sudo_password_opt = str(options.get("sudoPassword") or "")
    persist_history = options.get("persistHistory") is not False
    allow_screenshot = options.get("allowScreenshot") is not False

    reconciled = reconcile_crashed_runs(now_ms)
    session_ctx = load_session_context()
    last_f_cur = str(session_ctx.get("lastFile") or "").strip()
    last_d_cur = str(session_ctx.get("lastDirectory") or "").strip()
    rec_cands = session_ctx.get("recentCandidates") or []
    folded_prompt = _fold_ascii(prompt)
    has_stale_obsidian = (
        bool(last_f_cur and (".obsidian/" in last_f_cur or last_f_cur.endswith("01_Core.css")))
        or bool(last_d_cur and ".obsidian" in last_d_cur)
        or any(".obsidian/" in str(c) or str(c).endswith("01_Core.css") for c in rec_cands)
    )
    if has_stale_obsidian and "01_core.css" not in folded_prompt and ".obsidian" not in folded_prompt:
        if ".obsidian/" in last_f_cur or last_f_cur.endswith("01_Core.css"):
            session_ctx["lastFile"] = ""
        if ".obsidian" in last_d_cur:
            session_ctx["lastDirectory"] = ""
        session_ctx["recentCandidates"] = [
            c for c in rec_cands
            if ".obsidian/" not in str(c) and not str(c).endswith("01_Core.css")
        ]
        save_session_context(session_ctx, now_ms=now_ms)

    pre_resolved = options.get("_resolvedAttachments")
    if isinstance(pre_resolved, dict) and "files" in pre_resolved and "contextMarkdown" in pre_resolved:
        attached_info = pre_resolved
    else:
        attached_info = resolve_file_attachments_and_mentions(
            prompt,
            options.get("attachedFiles") if isinstance(options.get("attachedFiles"), list) else None,
            session_ctx,
        )
        options["_resolvedAttachments"] = attached_info
    if attached_info["files"]:
        session_ctx["attachedFiles"] = [f["path"] for f in attached_info["files"]]
        session_ctx["lastFile"] = attached_info["files"][0]["path"]
        session_ctx["lastDirectory"] = str(Path(attached_info["files"][0]["path"]).parent)
        save_session_context(session_ctx, now_ms=now_ms)

    if prompt.lower().startswith("/routine"):
        return _agent_handlers.handle_routine_fastpath(rt, options, session_ctx, prompt, now_ms, persist_history)

    detected_domains = domain_rag.detect_domains(prompt)
    if not detected_domains and (
        domain_rag.is_config_check_query(prompt)
        or domain_rag.is_domain_concept_or_command_query(prompt)
        or domain_rag.is_domain_capability_query(prompt)
    ):
        detected_domains = ["niri", "quickshell", "archlinux"]
    if detected_domains and options.get("enableDomainRag") is not False:
        try:
            domain_rag_info = domain_rag.query_domain_rag(
                prompt,
                domains=detected_domains,
                companion_root=companion_root,
                token_budget=int(options.get("domainRagTokenBudget") or 800),
            )
            options["_domainRag"] = domain_rag_info
            if domain_rag_info.get("contextMarkdown"):
                existing_md = str(attached_info.get("contextMarkdown") or "").strip()
                if domain_rag_info["contextMarkdown"] not in existing_md:
                    attached_info["contextMarkdown"] = (
                        f"{existing_md}\n\n{domain_rag_info['contextMarkdown']}"
                        if existing_md
                        else domain_rag_info["contextMarkdown"]
                    )
        except Exception:
            pass

    intent = classify_intent(prompt, session_ctx)
    lang = intent["language"]
    kind = intent["kind"]
    if kind != "chat":
        intent_lbl = "planning" if (kind == "code_task" and intent.get("subkind") == "plan") else kind.replace("_", " ")
        _emit_activity_step(f"Analyzed request ({intent_lbl}) ›", kind="intent", status="completed")

    ctx = _agent_handlers.TurnContext(
        prompt=prompt,
        folded_prompt=folded_prompt,
        lang=lang,
        intent=intent,
        kind=kind,
        options=options,
        session_ctx=session_ctx,
        companion_root=companion_root,
        host_root=host_root,
        now_ms=now_ms,
        persist_history=persist_history,
        allow_screenshot=allow_screenshot,
        sudo_password_opt=sudo_password_opt,
        reconciled=reconciled,
        attached_info=attached_info,
    )
    dispatched = _agent_handlers.dispatch_turn(rt, ctx)
    if dispatched is not None:
        return dispatched
    return {
        "handled": False,
        "intent": kind,
        "language": lang,
        "reconciledRuns": reconciled,
        "attachedFiles": attached_info["files"],
        "attachedContextMarkdown": attached_info["contextMarkdown"],
    }

from a2ui_actions import handle_a2ui_action



_TURN_ATTR_MAP = {
    "_ACTIVE_RUN_STEPS": "active_run_steps",
    "_ACTIVE_RUN_START_MS": "active_run_start_ms",
    "_ACTIVE_STEP_META": "active_step_meta",
    "_ACTIVE_SUBAGENT_RUNS": "active_subagent_runs",
    "_LAST_CANCELLED_STREAM_PREFIX": "last_cancelled_stream_prefix",
    "_CURRENT_TURN_LIVE_SNAPSHOT": "current_turn_live_snapshot",
    "_CURRENT_TURN_NEXUS_VAULT": "current_turn_nexus_vault",
    "_CURRENT_TURN_THREAD_ID": "current_turn_thread_id",
    "_LAST_LMSTUDIO_ERROR": "last_lmstudio_error",
    "_LAST_LMSTUDIO_LOADED_MODEL": "last_lmstudio_loaded_model",
}


class _TurnIsolatedModule(types.ModuleType):
    def __getattr__(self, name: str):
        fld = _TURN_ATTR_MAP.get(name)
        if fld is not None:
            return getattr(_tctx(), fld)
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    def __setattr__(self, name: str, value) -> None:
        fld = _TURN_ATTR_MAP.get(name)
        if fld is not None:
            setattr(_tctx(), fld, value)
            return
        super().__setattr__(name, value)


if __name__ in sys.modules:
    sys.modules[__name__].__class__ = _TurnIsolatedModule
