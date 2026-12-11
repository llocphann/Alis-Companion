"""Subagent roles, task-scale assessment, and swarm mission orchestration for Alis-Companion."""
from __future__ import annotations

import concurrent.futures
import contextvars
import json
from pathlib import Path
import re
import sys
import threading
import time

from agent_intent import _extract_path_from_text, _fold_ascii, detect_language, is_hypothetical_or_negated
from agent_tool_schemas import AGENT_TOOL_SCHEMAS
import code_tools
from code_tools import build_repo_map
import domain_rag
from run_store import cancel_active_runs, load_session_context
import swarm_store
from swarm_store import SwarmStoreError


_SUBAGENT_LOCK = threading.RLock()
_SUBAGENT_MAX_SUMMARY_CHARS = 1200


def _resolve_rt(rt_mod=None):
    if rt_mod is not None:
        return rt_mod
    return sys.modules.get("agent_runtime")


SUBAGENT_ROLES: dict[str, dict] = {
    "researcher": {
        "role": "researcher",
        "title": "Researcher",
        "subtitle": "Explorer / Researcher",
        "enable_thinking": False,
        "temperature": 0.2,
        "status_summary": "Gathering context...",
        "allowed_tools": (
            "code_search",
            "read_file",
            "read_spill",
            "domain_rag",
            "web_search",
            "system_status",
            "inspect_user_configuration",
            "file_inspect",
            "code_inspect",
            "rag_search",
            "web_fetch",
            "system_telemetry",
            "git_inspect",
            "alis_live_state",
            "nexus_knowledge",
        ),
        "system_prompt": (
            "You are Companion Subagent [Researcher] (Explorer / Researcher). "
            "Operate in an isolated context window using read/search/RAG/status tools only. "
            "Gather relevant facts, file paths, and configuration state, and return a compact summary (<= 1200 chars) without raw file dumps."
        ),
    },
    "planner": {
        "role": "planner",
        "title": "Planner",
        "subtitle": "Architect / Planner",
        "enable_thinking": True,
        "temperature": 0.5,
        "status_summary": "Planning execution steps...",
        "allowed_tools": (
            "code_search",
            "read_file",
            "read_spill",
            "domain_rag",
            "file_inspect",
            "code_inspect",
            "rag_search",
        ),
        "system_prompt": (
            "You are Companion Subagent [Planner] (Architect / Planner). "
            "Analyze the requirements and research findings in an isolated context window and produce a concise, ordered execution checklist (<= 1200 chars)."
        ),
    },
    "executor": {
        "role": "executor",
        "title": "Executor",
        "subtitle": "Action / Document / Code Worker",
        "enable_thinking": False,
        "temperature": 0.3,
        "status_summary": "Executing task actions...",
        "allowed_tools": (
            "edit_file",
            "write_file",
            "create_document",
            "convert_document",
            "run_command",
            "desktop_control",
            "file_inspect",
            "read_spill",
            "file_mutate",
            "code_inspect",
            "shell_run",
            "skill_run",
        ),
        "system_prompt": (
            "You are Companion Subagent [Executor] (Action / Document / Code Worker). "
            "Execute concrete file, code, document, command, or desktop actions cleanly and return a compact execution receipt (<= 1200 chars)."
        ),
    },
    "coder": {
        "role": "coder",
        "title": "Coder",
        "subtitle": "Action / Document / Code Worker",
        "enable_thinking": False,
        "temperature": 0.3,
        "status_summary": "Implementing code and document changes...",
        "allowed_tools": (
            "edit_file",
            "write_file",
            "create_document",
            "convert_document",
            "run_command",
            "desktop_control",
            "file_inspect",
            "read_spill",
            "file_mutate",
            "code_inspect",
            "shell_run",
            "skill_run",
        ),
        "system_prompt": (
            "You are Companion Subagent [Coder] (Action / Document / Code Worker). "
            "Implement surgical code or document changes in an isolated context window and return a compact summary (<= 1200 chars)."
        ),
    },
    "verifier": {
        "role": "verifier",
        "title": "Verifier",
        "subtitle": "QA / Verifier",
        "enable_thinking": False,
        "temperature": 0.2,
        "status_summary": "Cross-verifying output...",
        "allowed_tools": (
            "read_file",
            "read_spill",
            "code_search",
            "system_status",
            "inspect_user_configuration",
            "file_inspect",
            "code_inspect",
            "system_telemetry",
            "git_inspect",
        ),
        "system_prompt": (
            "You are Companion Subagent [Verifier] (QA / Verifier). "
            "Independently cross-verify outputs, file readbacks, syntax, security/permissions, and configuration state in an isolated context window and return a concise verification summary (<= 1200 chars)."
        ),
    },
}

SUBAGENT_EFFICIENCY_CRITERIA: tuple[str, ...] = (
    "cross_verification",
    "parallel_discovery",
    "privilege_isolation",
    "context_isolation",
    "cognitive_separation",
)

_PRIVILEGED_MUTATE_EXEC_TOOLS: frozenset[str] = frozenset({
    "file_mutate",
    "edit_file",
    "write_file",
    "create_document",
    "convert_document",
    "shell_run",
    "run_command",
    "exec",
    "desktop_control",
    "process_manage",
    "file_receipt_rollback",
})

_SUBAGENT_ROLE_ALIASES: dict[str, str] = {
    "explorer": "researcher",
    "research": "researcher",
    "investigator": "researcher",
    "architect": "planner",
    "plan": "planner",
    "action": "executor",
    "worker": "executor",
    "document": "executor",
    "code": "coder",
    "developer": "coder",
    "qa": "verifier",
    "test": "verifier",
    "validator": "verifier",
}


def _normalize_subagent_role(role: str) -> str:
    raw = str(role or "researcher").strip().lower()
    if raw in SUBAGENT_ROLES:
        return raw
    return _SUBAGENT_ROLE_ALIASES.get(raw, "researcher")


_SUBAGENT_EXTRA_TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a file or inspect a directory within permitted scope.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "code_search",
            "description": "Search workspace source code or build a compact repository map.",
            "parameters": {
                "type": "object",
                "properties": {
                    "workspace": {"type": "string"},
                    "query": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "domain_rag",
            "description": "Query the 3-Stage Domain RAG knowledge base (Niri, Quickshell, Arch Linux).",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "system_status",
            "description": "Check Linux system status and telemetry (CPU, RAM, disk, battery, thermals).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_user_configuration",
            "description": "Inspect user Niri, Quickshell, and Alis configuration files.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Edit an existing file or create a file with syntax validation and rollback receipt.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                    "searchText": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write content to a file within permitted workspace scope.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_document",
            "description": "Create a formatted document (.md, .txt, .pdf, .docx, .xlsx, .pptx, .html).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "convert_document",
            "description": "Convert a document from sourcePath to destPath.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sourcePath": {"type": "string"},
                    "destPath": {"type": "string"},
                },
                "required": ["sourcePath", "destPath"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run a shell command within permitted workspace scope.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "cwd": {"type": "string"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "alis_live_state",
            "description": "Inspect live Alis shell, weather, music, schedule, notifications, and integration state.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string"},
                    "query": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "nexus_knowledge",
            "description": "Search, read, or summarize notes and collections inside the Nexus/Obsidian Vault.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["search", "read", "overview", "journal", "finance", "collections"]},
                    "query": {"type": "string"},
                    "path": {"type": "string"},
                },
            },
        },
    },
]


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
    rt_mod=None,
) -> dict:
    _rt = _resolve_rt(rt_mod)
    """Execute a specialist Subagent sequentially on the single loaded local model in an isolated context window."""
    import concurrent.futures

    ctx = dict(session_ctx if isinstance(session_ctx, dict) else _rt.load_session_context())
    inherited_opts = ctx.get("_activeTurnOptions") if isinstance(ctx.get("_activeTurnOptions"), dict) else {}
    opts = {**inherited_opts, **dict(options or {})}
    role_key = _normalize_subagent_role(role)
    role_spec = SUBAGENT_ROLES[role_key]
    role_title = str(role_spec["title"])
    task_str = str(task or "").strip()
    hint_str = str(context_hint or "").strip()
    comp_root = Path(companion_root).resolve(strict=False) if companion_root else Path(__file__).resolve().parents[2]
    ts_ms = int(now_ms or int(time.time() * 1000))
    idx = max(1, int(subagent_index or (len(_rt._tctx().active_subagent_runs) + 1)))
    tot = max(idx, int(subagent_total or idx))

    allowed_set = set(role_spec["allowed_tools"])
    read_only_role = role_key in ("researcher", "planner", "verifier")
    blocked_tools: list[str] = []

    req_tool_list = (
        list(requested_tools)
        if isinstance(requested_tools, (list, tuple, set))
        else (list(opts.get("requestedTools")) if isinstance(opts.get("requestedTools"), (list, tuple, set)) else [])
    )
    for rt in req_tool_list:
        rt_name = str(rt or "").strip()
        if not rt_name:
            continue
        if (
            rt_name == "delegate_subagent"
            or rt_name not in allowed_set
            or (read_only_role and rt_name in _PRIVILEGED_MUTATE_EXEC_TOOLS)
        ):
            if rt_name not in blocked_tools:
                blocked_tools.append(rt_name)

    route_meta = opts.get("modelRoute") if isinstance(opts.get("modelRoute"), dict) else {}
    with _SUBAGENT_LOCK:
        pinned_model = (
            _rt._tctx().last_lmstudio_loaded_model
            or str(opts.get("model") or opts.get("selectedModel") or route_meta.get("selectedModel") or "").strip()
            or "qwen3.5-9b-uncensored-hauhaucs-aggressive"
        )
    t0_ms = int(time.time() * 1000)
    # Strictly reuse the single loaded model; never load a second LLM into VRAM/GTT
    pinned_endpoint = str(
        opts.get("endpoint")
        or opts.get("selectedEndpoint")
        or route_meta.get("selectedEndpoint")
        or ""
    ).strip()

    with _SUBAGENT_LOCK:
        running_prog = _rt._emit_subagent_progress(
            role_key,
            index=idx,
            total=tot,
            summary=str(role_spec["status_summary"]),
            status="running",
        )
    running_label = str(running_prog["current"])

    # Isolated context window: fresh [system, user] messages list without main chat history bloat
    sub_sys = str(role_spec["system_prompt"])
    sub_user = f"Subtask [{role_title}]: {task_str[:900]}"
    if hint_str:
        sub_user = f"{sub_user}\n\nContext Hint:\n{hint_str[:600]}"
    sub_messages: list[dict] = [
        {"role": "system", "content": sub_sys},
        {"role": "user", "content": sub_user},
    ]

    role_tool_schemas: list[dict] = []
    _seen_sub_tools: set[str] = set()
    for schema in (AGENT_TOOL_SCHEMAS + _SUBAGENT_EXTRA_TOOL_SCHEMAS):
        t_schema_name = str(schema.get("function", {}).get("name") or "")
        if (
            t_schema_name
            and t_schema_name not in _seen_sub_tools
            and t_schema_name in allowed_set
            and t_schema_name != "delegate_subagent"
            and not (read_only_role and t_schema_name in _PRIVILEGED_MUTATE_EXEC_TOOLS)
        ):
            _seen_sub_tools.add(t_schema_name)
            role_tool_schemas.append(schema)

    sub_steps: list[dict] = []
    findings: list[str] = []
    parallel_io_used = False
    local_ctx = dict(ctx) if isinstance(ctx, dict) else {}
    workspace = str(local_ctx.get("lastProject") or local_ctx.get("lastDirectory") or comp_root)

    if blocked_tools:
        sub_steps.append({"tool": "privilege_guard", "blockedTools": list(blocked_tools)})
        findings.append(
            f"Privilege isolation enforced for [{role_title}]: blocked disallowed tool(s) ({', '.join(blocked_tools)})."
        )

    # Bounded multi-step LLM tool loop on the pinned model (up to subagentMaxTurns, default 3)
    max_sub_turns = max(1, min(3, int(opts.get("subagentMaxTurns") or 3)))
    sub_turns_used = 0
    if (
        pinned_endpoint
        and (pinned_endpoint.startswith("http://") or pinned_endpoint.startswith("https://"))
        and opts.get("useSubagentLlm") is not False
    ):
        for sub_turn in range(1, max_sub_turns + 1):
            sub_turns_used = sub_turn
            llm_turn = _rt._call_local_model_tool_turn(
                endpoint_url=pinned_endpoint,
                model_name=pinned_model,
                system_prompt=sub_sys,
                user_prompt=sub_user,
                enable_thinking=bool(role_spec["enable_thinking"]),
                in_chat_directive="",
                mtp_active=route_meta.get("mtpActive") if "mtpActive" in route_meta else None,
                messages=sub_messages,
                temperature=float(role_spec["temperature"]),
                tools=role_tool_schemas,
                provider=str(opts.get("provider") or route_meta.get("provider") or ""),
                context_window=opts.get("contextWindow"),
                turn_idx=sub_turn,
                api_key=str(opts.get("apiKey") or getattr(_rt._tctx(), "active_turn_api_key", "") or ""),
                api_format=str(opts.get("apiFormat") or opts.get("api_format") or getattr(_rt._tctx(), "active_turn_api_format", "") or ""),
            )
            if not isinstance(llm_turn, dict):
                break
            tcs = llm_turn.get("toolCalls") or []
            llm_txt = str(llm_turn.get("text") or "").strip()
            if not tcs:
                if llm_txt:
                    findings.append(llm_txt[:700])
                break

            limited_tcs = list(tcs[:2])
            sub_messages.append({
                "role": "assistant",
                "content": llm_txt or "",
                "tool_calls": [
                    {
                        "id": str(tc.get("toolCallId") or f"sub_t{sub_turn}_{i + 1}"),
                        "type": "function",
                        "function": {
                            "name": str(tc.get("name") or ""),
                            "arguments": json.dumps(tc.get("args") or {}, ensure_ascii=False),
                        },
                    }
                    for i, tc in enumerate(limited_tcs)
                ],
            })
            for i, tc in enumerate(limited_tcs):
                tc_id = str(tc.get("toolCallId") or f"sub_t{sub_turn}_{i + 1}")
                tc_name = str(tc.get("name") or "").strip()
                if not tc_name:
                    obs_msg = "[empty tool name]"
                elif (
                    tc_name == "delegate_subagent"
                    or tc_name not in allowed_set
                    or (read_only_role and tc_name in _PRIVILEGED_MUTATE_EXEC_TOOLS)
                ):
                    if tc_name not in blocked_tools:
                        blocked_tools.append(tc_name)
                    sub_steps.append({"tool": tc_name, "status": "blocked_privilege_isolation"})
                    obs_msg = f"[{tc_name} blocked by {role_title} privilege isolation]"
                else:
                    try:
                        obs = _rt._execute_llm_tool_call(tc, local_ctx, comp_root, ts_ms)
                        sub_steps.append({"tool": tc_name, "status": "completed", "observation": obs[:360]})
                        findings.append(f"[{tc_name}] {obs[:360]}")
                        obs_msg = obs[:2400]
                    except Exception as exc:
                        obs_err = f"[{tc_name} error: {exc}]"
                        sub_steps.append({"tool": tc_name, "status": "failed", "error": str(exc)[:200]})
                        findings.append(obs_err[:360])
                        obs_msg = obs_err
                sub_messages.append({
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "name": tc_name or "unknown",
                    "content": obs_msg,
                })
            if sub_turn == max_sub_turns and llm_txt:
                findings.append(llm_txt[:700])

    # Deterministic role-scoped local execution/context gathering so subagents always return grounded compact summaries
    if not findings or (len(findings) == 1 and blocked_tools):
        if role_key == "researcher":
            combined_q = f"{task_str} {hint_str}".strip()
            doms = domain_rag.detect_domains(combined_q)
            if not doms and domain_rag.is_config_check_query(combined_q):
                doms = ["niri", "quickshell"]
            cand_path = _extract_path_from_text(combined_q, local_ctx)

            def _io_domain_rag() -> tuple[dict | None, str]:
                if not doms:
                    return None, ""
                try:
                    drag = domain_rag.query_domain_rag(
                        task_str,
                        domains=doms,
                        companion_root=comp_root,
                        token_budget=260,
                    )
                    dom_chunks = (
                        (drag.get("canonicalChunks") or []) + (drag.get("personalChunks") or [])
                        or (drag.get("chunks") or [])
                    )
                    snippets = [c.get("title") or c.get("source") or "" for c in dom_chunks[:3]]
                    msg_s = (
                        f"Domain RAG ({', '.join(doms)}): matched {len(dom_chunks)} reference(s)"
                        + (f" ({', '.join(s for s in snippets if s)})" if any(snippets) else "")
                    )
                    return {"tool": "domain_rag", "domains": doms}, msg_s
                except Exception:
                    return None, ""

            def _io_read_target() -> tuple[dict | None, str]:
                if not (cand_path and Path(cand_path).exists()):
                    return None, ""
                p_obj = Path(cand_path)
                if p_obj.is_file():
                    try:
                        info = code_tools.read_file(p_obj, max_chars=420)
                        preview = re.sub(r"\s+", " ", str(info.get("text") or "").strip())[:320]
                        return {"tool": "read_file", "targetPath": str(p_obj)}, f"Inspected `{p_obj.name}`: {preview}"
                    except Exception:
                        return {"tool": "read_file", "targetPath": str(p_obj)}, f"Located target file `{p_obj}`."
                return {"tool": "read_file", "targetPath": str(p_obj)}, f"Inspected directory `{p_obj}`."

            def _io_repo_map() -> tuple[dict | None, str]:
                try:
                    rmap = build_repo_map(workspace, token_budget=180)
                    top_entries = ", ".join(f"`{e['file']}`" for e in (rmap.get("entries") or [])[:4])
                    msg_s = (
                        f"Workspace `{Path(workspace).name}` context: {rmap.get('fileCount', 0)} files indexed"
                        + (f" (key files: {top_entries})." if top_entries else ".")
                    )
                    return {"tool": "code_search", "workspace": workspace}, msg_s
                except Exception:
                    return None, ""

            # Parallel I/O discovery across independent read-only sources via ThreadPoolExecutor
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                fut_rag = pool.submit(_io_domain_rag)
                fut_file = pool.submit(_io_read_target)
                fut_repo = pool.submit(_io_repo_map)
                io_results = [fut_rag.result(), fut_file.result(), fut_repo.result()]
            parallel_io_used = True
            for step_meta, msg_s in io_results:
                if step_meta and msg_s:
                    sub_steps.append(step_meta)
                    findings.append(msg_s)
            if not findings:
                findings.append(f"Gathered context for: {task_str[:240]}")
        elif role_key == "planner":
            sub_steps.append({"tool": "plan_checklist", "task": task_str[:120]})
            findings.append(
                f"Execution Plan for '{task_str[:160]}':\n"
                "1. Validate scope, target files, and configuration constraints.\n"
                "2. Execute targeted changes with backward compatibility.\n"
                "3. Cross-verify output integrity and state readback."
            )
        elif role_key in ("executor", "coder"):
            sub_steps.append({"tool": "action_prepare", "task": task_str[:120]})
            findings.append(
                f"Prepared & scoped concrete {role_title.lower()} actions for '{task_str[:200]}'"
                + (f" (context: {hint_str[:180]})" if hint_str else "")
                + "."
            )
        elif role_key == "verifier":
            sub_steps.append({"tool": "verify_state", "task": task_str[:120], "status": "skipped"})
            findings.append(
                f"Verifier skipped automated execution (no live LLM/check backend ran) for '{task_str[:200]}'."
            )

    header = f"[{role_title} {idx}/{tot}]"
    joined = " | ".join(f.strip() for f in findings if f.strip())
    compact_summary = f"{header} {joined}".strip()[:_SUBAGENT_MAX_SUMMARY_CHARS]
    if not compact_summary:
        compact_summary = f"{header} Completed subtask: {task_str[:300]}"[:_SUBAGENT_MAX_SUMMARY_CHARS]

    with _SUBAGENT_LOCK:
        done_prog = _rt._emit_subagent_progress(
            role_key,
            index=idx,
            total=tot,
            summary=f"Completed ({len(compact_summary)} chars)",
            status="completed",
        )
        elapsed_ms = max(1, int(time.time() * 1000) - t0_ms)
        record = {
            "ok": True,
            "role": role_key,
            "roleTitle": role_title,
            "roleSubtitle": str(role_spec["subtitle"]),
            "task": task_str,
            "contextHint": hint_str[:400],
            "isolatedContext": True,
            "singleModelPinned": True,
            "privilegeIsolated": True,
            "readOnlyRole": read_only_role,
            "parallelDiscoveryUsed": parallel_io_used,
            "blockedTools": blocked_tools,
            "model": pinned_model,
            "endpoint": pinned_endpoint,
            "enableThinking": bool(role_spec["enable_thinking"]),
            "temperature": float(role_spec["temperature"]),
            "allowedTools": list(role_spec["allowed_tools"]),
            "messagesCount": len(sub_messages),
            "llmTurns": sub_turns_used,
            "statusLabel": running_label,
            "completedStatusLabel": str(done_prog["current"]),
            "progressPayload": running_prog,
            "completedProgressPayload": done_prog,
            "summary": compact_summary,
            "summaryLength": len(compact_summary),
            "maxSummaryChars": _SUBAGENT_MAX_SUMMARY_CHARS,
            "subagentIndex": idx,
            "subagentTotal": tot,
            "toolSteps": sub_steps,
            "toolCount": len(sub_steps),
            "elapsedMs": elapsed_ms,
        }
        _rt._tctx().active_subagent_runs.append(record)
        return record


def assess_task_scale_for_subagents(prompt: str, options: dict | None = None) -> dict:
    """Assess whether splitting a task into Subagents is provably more effective than 1 single agent.

    Evaluates 5 architectural Efficiency-Gain Criteria (`SUBAGENT_EFFICIENCY_CRITERIA`):
      1. `cross_verification`  — Independent critic/audit/cross-verification without confirmation bias
      2. `parallel_discovery`  — Parallel multi-source / multi-domain read I/O discovery
      3. `privilege_isolation` — Untrusted external/read input separated from local write/exec tools
      4. `context_isolation`   — Heavy multi-file/log/document/repo ingestion isolated from main KV-cache
      5. `cognitive_separation`— Combining deterministic extraction (temp=0.2, thinking=off) with deep planning (temp=0.5, thinking=on)
    """
    opts = dict(options or {})
    raw = str(prompt or "").strip()
    folded = _fold_ascii(raw)
    domains = domain_rag.detect_domains(raw)

    def _fast_single_agent(reason_msg: str, act_cnt: int = 1, ph_list: list[str] | None = None) -> dict:
        return {
            "shouldDecompose": False,
            "efficiencyJustified": False,
            "scale": "normal",
            "criteria": [],
            "subagentCriteria": [],
            "matchedReasons": [],
            "reason": reason_msg,
            "actionCount": act_cnt,
            "phases": list(ph_list or []),
            "domains": domains,
            "parallelSources": [],
            "subtasks": [],
        }

    if opts.get("disableSubagents") is True or opts.get("autoSubagentDecompose") is False:
        return _fast_single_agent("Subagent decomposition disabled by options", act_cnt=0)

    # Fast-exit for empty, slash commands, or negated/hypothetical queries
    if not raw or raw.startswith("/"):
        return _fast_single_agent("Single slash command or empty prompt", act_cnt=1 if raw else 0)

    if is_hypothetical_or_negated(raw):
        return _fast_single_agent("Negated or hypothetical prompt (no execution)", act_cnt=0)

    explicit_subagent = bool(
        opts.get("forceSubagents") is True
        or re.search(
            r"\b(?:subagents?|sub-agents?|delegate_subagent|goi\s+subagent|dung\s+subagent|chia\s+nho\s+cho\s+subagent|chia\s+subagent|multi-agent|orchestrate\s+subagents?)\b",
            folded,
        )
    )

    # Detect distinct workflow phases present in the prompt
    has_research = bool(
        re.search(
            r"\b(?:kiem\s+tra|thu\s+thap|tim\s+hieu|tra\s+cuu|quet|khao\s+sat|doc\s+va\s+tim|research|investigate|gather|inspect|audit|scan|explore|search\s+and\s+read)\b",
            folded,
        )
    )
    has_plan = bool(
        re.search(
            r"\b(?:phan\s+tich|lap\s+ke\s+hoach|thiet\s+ke|len\s+phuong\s+an|danh\s+gia|tong\s+hop\s+ke\s+hoach|kien\s+truc|analyze|plan|architect|design|outline|evaluate|structure)\b",
            folded,
        )
    )
    has_execute = bool(
        re.search(
            r"\b(?:tao\s+bao\s+cao|viet\s+bao\s+cao|xuat\s+bao\s+cao|cap\s+nhat|trien\s+khai|chinh\s+sua|viet\s+tai\s+lieu|tao\s+file|sua\s+file|chay\s+lenh|implement|build|create\s+report|generate\s+report|write\s+report|refactor|patch|apply\s+changes)\b",
            folded,
        )
    )
    has_verify = bool(
        re.search(
            r"\b(?:xac\s+minh|doi\s+chieu|kiem\s+chung|kiem\s+chung\s+cheo|kiem\s+tra\s+cheo|kiem\s+toan|chay\s+test|verify|validate|cross-verify|cross-check|confirm\s+output|run\s+tests|double-check|independent\s+audit)\b",
            folded,
        )
    )

    phases: list[str] = []
    if has_research:
        phases.append("researcher")
    if has_plan:
        phases.append("planner")
    if has_execute:
        phases.append("executor")
    if has_verify:
        phases.append("verifier")

    # Evaluate the 5 Efficiency-Gain Criteria
    criteria: list[str] = []
    matched_reasons: list[str] = []

    # 1. cross_verification (Kiểm chứng chéo độc lập / Independent Critic & Verification)
    explicit_cross_verify = bool(
        re.search(
            r"\b(?:kiem\s+chung\s+cheo|kiem\s+tra\s+cheo|doi\s+chieu\s+doc\s+lap|kiem\s+toan|so\s+sanh\s+hai\s+gia\s+thuyet|cross-verify|cross-check|independent\s+verif|independent\s+audit|compare\s+two\s+hypotheses|critic)\b",
            folded,
        )
    )
    if explicit_cross_verify or (has_verify and (has_execute or has_plan)):
        criteria.append("cross_verification")
        matched_reasons.append(
            "Independent cross-verification/audit in a clean context window prevents confirmation bias"
        )
        if "verifier" not in phases:
            phases.append("verifier")

    # 2. parallel_discovery (Xử lý song song đa nguồn / Parallel Multi-Source I/O & Discovery)
    parallel_sources: list[str] = [f"domain:{d}" for d in domains]
    if re.search(r"\b(?:web|internet|http://|https://|url|github|wikipedia|duckduckgo)\b", folded):
        parallel_sources.append("source:web")
    if re.search(r"\b(?:log|logs|repo|codebase|thu\s+muc|workspace|git)\b", folded):
        parallel_sources.append("source:workspace")
    if re.search(r"\b(?:cpu|ram|gpu|battery|pin|nhiet\s+do|telemetry|system\s+status)\b", folded):
        parallel_sources.append("source:telemetry")
    explicit_parallel = bool(
        re.search(
            r"\b(?:xu\s+ly\s+song\s+song|song\s+song|dong\s+thoi|cung\s+luc|da\s+nguon|in\s+parallel|simultaneously|parallel\s+discovery|multiple\s+sources)\b",
            folded,
        )
    )
    if (len(parallel_sources) >= 2 and (has_research or has_plan or explicit_parallel)) or explicit_parallel:
        criteria.append("parallel_discovery")
        matched_reasons.append(
            f"Parallel multi-source discovery across {max(2, len(parallel_sources))} independent sources/domains"
        )
        if "researcher" not in phases:
            phases.insert(0, "researcher")

    # 3. privilege_isolation (Phân quyền truy cập / Least-Privilege Tool Sandboxing)
    has_untrusted_external_input = bool(
        re.search(
            r"\b(?:https?://|trang\s+web|webpage|url|external\s+doc|tai\s+lieu\s+ngoai|log\s+ngoai|untrusted|phan\s+quyen\s+truy\s+cap|privilege\s+isolation|least\s+privilege|sandbox)\b",
            folded,
        )
    )
    has_sensitive_local_action = bool(
        has_execute
        or re.search(
            r"\b(?:sua\s+cau\s+hinh|cap\s+nhat\s+config|chay\s+lenh|shell|exec|edit\s+config|modify\s+file|write\s+file|run\s+command|phan\s+quyen\s+truy\s+cap|privilege\s+isolation|least\s+privilege)\b",
            folded,
        )
    )
    if has_untrusted_external_input and has_sensitive_local_action:
        criteria.append("privilege_isolation")
        matched_reasons.append(
            "Least-privilege sandboxing isolates untrusted external/read input in a read-only Researcher before local actions"
        )
        if "researcher" not in phases:
            phases.insert(0, "researcher")
        if "executor" not in phases and has_execute:
            phases.append("executor")

    # 4. context_isolation (Cô lập ngữ cảnh lớn / Context-Bloat Prevention)
    attached_files_list = opts.get("attachedFiles") if isinstance(opts.get("attachedFiles"), list) else []
    doc_mentions = re.findall(r"\.(?:pdf|docx|xlsx|pptx|csv|log|jsonl)\b", folded)
    has_heavy_context = bool(
        len(attached_files_list) >= 2
        or len(doc_mentions) >= 2
        or re.search(
            r"\b(?:toan\s+bo\s+repo|tat\s+ca\s+cac\s+file|nhieu\s+file|hang\s+loat|large\s+log|multi-file|entire\s+repo|entire\s+codebase|deep\s+scan|co\s+lap\s+ngu\s+canh|context\s+isolation)\b",
            folded,
        )
    )
    if has_heavy_context and (has_research or has_plan or has_execute):
        criteria.append("context_isolation")
        matched_reasons.append(
            "Context isolation prevents large multi-file/document/repo dumps from bloating the main agent context window"
        )
        if "researcher" not in phases:
            phases.insert(0, "researcher")

    # 5. cognitive_separation (Tách biệt chế độ suy luận / Specialist Parameter Isolation)
    if has_research and has_plan and (has_execute or has_verify or len(domains) >= 2 or len(raw) >= 48):
        criteria.append("cognitive_separation")
        matched_reasons.append(
            "Cognitive separation isolates deterministic factual extraction (temp=0.2, thinking=off) from architectural planning (temp=0.5, thinking=on)"
        )

    connector_matches = re.findall(
        r"(?:\b(?:roi|sau\s+do|tiep\s+theo|cuoi\s+cung|dong\s+thoi|va\s+sau\s+do|then|after\s+that|next|finally|subsequently|and\s+then)\b|[,;]\s*(?:va|and|roi|then)\b)",
        folded,
    )
    clause_parts = [
        p.strip()
        for p in re.split(
            r"(?:[,;]|\b(?:roi|sau\s+do|tiep\s+theo|cuoi\s+cung|then|after\s+that|next|finally)\b)+",
            raw,
            flags=re.IGNORECASE,
        )
        if len(p.strip()) >= 8
    ]
    action_count = max(len(phases), min(len(clause_parts), len(phases) + len(connector_matches)))

    if explicit_subagent and not criteria:
        criteria.append("cognitive_separation")
        matched_reasons.append("Explicit subagent delegation requested by user/caller")

    # Only decompose when efficiency is justified by >= 1 architectural criterion AND either explicit request or multi-role workflow
    efficiency_justified = bool(
        explicit_subagent
        or (
            len(criteria) >= 1
            and (
                len(phases) >= 2
                or "parallel_discovery" in criteria
                or "privilege_isolation" in criteria
                or "cross_verification" in criteria
            )
            and len(raw) >= 28
        )
    )

    if not efficiency_justified:
        return _fast_single_agent(
            "Single-agent execution is more efficient (no cross-verification, parallel I/O, privilege boundary, or heavy context isolation required)",
            act_cnt=max(1, len(phases)),
            ph_list=phases,
        )

    if not phases:
        phases = ["researcher", "planner", "executor"]
    elif len(phases) == 1:
        if "cross_verification" in criteria and "verifier" not in phases:
            phases.append("verifier")
        elif "privilege_isolation" in criteria and "executor" not in phases:
            phases.append("executor")
        else:
            if "researcher" not in phases:
                phases.insert(0, "researcher")
            if "planner" not in phases:
                phases.append("planner")

    subtasks: list[dict] = []
    total_sub = len(phases)
    for i, role_key in enumerate(phases, start=1):
        spec = SUBAGENT_ROLES[role_key]
        clause_hint = clause_parts[i - 1] if i - 1 < len(clause_parts) else raw
        subtasks.append(
            {
                "role": role_key,
                "title": str(spec["title"]),
                "index": i,
                "total": total_sub,
                "task": clause_hint[:360],
                "allowedTools": list(spec["allowed_tools"]),
                "statusLabel": f"🤖 Subagent [{spec['title']} {i}/{total_sub}]: {spec['status_summary']}",
            }
        )

    return {
        "shouldDecompose": True,
        "efficiencyJustified": True,
        "scale": "large",
        "criteria": criteria,
        "subagentCriteria": list(criteria),
        "matchedReasons": matched_reasons,
        "reason": (
            "Explicit subagent delegation requested"
            if explicit_subagent
            else f"Subagent split justified by {', '.join(criteria)} ({len(phases)} specialist roles: {', '.join(phases)})"
        ),
        "actionCount": max(action_count, len(subtasks)),
        "phases": phases,
        "domains": domains,
        "parallelSources": parallel_sources,
        "subtasks": subtasks,
    }


_SWARM_LOCAL_SEMAPHORE = threading.Semaphore(1)
_CLOUD_SWARM_PROVIDERS = frozenset({
    "openai",
    "anthropic",
    "claude",
    "gemini",
    "google",
    "deepseek",
    "openrouter",
    "codex",
    "groq",
    "together",
    "mistral",
    "cloud",
})


def _is_local_swarm_endpoint(endpoint: str = "", provider: str = "", options: dict | None = None) -> bool:
    opts = options if isinstance(options, dict) else {}
    forced = str(opts.get("swarmForceConcurrency") or "").strip().lower()
    if forced == "parallel":
        return False
    if forced == "serial":
        return True
    prov = str(provider or "").strip().lower()
    ep = str(endpoint or "").strip().lower()
    if prov in _CLOUD_SWARM_PROVIDERS or ep.startswith("https://"):
        return False
    return True


def run_swarm_mission(
    goal: str,
    options: dict,
    companion_root: Path,
    host_root: Path | None = None,
    *,
    session_ctx: dict | None = None,
    rt_mod=None,
) -> tuple[dict, str]:
    _rt = _resolve_rt(rt_mod)
    """Execute a standalone Companion /swarm mission across Coordinator + specialist workers."""
    now_ms = int(options.get("nowMs") or int(time.time() * 1000))
    ctx = session_ctx if isinstance(session_ctx, dict) else _rt.load_session_context()
    clean_goal = re.sub(r"^/swarm\b\s*", "", str(goal or "").strip(), flags=re.IGNORECASE).strip() or "Swarm analysis"
    lang = detect_language(clean_goal)
    swarm_opts = dict(options)
    swarm_opts["forceSubagents"] = True
    scale = _rt.assess_task_scale_for_subagents(clean_goal, swarm_opts)
    pinned_model = str(options.get("model") or options.get("routedModel") or "local-pinned").strip()
    route_meta = options.get("modelRoute") if isinstance(options.get("modelRoute"), dict) else {}
    ep_val = str(options.get("endpoint") or route_meta.get("selectedEndpoint") or "").strip()
    prov_val = str(options.get("provider") or route_meta.get("provider") or "").strip()
    is_local_swarm = _is_local_swarm_endpoint(ep_val, prov_val, options)

    state = swarm_store.start_swarm_mission(
        clean_goal,
        scale.get("subtasks") or [],
        model=pinned_model,
        execution_mode="serial" if is_local_swarm else "parallel",
        now_ms=now_ms,
        emit=True,
    )
    workers = [m for m in state.get("members", []) if isinstance(m, dict) and m.get("id") != "coordinator"]
    total_w = max(1, len(workers))
    accumulated_hints: list[str] = []
    worker_bullets: list[str] = []

    state_lock = threading.Lock()
    layer_buckets: dict[int, list[tuple[int, dict]]] = {}
    for idx, worker in enumerate(workers, start=1):
        lyr = max(1, min(3, int(worker.get("layer") or 1)))
        layer_buckets.setdefault(lyr, []).append((idx, worker))

    def _run_layer_worker(idx: int, worker: dict, layer_hint: str) -> tuple[str, dict | None]:
        cancel_ev = getattr(threading.current_thread(), "_aqua_cancel_event", None)
        if cancel_ev is not None and cancel_ev.is_set():
            stopped_now = swarm_store.load_state(int(time.time() * 1000))
            return "stopped", stopped_now
        fresh_state = swarm_store.load_state(int(time.time() * 1000))
        if fresh_state.get("status") == "stopped":
            return "stopped", fresh_state
        wid = str(worker.get("id") or f"worker-{idx}")
        wrole = str(worker.get("role") or "researcher")
        wtask = str(worker.get("task") or clean_goal)
        with state_lock:
            swarm_store.mark_worker_working(state, wid, now_ms=int(time.time() * 1000), emit=True)
        worker_opts = dict(options)
        try:
            if is_local_swarm:
                with _SWARM_LOCAL_SEMAPHORE:
                    sub_res = _rt.delegate_subagent(
                        role=wrole,
                        task=wtask,
                        context_hint=layer_hint,
                        options=worker_opts,
                        session_ctx=dict(ctx),
                        companion_root=companion_root,
                        subagent_index=idx,
                        subagent_total=total_w,
                        now_ms=int(time.time() * 1000),
                    )
            else:
                sub_res = _rt.delegate_subagent(
                    role=wrole,
                    task=wtask,
                    context_hint=layer_hint,
                    options=worker_opts,
                    session_ctx=dict(ctx),
                    companion_root=companion_root,
                    subagent_index=idx,
                    subagent_total=total_w,
                    now_ms=int(time.time() * 1000),
                )
        except Exception as exc:
            sub_res = {
                "role": wrole,
                "status": "error",
                "summary": f"Worker error: {exc}",
                "rawSummary": f"Worker error: {exc}",
                "toolCount": 0,
                "elapsedMs": 0,
            }
        fresh_after = swarm_store.load_state(int(time.time() * 1000))
        if fresh_after.get("status") == "stopped" or (cancel_ev is not None and cancel_ev.is_set()):
            return "stopped", fresh_after
        with state_lock:
            swarm_store.record_worker_completion(state, wid, sub_res, now_ms=int(time.time() * 1000), emit=True)
            raw_sum = str(sub_res.get("rawSummary") or sub_res.get("summary") or "").strip()
            if raw_sum:
                accumulated_hints.append(f"[{wid}] {raw_sum[:360]}")
                worker_bullets.append(f"- **`@{wid}`** ({worker.get('title')}): {raw_sum}")
        return "ok", None

    for lyr in sorted(layer_buckets.keys()):
        layer_workers = layer_buckets[lyr]
        fresh_layer = swarm_store.load_state(int(time.time() * 1000))
        if fresh_layer.get("status") == "stopped":
            return fresh_layer, swarm_store.format_swarm_markdown(fresh_layer, lang=lang)
        with state_lock:
            layer_hint = "\n".join(accumulated_hints[-3:])
        if not is_local_swarm and len(layer_workers) > 1:
            parent_req_id = getattr(threading.current_thread(), "_aqua_request_id", None)
            parent_cancel_ev = getattr(threading.current_thread(), "_aqua_cancel_event", None)
            parent_api_key = getattr(_rt._tctx(), "active_turn_api_key", "")
            parent_api_fmt = getattr(_rt._tctx(), "active_turn_api_format", "")
            layer_cancel_ev = threading.Event()

            class _CompositeCancelEvent:
                def __init__(self, primary_ev, secondary_ev):
                    self._p = primary_ev
                    self._s = secondary_ev

                def is_set(self) -> bool:
                    return bool(
                        (self._p is not None and self._p.is_set())
                        or self._s.is_set()
                    )

                def set(self) -> None:
                    self._s.set()

            worker_cancel_ev = _CompositeCancelEvent(parent_cancel_ev, layer_cancel_ev)

            def _run_with_req_ctx(idx_inner: int, w_inner: dict, hint_inner: str):
                cur_t = threading.current_thread()
                old_rid = getattr(cur_t, "_aqua_request_id", None)
                old_cev = getattr(cur_t, "_aqua_cancel_event", None)
                old_ak = getattr(_rt._tctx(), "active_turn_api_key", "")
                old_af = getattr(_rt._tctx(), "active_turn_api_format", "")
                if parent_req_id:
                    cur_t._aqua_request_id = parent_req_id
                cur_t._aqua_cancel_event = worker_cancel_ev
                if parent_api_key:
                    _rt._tctx().active_turn_api_key = parent_api_key
                if parent_api_fmt:
                    _rt._tctx().active_turn_api_format = parent_api_fmt
                try:
                    return _run_layer_worker(idx_inner, w_inner, hint_inner)
                finally:
                    cur_t._aqua_request_id = old_rid
                    cur_t._aqua_cancel_event = old_cev
                    _rt._tctx().active_turn_api_key = old_ak
                    _rt._tctx().active_turn_api_format = old_af

            stopped_result = None
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(3, len(layer_workers))) as pool:
                futs = [
                    pool.submit(contextvars.copy_context().run, _run_with_req_ctx, idx_w, w_obj, layer_hint)
                    for idx_w, w_obj in layer_workers
                ]
                for fut in concurrent.futures.as_completed(futs):
                    st_res, stopped_state = fut.result()
                    if st_res == "stopped" and isinstance(stopped_state, dict):
                        layer_cancel_ev.set()
                        if stopped_result is None:
                            stopped_result = stopped_state
            if stopped_result is not None:
                return stopped_result, swarm_store.format_swarm_markdown(stopped_result, lang=lang)
        else:
            for idx_w, w_obj in layer_workers:
                with state_lock:
                    cur_hint = "\n".join(accumulated_hints[-3:]) if is_local_swarm else layer_hint
                st_res, stopped_state = _run_layer_worker(idx_w, w_obj, cur_hint)
                if st_res == "stopped" and isinstance(stopped_state, dict):
                    return stopped_state, swarm_store.format_swarm_markdown(stopped_state, lang=lang)

    joined_findings = "\n".join(worker_bullets) if worker_bullets else "- All assigned slices completed."
    synth_text = ""
    if str(options.get("endpoint") or "").strip() and str(options.get("model") or "").strip():
        try:
            synth_text = _rt._synthesize_observations_with_llm(
                clean_goal,
                joined_findings,
                lang,
                options,
            )
        except Exception:
            synth_text = ""
    if not synth_text:
        synth_text = (
            f"Completed {len(workers)} specialist slices for **{clean_goal}**.\n{joined_findings}"
            if lang != "vi"
            else f"Đã hoàn tất {len(workers)} nhánh chuyên trách cho **{clean_goal}**.\n{joined_findings}"
        )

    fresh_before_finish = swarm_store.load_state(int(time.time() * 1000))
    cancel_ev_now = getattr(threading.current_thread(), "_aqua_cancel_event", None)
    if fresh_before_finish.get("status") == "stopped" or (cancel_ev_now is not None and cancel_ev_now.is_set()):
        return fresh_before_finish, swarm_store.format_swarm_markdown(fresh_before_finish, lang=lang)

    state = swarm_store.finish_swarm_mission(
        state,
        synth_text,
        status="completed",
        now_ms=int(time.time() * 1000),
        emit=True,
    )
    header = (
        f"### 🐝 Swarm Completed — {state['title']} ({len(workers)} workers)\n"
        if lang != "vi"
        else f"### 🐝 Swarm hoàn tất — {state['title']} ({len(workers)} workers)\n"
    )
    return state, header + synth_text


def execute_swarm_action(payload: dict, companion_root: Path, host_root: Path | None = None, *, rt_mod=None) -> dict:
    _rt = _resolve_rt(rt_mod)
    """Handle UI/helper actions for the Swarm workspace (Board / Members / Graph)."""
    op = str(payload.get("op") or "get").strip().lower()
    now_ms = int(payload.get("nowMs") or int(time.time() * 1000))
    model_name = str(payload.get("model") or "").strip()
    if op == "get":
        return {"op": "get", "swarm": swarm_store.load_state(now_ms)}
    if op == "clear":
        return {"op": "clear", "swarm": swarm_store.clear_swarm_state(model=model_name, now_ms=now_ms, emit=True)}
    if op == "stop":
        _rt.cancel_active_runs(reason="cancelled_by_user", now_ms=now_ms)
        return {"op": "stop", "swarm": swarm_store.stop_swarm_state(now_ms=now_ms, emit=True)}
    if op == "add_member":
        role = str(payload.get("role") or "researcher").strip().lower()
        brief = str(payload.get("brief") or payload.get("task") or "").strip()
        state, member = swarm_store.add_member_to_state(role, brief, model=model_name, now_ms=now_ms, emit=True)
        if payload.get("runNow") is True:
            ctx = _rt.load_session_context()
            swarm_store.mark_worker_working(state, member["id"], now_ms=int(time.time() * 1000), emit=True)
            sub_res = _rt.delegate_subagent(
                role=member["role"],
                task=member["task"],
                context_hint=str(state.get("goal") or ""),
                options=payload,
                session_ctx=ctx,
                companion_root=companion_root,
                subagent_index=1,
                subagent_total=1,
                now_ms=int(time.time() * 1000),
            )
            state = swarm_store.record_worker_completion(state, member["id"], sub_res, now_ms=int(time.time() * 1000), emit=True)
        return {"op": "add_member", "member": member, "swarm": state}
    if op == "remove_member":
        member_id = str(payload.get("memberId") or payload.get("name") or "").strip()
        state = swarm_store.remove_member_from_state(member_id, now_ms=now_ms, emit=True)
        return {"op": "remove_member", "swarm": state}
    if op == "run":
        goal = str(payload.get("goal") or payload.get("prompt") or "").strip()
        if not goal:
            raise SwarmStoreError("empty_goal", "Provide a mission goal for /swarm.")
        state, summary_md = _rt.run_swarm_mission(goal, payload, companion_root, host_root)
        return {"op": "run", "swarm": state, "summary": summary_md[:4000]}
    if op == "post":
        text = str(payload.get("text") or payload.get("message") or "").strip()
        if not text:
            raise SwarmStoreError("empty_message", "Board message cannot be empty.")
        state = swarm_store.load_state(now_ms)
        mentions = swarm_store.extract_mentions(text)
        # If swarm is idle and user enters a mission or /swarm <goal> on the board, launch the swarm!
        if (state.get("status") == "idle" and not mentions) or re.match(r"^/swarm\b", text, flags=re.IGNORECASE):
            state, summary_md = _rt.run_swarm_mission(text, payload, companion_root, host_root)
            return {"op": "post", "swarm": state, "summary": summary_md[:4000]}

        def _append_user_post(cur: dict) -> tuple[dict, bool]:
            swarm_store._append_board_post(
                cur,
                sender="user",
                kind="user",
                mentions=mentions,
                text=text,
                now_ms=now_ms,
            )
            return cur, True

        state = swarm_store._locked_update_state(state, _append_user_post, emit=True, now_ms=now_ms)
        if payload.get("dispatch") is not False and mentions:
            member_map = {str(m.get("id")): m for m in state.get("members", []) if isinstance(m, dict)}
            targets = (
                [m for mid, m in member_map.items() if mid != "coordinator"]
                if "all" in mentions
                else [member_map[m] for m in mentions if m in member_map and m != "coordinator"]
            )
            if targets:
                ctx = _rt.load_session_context()

                def _mark_running(cur: dict) -> tuple[dict, bool]:
                    if cur.get("status") == "stopped":
                        return cur, False
                    cur["status"] = "running"
                    return cur, True

                state = swarm_store._locked_update_state(state, _mark_running, emit=True, now_ms=int(time.time() * 1000))
                aborted = state.get("status") == "stopped"
                try:
                    for idx, target_m in enumerate(targets[:4], start=1):
                        if aborted or swarm_store.load_state(int(time.time() * 1000)).get("status") == "stopped":
                            aborted = True
                            break
                        wid = str(target_m["id"])
                        clean_inst = re.sub(rf"@{re.escape(wid)}\b", "", text, flags=re.IGNORECASE).strip() or target_m.get("task") or text
                        target_m["task"] = clean_inst[:360]
                        swarm_store.mark_worker_working(state, wid, now_ms=int(time.time() * 1000), emit=True)
                        try:
                            sub_res = _rt.delegate_subagent(
                                role=str(target_m.get("role") or "researcher"),
                                task=str(clean_inst),
                                context_hint=str(state.get("goal") or ""),
                                options=payload,
                                session_ctx=ctx,
                                companion_root=companion_root,
                                subagent_index=idx,
                                subagent_total=len(targets[:4]),
                                now_ms=int(time.time() * 1000),
                            )
                        except Exception as exc:
                            sub_res = {
                                "role": str(target_m.get("role") or "researcher"),
                                "status": "error",
                                "summary": f"Worker error: {exc}",
                                "rawSummary": f"Worker error: {exc}",
                                "toolCount": 0,
                                "elapsedMs": 0,
                            }
                        if swarm_store.load_state(int(time.time() * 1000)).get("status") == "stopped":
                            aborted = True
                            break
                        state = swarm_store.record_worker_completion(state, wid, sub_res, now_ms=int(time.time() * 1000), emit=True)
                finally:
                    if not aborted:
                        def _mark_completed(cur: dict) -> tuple[dict, bool]:
                            if cur.get("status") == "running":
                                cur["status"] = "completed"
                                return cur, True
                            return cur, False

                        state = swarm_store._locked_update_state(state, _mark_completed, emit=True, now_ms=int(time.time() * 1000))
                    else:
                        state = swarm_store.load_state(int(time.time() * 1000))
        return {"op": "post", "swarm": state}
    raise SwarmStoreError("invalid_swarm_op", f"Unsupported swarm operation: {op}")
