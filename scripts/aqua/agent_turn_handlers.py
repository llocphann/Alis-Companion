"""Cohesive domain turn handlers extracted from `_execute_agent_turn_inner`."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import threading
import time

import a2ui_validator
import alis_local_bridge
import code_tools
from code_tools import (
    CodeToolError,
    build_repo_map,
    convert_or_create_document,
    retrieve_rag,
    run_project_tests,
    search_code,
)
import context_policy
import desktop_control
from desktop_control import DesktopControlError
import domain_rag
import history_store
import mcp_client
from mcp_client import McpError
import memory_store
import nexus_rag
from nexus_rag import NexusRagError
from permission_store import (
    AgentPermissionError,
    create_pending_confirmation,
    grant_permission,
    inspect_permissions,
    is_forbidden_path,
    is_system_path,
    resolve_pending_confirmation,
    revoke_permission,
)
import pocket as pocket_store
import rag_store
from rag_store import RagStoreError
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
    latest_resumable_run,
    reconcile_crashed_runs,
    record_step_finish,
    record_step_start,
    save_session_context,
    start_run,
)
import scheduler_store
from scheduler_store import SchedulerError
from screen_context import ScreenContextError, perform_gui_action
import skill_store
from skill_store import SkillError
import swarm_store
from tool_store import (
    ToolError,
    confirm_edit,
    execute_system_sudo_op,
    propose_edit,
    resolve_candidate_path,
    rollback_file_receipt,
    search_files_in_home,
)
import user_profile_store
from user_profile_store import ProfileError


@dataclass
class TurnContext:
    prompt: str
    folded_prompt: str
    lang: str
    intent: dict
    kind: str
    options: dict
    session_ctx: dict
    companion_root: Path
    host_root: Path
    now_ms: int
    persist_history: bool
    allow_screenshot: bool
    sudo_password_opt: str
    reconciled: list
    attached_info: dict
    run_id: str = ""
    receipts: list = field(default_factory=list)
    observations: list = field(default_factory=list)


def _unpack_ctx(ctx: TurnContext):
    return (
        ctx.prompt,
        ctx.folded_prompt,
        ctx.lang,
        ctx.intent,
        ctx.kind,
        ctx.options,
        ctx.session_ctx,
        ctx.companion_root,
        ctx.host_root,
        ctx.now_ms,
        ctx.persist_history,
        ctx.allow_screenshot,
        ctx.sudo_password_opt,
        ctx.reconciled,
        ctx.attached_info,
        ctx.run_id,
        ctx.receipts,
        ctx.observations,
    )
def handle_routine_fastpath(_rt, options: dict, session_ctx: dict, prompt: str, now_ms: int, persist_history: bool) -> dict:
    import alis_files_bridge
    import routine_store
    arg_str = prompt[len("/routine"):].strip()
    lang_rt = _rt.detect_language(prompt)
    if not arg_str or arg_str.lower() in ("list", "ls"):
        r_list = routine_store.list_routines()
        lines_rt = [f"- `{r['id']}` — **{r['name']}**: {r.get('description') or ''}" for r in r_list]
        txt_rt = ("⚡ **Saved 0-Token Routines:**\n" if lang_rt != "vi" else "⚡ **Routines 0-token đã lưu:**\n") + "\n".join(lines_rt)
        res_rt = {
            **_rt._format_reply(txt_rt, expression="happy", language=lang_rt, session_ctx=session_ctx),
            "intent": "routine_fastpath",
            "handled": True,
            "zeroTokens": True,
            "routines": r_list,
        }
    else:
        q_id = arg_str[4:].strip() if arg_str.lower().startswith("run ") else arg_str
        run_out = routine_store.run_routine(
            q_id,
            desktop_mod=desktop_control,
            files_mod=alis_files_bridge,
            permission_checker=_rt.check_permission,
            source="user_prompt",
            now_ms=now_ms,
        )
        if run_out.get("ok"):
            steps_md = "\n".join(f"- {s}" for s in (run_out.get("steps") or []))
            txt_rt = f"⚡ {run_out['summary']}\n{steps_md}".strip()
            res_rt = {
                **_rt._format_reply(txt_rt, expression="working", language=lang_rt, session_ctx=session_ctx),
                "intent": "routine_fastpath",
                "handled": True,
                "zeroTokens": True,
                "clientActions": run_out.get("clientActions") or [],
                "routine": run_out.get("routine"),
            }
        else:
            if run_out.get("blockedSteps"):
                steps_md = "\n".join(f"- {s}" for s in (run_out.get("steps") or []))
                err_txt = f"⚠️ {run_out.get('summary') or run_out.get('error', 'Routine step denied')}\n{steps_md}".strip()
            else:
                avail = ", ".join(str(x) for x in (run_out.get("available") or []))
                err_txt = f"⚠️ {run_out.get('error', 'Routine not found')}. Available: `{avail}`"
            res_rt = {
                **_rt._format_reply(
                    err_txt,
                    expression="thinking",
                    language=lang_rt,
                    session_ctx=session_ctx,
                ),
                "intent": "routine_fastpath",
                "handled": True,
                "zeroTokens": True,
                "blockedSteps": run_out.get("blockedSteps") or [],
            }
    if persist_history:
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, str(res_rt.get("text") or ""), thread_id=(options.get("threadId") or None), now_ms=now_ms)
        res_rt["userMessageId"] = u_id
        res_rt["assistantMessageId"] = a_id
        res_rt["historySaved"] = saved
    return res_rt



def handle_pre_run_turn(_rt, ctx: TurnContext) -> dict | None:
    (prompt, folded_prompt, lang, intent, kind, options, session_ctx, companion_root, host_root, now_ms, persist_history, allow_screenshot, sudo_password_opt, reconciled, attached_info, run_id, receipts, observations) = _unpack_ctx(ctx)
    if kind == "swarm_task":
        swarm_arg = re.sub(r"^/swarm\b", "", prompt, flags=re.IGNORECASE).strip()
        folded_arg = swarm_arg.lower()
        pinned_model = str(options.get("model") or options.get("routedModel") or "local-pinned").strip()
        if not swarm_arg or folded_arg in ("status", "board", "members", "graph"):
            st = swarm_store.load_state(now_ms)
            reply_md = swarm_store.format_swarm_markdown(st, lang=lang)
        elif folded_arg in ("stop", "kill", "cancel"):
            _rt.cancel_active_runs(reason="cancelled_by_user", now_ms=now_ms)
            st = swarm_store.stop_swarm_state(now_ms=now_ms, emit=True)
            reply_md = swarm_store.format_swarm_markdown(st, lang=lang)
        elif folded_arg in ("clear", "reset"):
            st = swarm_store.clear_swarm_state(model=pinned_model, now_ms=now_ms, emit=True)
            reply_md = (
                "### 🐝 Swarm Cleared\nBoard, worker roster, and graph reset to idle."
                if lang != "vi"
                else "### 🐝 Đã làm mới Swarm\nBảng tin, danh sách thành viên và đồ thị đã trở về trạng thái chờ."
            )
        elif swarm_arg.startswith("@"):
            post_res = _rt.execute_swarm_action(
                {**options, "op": "post", "text": swarm_arg, "dispatch": True, "nowMs": now_ms},
                companion_root,
                host_root,
            )
            st = post_res.get("swarm") or swarm_store.load_state(now_ms)
            reply_md = swarm_store.format_swarm_markdown(st, lang=lang)
        else:
            st, reply_md = _rt.run_swarm_mission(
                swarm_arg,
                options,
                companion_root,
                host_root,
                session_ctx=session_ctx,
            )
        formatted = _rt._format_reply(
            reply_md,
            expression="working",
            status="completed",
            language=lang,
            session_ctx=session_ctx,
        )
        u_id, a_id, saved = (
            _rt._persist_turn_to_history(prompt, formatted["text"])
            if persist_history
            else (0, 0, False)
        )
        return {
            "handled": True,
            "intent": "swarm_task",
            "openSwarmTab": True,
            "swarmState": st,
            **formatted,
            "userMessageId": u_id,
            "assistantMessageId": a_id,
            "historySaved": saved,
        }

    scale_info = _rt.assess_task_scale_for_subagents(prompt, options)
    options["_taskScale"] = scale_info
    if (
        scale_info.get("shouldDecompose")
        and options.get("autoSubagentDecompose") is True
        and kind
        not in (
            "hypothetical_or_negated",
            "stop",
            "sudo_password_reply",
            "confirmation_response",
            "clarification_reply",
            "clarify_task",
            "adjust_budget",
        )
        and not session_ctx.get("pendingClarification")
        and not session_ctx.get("pendingSudoOp")
    ):
        subtasks = scale_info.get("subtasks") or []
        prev_summary = ""
        sub_md_lines: list[str] = []
        auto_swarm = swarm_store.start_swarm_mission(
            prompt,
            subtasks,
            model=str(options.get("model") or options.get("routedModel") or "local-pinned"),
            now_ms=now_ms,
            emit=True,
        )
        auto_workers = [m for m in auto_swarm.get("members", []) if isinstance(m, dict) and m.get("id") != "coordinator"]
        auto_aborted = False
        try:
            for idx_st, st in enumerate(subtasks):
                cancel_ev = getattr(threading.current_thread(), "_aqua_cancel_event", None)
                if (cancel_ev is not None and cancel_ev.is_set()) or swarm_store.load_state(int(time.time() * 1000)).get("status") == "stopped":
                    auto_aborted = True
                    break
                wid = str(auto_workers[idx_st]["id"]) if idx_st < len(auto_workers) else f"{st.get('role', 'researcher')}-{idx_st + 1}"
                swarm_store.mark_worker_working(auto_swarm, wid, now_ms=int(time.time() * 1000), emit=True)
                try:
                    sub_res = _rt.delegate_subagent(
                        role=str(st.get("role") or "researcher"),
                        task=str(st.get("task") or prompt),
                        context_hint=prev_summary,
                        options=options,
                        session_ctx=session_ctx,
                        companion_root=companion_root,
                        subagent_index=int(st.get("index") or 1),
                        subagent_total=int(st.get("total") or len(subtasks) or 1),
                        now_ms=now_ms,
                    )
                except Exception as exc:
                    sub_res = {
                        "role": str(st.get("role") or "researcher"),
                        "status": "error",
                        "summary": f"Worker error: {exc}",
                        "rawSummary": f"Worker error: {exc}",
                        "toolCount": 0,
                        "elapsedMs": 0,
                    }
                if swarm_store.load_state(int(time.time() * 1000)).get("status") == "stopped":
                    auto_aborted = True
                    break
                auto_swarm = swarm_store.record_worker_completion(auto_swarm, wid, sub_res, now_ms=int(time.time() * 1000), emit=True)
                prev_summary = str(sub_res.get("summary") or "")
                if prev_summary:
                    sub_md_lines.append(f"- {prev_summary}")
        finally:
            latest_auto = swarm_store.load_state(int(time.time() * 1000))
            if not auto_aborted and latest_auto.get("status") != "stopped":
                swarm_store.finish_swarm_mission(
                    auto_swarm,
                    "\n".join(sub_md_lines) if sub_md_lines else "Delegated subtasks completed.",
                    status="completed",
                    now_ms=int(time.time() * 1000),
                    emit=True,
                )
        if sub_md_lines:
            sub_block = "### Subagent Findings (Isolated Context)\n" + "\n".join(sub_md_lines)
            existing_md = str(attached_info.get("contextMarkdown") or "").strip()
            attached_info["contextMarkdown"] = f"{existing_md}\n\n{sub_block}" if existing_md else sub_block

    # 0. Ordinary chat fallback (or multi-step ReAct structured tool-calling loop)
    if kind == "chat":
        endpoint_url = str(options.get("endpoint") or "").strip()
        model_name = str(options.get("model") or "").strip()
        route_meta = options.get("modelRoute") if isinstance(options.get("modelRoute"), dict) else {}
        ponytail_mode = str(options.get("ponytailMode") or session_ctx.get("ponytailMode") or "").strip().lower()
        ponytail_clause = ""
        if ponytail_mode in ("lite", "full", "ultra"):
            ponytail_clause = (
                f"\n\n## Active Ponytail Discipline (mode: {ponytail_mode})\n"
                "- Motto: \"The best code is the code you never wrote.\"\n"
                "- Walk The Ladder before writing code: (1) YAGNI existence check, (2) Reuse existing repo helper/pattern, "
                "(3) Use standard library / native platform, (4) Fewest lines that solve it cleanly.\n"
                "- Never cut security, trust-boundary validation, or data-loss safeguards.\n"
                "- End with an Accountability Receipt noting skipped bloat and any trade-offs."
            )
        if endpoint_url and model_name and options.get("useModelTools") is True:
            custom_sys = str(options.get("systemPrompt") or "").strip()
            rules_txt = str(options.get("rulesText") or "").strip() or str(load_rules_state(now_ms).get("rulesText") or "").strip()
            is_voice_react = bool(
                options.get("fromVoice")
                or options.get("fromVoiceInput")
                or options.get("voiceMode")
                or options.get("voiceInputTurn")
            )
            base_react_sys = (
                "You are Alis-Companion, a full-authority Linux desktop agent running on Arch Linux with Niri Wayland and the Alis Desktop Shell. "
                "You can chain multiple tool calls across steps (Thought -> Tool Call -> Observation -> Next Tool Call -> Final Synthesis). "
                + (
                    "Voice Turn Style: Lead immediately with the direct answer in 2-4 natural, conversational spoken sentences matching the user's language. Never use Markdown bullet lists, emojis, raw file paths, or URLs."
                    if is_voice_react
                    else "Cloud-AI BLUF Style: Lead immediately with a 1-2 sentence direct answer/takeaway, synthesize tool outputs instead of echoing raw logs or long lists, scale structure to prompt complexity (plain prose for simple answers; tight bullets only when multi-part), omit generic filler wrap-ups, and strictly match the user's language."
                )
            )
            active_turn_sid = str(options.get("threadId") or (_rt._tctx().current_turn_thread_id or "") or session_ctx.get("activeThreadId") or "chat_default")
            context_policy.enqueue_context_update(
                active_turn_sid,
                "active_directory",
                str(session_ctx.get("lastDirectory") or Path.home()),
                dedupe_key="active_directory",
                now_ms=now_ms,
            )
            sys_prompt = f"{custom_sys[:1200]}\n\n{base_react_sys}" if custom_sys else base_react_sys
            if rules_txt and rules_txt not in sys_prompt:
                sys_prompt = f"{sys_prompt}\n\n## Active Rules\n{rules_txt[:1000]}"
            if ponytail_clause and "Ponytail Discipline" not in sys_prompt:
                sys_prompt = f"{sys_prompt}{ponytail_clause}"
            prompt_for_react = (
                f"{prompt}\n\n{attached_info['contextMarkdown']}"
                if attached_info["contextMarkdown"]
                else prompt
            )
            if options.get("maxReactSteps") is not None:
                max_react_steps = int(options["maxReactSteps"])
            else:
                _gui_kw_re = re.compile(
                    r"\b(screen|window|click|scroll|drag|gui|desktop|niri|button|type\s+into|nhấn|cuộn|kéo|cửa sổ|màn hình)\b",
                    re.I,
                )
                max_react_steps = 6 if _gui_kw_re.search(prompt) else 5
            opt_temp = options.get("temperature")
            react_res = _rt.run_react_tool_loop(
                endpoint_url=endpoint_url,
                model_name=model_name,
                system_prompt=sys_prompt,
                user_prompt=prompt_for_react,
                session_ctx=session_ctx,
                companion_root=companion_root,
                options=options,
                now_ms=now_ms,
                max_steps=max_react_steps,
                enable_thinking=bool(route_meta.get("enableThinking", False)),
                in_chat_directive=str(route_meta.get("inChatDirective") or ""),
                mtp_active=route_meta.get("mtpActive") if "mtpActive" in route_meta else None,
                temperature=float(opt_temp) if isinstance(opt_temp, (int, float)) else None,
            )
            if react_res and react_res.get("handled") and react_res.get("toolSteps"):
                run_id = str(react_res.get("runId") or "")
                if not run_id:
                    run = _rt.start_run(prompt, source="interactive", language=lang, max_turns=10, max_duration_sec=180, now_ms=now_ms)
                    run_id = run["runId"]
                    for idx, st in enumerate(react_res["toolSteps"], start=1):
                        step_id = _rt.record_step_start(run_id, idx, st["name"], side_effect=True, now_ms=now_ms)
                        _rt.record_step_finish(step_id, status=st.get("status", "completed"), detail={"output": str(st.get("observation") or "")[:400]})
                        _rt.advance_turn(run_id, now_ms=now_ms)
                    _rt.finish_run(run_id, status="completed", now_ms=now_ms)
                combined_msg = str(react_res.get("finalText") or "").strip()
                react_req_conf = bool(react_res.get("requiresConfirmation"))
                react_conf_id = str(react_res.get("confirmId") or "")
                res = _rt._format_reply(
                    combined_msg,
                    expression="thinking" if react_req_conf else "working",
                    status="awaiting_confirmation" if react_req_conf else "completed",
                    run_id=run_id,
                    language=lang,
                    requires_confirmation=react_req_conf,
                    confirm_id=react_conf_id,
                    session_ctx=session_ctx,
                )
                u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
                return {
                    "handled": True,
                    "intent": "llm_tool_turn",
                    "reactSteps": react_res["toolSteps"],
                    "reactStepCount": react_res["stepCount"],
                    "toolChain": react_res.get("toolChain", []),
                    "synthesized": bool(react_res.get("synthesized", False)),
                    "attachedFiles": attached_info["files"],
                    "ponytailMode": ponytail_mode,
                    "clientActions": react_res.get("clientActions") or [],
                    "taintSources": react_res.get("taintSources") or [],
                    **({"fileOpsUiData": react_res["fileOpsUiData"]} if isinstance(react_res.get("fileOpsUiData"), dict) else {}),
                    **({"scheduleJobs": react_res["scheduleJobs"]} if isinstance(react_res.get("scheduleJobs"), list) else {}),
                    **({"uiSurface": react_res["uiSurface"]} if isinstance(react_res.get("uiSurface"), dict) else {}),
                    **res,
                    "userMessageId": u_id,
                    "assistantMessageId": a_id,
                    "historySaved": saved,
                }
            if react_res and react_res.get("handled") and str(react_res.get("finalText") or "").strip():
                combined_msg = str(react_res.get("finalText") or "").strip()
                res = _rt._format_reply(combined_msg, expression="working", status="completed", language=lang, session_ctx=session_ctx)
                u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
                return {
                    "handled": True,
                    "intent": "chat",
                    "attachedFiles": attached_info["files"],
                    "attachedContextMarkdown": attached_info["contextMarkdown"],
                    "ponytailMode": ponytail_mode,
                    **res,
                    "userMessageId": u_id,
                    "assistantMessageId": a_id,
                    "historySaved": saved,
                }
            if _rt._tctx().last_lmstudio_error in ("gpu_oom", "gpu_fit_failed", "low_memory"):
                msg = _rt._lmstudio_error_user_message(lang)
                res = _rt._format_reply(msg, expression="alert", status="failed", language=lang, session_ctx=session_ctx)
                u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
                return {"handled": True, "intent": "chat", **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}
        return {
            "handled": False,
            "intent": "chat",
            "language": lang,
            "reconciledRuns": reconciled,
            "attachedFiles": attached_info["files"],
            "attachedContextMarkdown": attached_info["contextMarkdown"],
            "ponytailMode": ponytail_mode,
        }


    return None

def handle_control_turn(_rt, ctx: TurnContext) -> dict | None:
    (prompt, folded_prompt, lang, intent, kind, options, session_ctx, companion_root, host_root, now_ms, persist_history, allow_screenshot, sudo_password_opt, reconciled, attached_info, run_id, receipts, observations) = _unpack_ctx(ctx)
    if kind == "hypothetical_or_negated":
        if lang == "vi":
            msg = (
                "Mình hiểu đây là câu phủ định, giả định hoặc giải thích nên mình **không thực hiện** "
                "bất kỳ thao tác tệp, lệnh hay thay đổi dữ liệu nào. Bạn cứ yên tâm nhé!"
            )
        else:
            msg = (
                "I understand this is a negated, hypothetical, or explanatory prompt, so I **did not execute** "
                "any file, command, or desktop action. Your data remains untouched."
            )
        res = _rt._format_reply(msg, expression="idle", status="no_action_taken", language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

    # 2. Stop / Cancel active run
    if kind == "stop":
        cancelled_ids = _rt.cancel_active_runs("cancelled_by_user", now_ms)
        stopped_cid = str(session_ctx.get("pendingConfirmId") or (session_ctx.get("pendingSudoOp") or {}).get("confirmId") or "")
        had_pending_stop = bool(session_ctx.get("pendingSudoOp") or session_ctx.get("pendingConfirmId"))
        if had_pending_stop:
            resolve_pending_confirmation(decision="cancel", source="user_prompt", now_ms=now_ms)
        session_ctx["pendingClarification"] = None
        session_ctx["pendingDeletePath"] = ""
        session_ctx["pendingDeleteConfirmId"] = ""
        session_ctx["pendingMemoryForget"] = None
        session_ctx["pendingClientAction"] = None
        session_ctx["pendingDesktopControl"] = None
        session_ctx["pendingSudoOp"] = None
        session_ctx["pendingConfirmId"] = ""
        _rt.save_session_context(session_ctx, now_ms=now_ms)
        if lang == "vi":
            msg = (
                f"Đã dừng tác vụ ngay lập tức ({', '.join(cancelled_ids) if cancelled_ids else 'đã huỷ yêu cầu đang chờ'}). "
                "Trạng thái hiện tại đã được lưu vào checkpoint để bạn có thể nói 'làm tiếp' bất cứ lúc nào."
            )
        else:
            msg = (
                f"Stopped the active task immediately ({', '.join(cancelled_ids) if cancelled_ids else 'cleared pending request'}). "
                "Progress has been saved to a checkpoint so you can say 'continue' whenever you like."
            )
        stop_summary = a2ui_validator._clean_str(msg, 280).strip()
        if had_pending_stop:
            history_store.lock_confirm_surfaces(stopped_cid, resolution="cancelled", outcome_summary=stop_summary)
        res = _rt._format_reply(msg, expression="alert", status="cancelled", language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {
            "handled": True,
            "intent": "stop",
            **({"resolvedConfirmId": stopped_cid, "resolvedConfirmResolution": "cancelled", "resolvedConfirmSummary": stop_summary} if stopped_cid else {}),
            **res,
            "userMessageId": u_id,
            "assistantMessageId": a_id,
            "historySaved": saved,
        }

    # 2b. Sudo password reply for pending System path operation
    if kind == "sudo_password_reply":
        pending_sudo = session_ctx.get("pendingSudoOp")
        if not pending_sudo:
            perm_info = inspect_permissions({"nowMs": now_ms})
            latest = perm_info.get("latestPending")
            if latest and latest.get("actionKind") == "system_sudo_op":
                pending_sudo = latest
        sudo_cid = str((pending_sudo or {}).get("confirmId") or session_ctx.get("pendingConfirmId") or "")

        decision = _rt.classify_confirmation_response(prompt)
        if decision == "deny" and not sudo_password_opt:
            session_ctx["pendingSudoOp"] = None
            session_ctx["pendingConfirmId"] = ""
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            resolve_pending_confirmation(decision="cancel", source="user_prompt", now_ms=now_ms)
            msg = (
                "Đã huỷ thao tác trên đường dẫn hệ thống. Không có thay đổi nào được thực hiện."
                if lang == "vi"
                else "Cancelled the system path operation. No changes were made."
            )
            sudo_cancel_sum = a2ui_validator._clean_str(msg, 280).strip()
            history_store.lock_confirm_surfaces(sudo_cid, resolution="cancelled", outcome_summary=sudo_cancel_sum)
            res = _rt._format_reply(msg, expression="idle", status="cancelled", language=lang, session_ctx=session_ctx)
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {
                "handled": True,
                "intent": kind,
                "resolvedConfirmId": sudo_cid,
                "resolvedConfirmResolution": "cancelled",
                "resolvedConfirmSummary": sudo_cancel_sum,
                **res,
                "userMessageId": u_id,
                "assistantMessageId": a_id,
                "historySaved": saved,
            }

        pwd = sudo_password_opt if sudo_password_opt else prompt
        redacted_prompt = "•••••••• (sudo password)"
        sudo_payload = (pending_sudo or {}).get("payload") or {}
        target_path = sudo_payload.get("targetPath") or (pending_sudo or {}).get("targetPath") or ""
        op_name = sudo_payload.get("op") or "access"
        try:
            sudo_res = execute_system_sudo_op(
                {
                    "op": op_name,
                    "targetPath": target_path,
                    "destPath": sudo_payload.get("destPath", ""),
                    "content": sudo_payload.get("content", ""),
                    "mode": sudo_payload.get("mode", "write"),
                    "includeHidden": bool(sudo_payload.get("includeHidden", False)),
                    "nowMs": now_ms,
                },
                sudo_password=pwd,
            )
            session_ctx["pendingSudoOp"] = None
            session_ctx["pendingConfirmId"] = ""
            resolved_p = Path(sudo_res.get("targetPath") or target_path)
            if op_name in ("access", "list") and resolved_p.is_dir():
                session_ctx["lastDirectory"] = str(resolved_p)
            else:
                session_ctx["lastFile"] = str(resolved_p)
                session_ctx["lastDirectory"] = str(resolved_p.parent)
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            resolve_pending_confirmation(decision="confirm", source="user_prompt", now_ms=now_ms)

            body_lines = "\n".join(f"- {ln}" for ln in sudo_res.get("lines", []))
            if lang == "vi":
                sudo_ok_sum = a2ui_validator._clean_str(f"Đã xác thực `sudo` và thực hiện trên `{target_path}` ({sudo_res['summary']}).", 280).strip()
                msg = f"Đã xác thực `sudo` và thực hiện trên `{target_path}` ({sudo_res['summary']}):\n{body_lines}"
            else:
                sudo_ok_sum = a2ui_validator._clean_str(f"Verified `sudo` and completed action on `{target_path}` ({sudo_res['summary']}).", 280).strip()
                msg = f"Verified `sudo` and completed action on `{target_path}` ({sudo_res['summary']}):\n{body_lines}"
            history_store.lock_confirm_surfaces(sudo_cid, resolution="confirmed", outcome_summary=sudo_ok_sum)
            res = _rt._format_reply(
                msg,
                expression="happy",
                status="completed",
                language=lang,
                requires_confirmation=False,
                requires_sudo_password=False,
                session_ctx=session_ctx,
            )
            u_id, a_id, saved = _rt._persist_turn_to_history(redacted_prompt, res["text"]) if persist_history else (0, 0, False)
            out_payload = {
                "handled": True,
                "intent": kind,
                "resolvedConfirmId": sudo_cid,
                "resolvedConfirmResolution": "confirmed",
                "resolvedConfirmSummary": sudo_ok_sum,
                **res,
                "userMessageId": u_id,
                "assistantMessageId": a_id,
                "historySaved": saved,
            }
            if sudo_res.get("editorMode"):
                out_payload["editorMode"] = sudo_res.get("editorMode")
                out_payload["isLargeFile"] = bool(sudo_res.get("isLargeFile"))
                out_payload["openedExternalEditor"] = bool(sudo_res.get("openedExternalEditor"))
                out_payload["editorCommand"] = str(sudo_res.get("editorCommand") or "")
                out_payload["editorPopup"] = sudo_res.get("editorPopup") or {}
            return out_payload
        except ToolError as exc:
            sudo_failed_resolved = False
            sudo_err_sum = ""
            if exc.code == "sudo_auth_failed":
                msg = (
                    f"Mật khẩu `sudo` không đúng khi truy cập `{target_path}`. Vui lòng nhập lại mật khẩu `sudo` hoặc gõ `huỷ` để từ chối."
                    if lang == "vi"
                    else f"Incorrect `sudo` password for `{target_path}`. Please try again or type `cancel` to abort."
                )
                res = _rt._format_reply(
                    msg,
                    expression="sad",
                    status="awaiting_sudo_password",
                    language=lang,
                    requires_confirmation=True,
                    requires_sudo_password=True,
                    confirm_id=sudo_cid,
                    session_ctx=session_ctx,
                )
            else:
                sudo_failed_resolved = True
                session_ctx["pendingSudoOp"] = None
                session_ctx["pendingConfirmId"] = ""
                _rt.save_session_context(session_ctx, now_ms=now_ms)
                resolve_pending_confirmation(decision="cancel", source="user_prompt", now_ms=now_ms)
                msg = (
                    f"Không thể thực hiện thao tác hệ thống (`{exc.code}`): {exc}"
                    if lang == "vi"
                    else f"System operation failed (`{exc.code}`): {exc}"
                )
                sudo_err_sum = a2ui_validator._clean_str(msg, 280).strip()
                history_store.lock_confirm_surfaces(sudo_cid, resolution="failed", outcome_summary=sudo_err_sum)
                res = _rt._format_reply(msg, expression="sad", status="failed", language=lang, session_ctx=session_ctx)
            u_id, a_id, saved = _rt._persist_turn_to_history(redacted_prompt, res["text"]) if persist_history else (0, 0, False)
            return {
                "handled": True,
                "intent": kind,
                "errorCode": exc.code,
                **({"resolvedConfirmId": sudo_cid, "resolvedConfirmResolution": "failed", "resolvedConfirmSummary": sudo_err_sum} if sudo_failed_resolved else {}),
                **res,
                "userMessageId": u_id,
                "assistantMessageId": a_id,
                "historySaved": saved,
            }

    # 3. Adjust run budget via prompt
    if kind == "adjust_budget":
        val = int(intent["value"])
        if intent["unit"] == "minutes":
            sec = max(30, min(600, val * 60))
            session_ctx["customMaxDurationSec"] = sec
            msg = f"Đã cập nhật giới hạn thời gian mỗi lượt chạy thành {val} phút." if lang == "vi" else f"Updated run time budget to {val} minutes."
        else:
            turns = max(1, min(30, val))
            session_ctx["customMaxTurns"] = turns
            msg = f"Đã cập nhật giới hạn vòng lặp agent tối đa thành {turns} vòng." if lang == "vi" else f"Updated maximum agent loop budget to {turns} turns."
        _rt.save_session_context(session_ctx, now_ms=now_ms)
        res = _rt._format_reply(msg, expression="happy", status="completed", language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

    # 4. Clarification reply when multiple files matched previously or a task clarification was posed
    if kind != "clarification_reply" and session_ctx.get("pendingClarification"):
        session_ctx["pendingClarification"] = None
        _rt.save_session_context(session_ctx, now_ms=now_ms)
    if kind == "clarification_reply":
        pending_clar = session_ctx.get("pendingClarification") or {}
        folded_reply = _rt._fold_ascii(prompt).strip()
        if re.match(r"^(?:skip|bo qua|dismiss|huy|cancel|thoi|khong)$", folded_reply):
            session_ctx["pendingClarification"] = None
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            msg = (
                "Đã bỏ qua bước hỏi làm rõ. Bạn có thể nhập yêu cầu mới bất cứ lúc nào."
                if lang == "vi"
                else "Skipped the clarification step. You can enter a new request anytime."
            )
            res = _rt._format_reply(msg, expression="idle", status="cancelled", language=lang, session_ctx=session_ctx)
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

        clar_kind = str(pending_clar.get("kind") or "file_ambiguity")
        clar_opts = pending_clar.get("options") if isinstance(pending_clar.get("options"), list) else []
        num_match = re.match(r"^(?:#|option\s+|lua chon\s+|y\s+|idea\s+|chon\s+|phuong an\s+)?([1-3])(?:\s*[.)])?$", folded_reply)

        if clar_kind == "plan_followup":
            session_ctx["pendingClarification"] = None
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            orig_goal = str(pending_clar.get("originalPrompt") or "").strip()
            selected_opt = None
            if num_match:
                opt_idx = int(num_match.group(1)) - 1
                if 0 <= opt_idx < len(clar_opts):
                    selected_opt = clar_opts[opt_idx]
            if not selected_opt:
                for opt in clar_opts:
                    if not isinstance(opt, dict):
                        continue
                    lbl = str(opt.get("label") or "").strip()
                    val = str(opt.get("value") or "").strip()
                    if lbl and (prompt.strip().lower() == lbl.lower() or lbl.lower() in prompt.strip().lower()):
                        selected_opt = opt
                        break
                    if val and (prompt.strip().lower() == val.lower() or val.lower() in prompt.strip().lower()):
                        selected_opt = opt
                        break
            chosen_direction = str((selected_opt or {}).get("value") or (selected_opt or {}).get("label") or prompt).strip()
            if orig_goal and orig_goal.lower() not in chosen_direction.lower() and "—" not in chosen_direction:
                refined_plan_prompt = f"{orig_goal} — {chosen_direction}"
            elif "—" not in chosen_direction:
                refined_plan_prompt = f"{chosen_direction} — {str((selected_opt or {}).get('label') or ('Chi tiết' if lang == 'vi' else 'Details'))}"
            else:
                refined_plan_prompt = chosen_direction
            return _rt.execute_agent_turn(
                {**options, "prompt": refined_plan_prompt},
                companion_root=companion_root,
                host_root=host_root,
            )

        if clar_kind == "task_clarification":
            session_ctx["pendingClarification"] = None
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            orig_goal = str(pending_clar.get("originalPrompt") or "").strip()
            selected_opt = None
            if num_match:
                opt_idx = int(num_match.group(1)) - 1
                if 0 <= opt_idx < len(clar_opts):
                    selected_opt = clar_opts[opt_idx]
            if not selected_opt:
                for opt in clar_opts:
                    if not isinstance(opt, dict):
                        continue
                    lbl = str(opt.get("label") or "").strip()
                    val = str(opt.get("value") or "").strip()
                    if lbl and (prompt.strip().lower() == lbl.lower() or lbl.lower() in prompt.strip().lower()):
                        selected_opt = opt
                        break
                    if val and (prompt.strip().lower() == val.lower() or val.lower() in prompt.strip().lower()):
                        selected_opt = opt
                        break
            chosen_direction = str((selected_opt or {}).get("value") or (selected_opt or {}).get("label") or prompt).strip()
            chosen_label = str((selected_opt or {}).get("label") or chosen_direction).strip()
            selection_mode = "option" if selected_opt else "custom"
            workspace = str(session_ctx.get("lastProject") or session_ctx.get("lastDirectory") or Path.home())
            rmap = build_repo_map(workspace, token_budget=320)
            top_files = "\n".join(f"  - {e['summary']}" for e in rmap["entries"][:6]) or f"  - `{Path(workspace).name}`"
            if lang == "vi":
                mode_tag = f"Gợi ý #{selected_opt.get('number', 1)}" if selected_opt else "Ý tưởng tùy chỉnh (Custom Idea)"
                msg = (
                    f"### Đã chốt hướng xử lý ({mode_tag}): {chosen_label}\n"
                    f"- **Yêu cầu gốc:** `{orig_goal or chosen_direction}`\n"
                    f"- **Hướng triển khai đã chọn:** {chosen_direction}\n"
                    f"- **Workspace mục tiêu:** `{workspace}` ({rmap['fileCount']} tệp)\n"
                    f"- **Các tệp trọng tâm:**\n{top_files}\n"
                    f"- **Các bước thực hiện:**\n"
                    f"  1. Áp dụng hướng **{chosen_label}** trực tiếp vào `{Path(workspace).name}`.\n"
                    f"  2. Giữ nguyên tương thích ngược và cấu hình hiện có của người dùng.\n"
                    f"  3. Kiểm tra bằng `/diagnostics` hoặc `/tests` để đảm bảo hoạt động ổn định."
                )
            else:
                mode_tag = f"Idea #{selected_opt.get('number', 1)}" if selected_opt else "Custom Idea"
                msg = (
                    f"### Confirmed Direction ({mode_tag}): {chosen_label}\n"
                    f"- **Original Goal:** `{orig_goal or chosen_direction}`\n"
                    f"- **Selected Approach:** {chosen_direction}\n"
                    f"- **Target Workspace:** `{workspace}` ({rmap['fileCount']} files)\n"
                    f"- **Key Files:**\n{top_files}\n"
                    f"- **Action Plan:**\n"
                    f"  1. Execute **{chosen_label}** across `{Path(workspace).name}`.\n"
                    f"  2. Preserve backward compatibility and existing user settings.\n"
                    f"  3. Validate with `/diagnostics` or `/tests` for zero regressions."
                )
            res = _rt._format_reply(msg, expression="happy", status="completed", language=lang, session_ctx=session_ctx)
            res["clarificationResolved"] = {
                "mode": selection_mode,
                "originalPrompt": orig_goal,
                "selectedOption": selected_opt,
                "chosenDirection": chosen_direction,
            }
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

        cands = pending_clar.get("candidates") if isinstance(pending_clar.get("candidates"), list) else []
        chosen = ""
        if num_match and cands:
            c_idx = int(num_match.group(1)) - 1
            if 0 <= c_idx < len(cands):
                chosen = str(cands[c_idx])
        if not chosen:
            chosen, _ = _rt._resolve_conversational_target(prompt, session_ctx, expect_dir=False)
        if not chosen and cands:
            for c_path in cands:
                if Path(c_path).name.lower() in prompt.lower():
                    chosen = str(c_path)
                    break
        if not chosen and cands:
            chosen = cands[0]
        session_ctx["pendingClarification"] = None
        if chosen:
            session_ctx["lastFile"] = chosen
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            orig_goal = str(pending_clar.get("originalPrompt") or f"đọc tệp {chosen}")
            return _rt.execute_agent_turn(
                {**options, "prompt": f"{orig_goal} {chosen}"},
                companion_root=companion_root,
                host_root=host_root,
            )

    # 4b. Interactive Clarification (`clarify_task` / `/clarify` / `/grill-me` / underspecified prompt)
    if kind == "clarify_task":
        msg, clar_payload = _rt._generate_task_clarification(prompt, lang, session_ctx)
        session_ctx["pendingClarification"] = {
            "kind": "task_clarification",
            "originalPrompt": clar_payload["originalPrompt"],
            "question": clar_payload["question"],
            "options": clar_payload["options"],
        }
        _rt.save_session_context(session_ctx, now_ms=now_ms)
        res = _rt._format_reply(
            msg,
            expression="thinking",
            status="awaiting_clarification",
            language=lang,
            session_ctx=session_ctx,
            clarification=clar_payload,
        )
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

    # 5. Conversational Confirmation / Rejection for pending permission, delete, or memory forget
    if kind == "confirmation_response":
        decision = intent["decision"]
        if isinstance(session_ctx.get("pendingDesktopControl"), dict):
            pdc = dict(session_ctx.get("pendingDesktopControl") or {})
            pdc_cid = str(pdc.get("confirmId") or session_ctx.get("pendingConfirmId") or "")
            session_ctx["pendingDesktopControl"] = None
            session_ctx["pendingConfirmId"] = ""
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            pdc_res_state = "confirmed" if decision == "confirm" else "cancelled"
            desk_out: dict | None = None
            if decision == "confirm":
                pdc_act = str(pdc.get("action") or "")
                pdc_tgt = str(pdc.get("target") or "")
                pdc_val = str(pdc.get("value") or "")
                try:
                    desk_out = desktop_control.manage_desktop(action=pdc_act, target=pdc_tgt, value=pdc_val)
                    ok_exec = bool(desk_out.get("ok", True)) and desk_out.get("status") != "failed"
                    msg = str(desk_out.get("summary") or f"Executed {pdc_act}.")
                    res = _rt._format_reply(
                        msg,
                        expression="happy" if ok_exec else "sad",
                        status="completed" if ok_exec else "failed",
                        language=lang,
                        requires_confirmation=False,
                        session_ctx=session_ctx,
                    )
                except DesktopControlError as exc:
                    pdc_res_state = "failed"
                    msg = f"Lỗi thực thi `{pdc_act}`: {exc}" if lang == "vi" else f"Failed `{pdc_act}`: {exc}"
                    res = _rt._format_reply(msg, expression="sad", status="failed", language=lang, session_ctx=session_ctx)
            else:
                msg = (
                    "Đã huỷ thao tác hệ thống đang chờ."
                    if lang == "vi"
                    else "Cancelled pending system control action."
                )
                res = _rt._format_reply(msg, expression="idle", status="cancelled", language=lang, session_ctx=session_ctx)
            pdc_summary = a2ui_validator._clean_str(msg, 280).strip()
            history_store.lock_confirm_surfaces(pdc_cid, resolution=pdc_res_state, outcome_summary=pdc_summary)
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {
                "handled": True,
                "intent": kind,
                **({"desktopResult": desk_out} if isinstance(desk_out, dict) else {}),
                "resolvedConfirmId": pdc_cid,
                "resolvedConfirmResolution": pdc_res_state,
                "resolvedConfirmSummary": pdc_summary,
                **res,
                "userMessageId": u_id,
                "assistantMessageId": a_id,
                "historySaved": saved,
            }

        if session_ctx.get("pendingClientAction"):
            pca = dict(session_ctx.get("pendingClientAction") or {})
            pca_cid = str(pca.get("confirmId") or session_ctx.get("pendingConfirmId") or "")
            session_ctx["pendingClientAction"] = None
            session_ctx["pendingConfirmId"] = ""
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            pca_res_state = "confirmed" if decision == "confirm" else "cancelled"
            emitted_actions: list[dict] = []
            if decision == "confirm":
                p_act = str(pca.get("action") or "")
                p_tgt = str(pca.get("target") or "")
                p_val = str(pca.get("value") or "")
                if p_act == "rag_note_save":
                    saved_note = nexus_rag.save_rag_note(
                        p_tgt or "Companion Note",
                        p_val or p_tgt,
                        folder=str(pca.get("folder") or "Knowledge"),
                        vault_path=str(pca.get("vaultPath") or _rt._tctx().current_turn_nexus_vault),
                    )
                    msg = (
                        f"Đã lưu ghi chú tri thức RAG `{saved_note['title']}` vào Nexus (`{saved_note['relPath']}`) và lập chỉ mục FTS5."
                        if lang == "vi"
                        else f"Saved RAG knowledge note `{saved_note['title']}` in Nexus (`{saved_note['relPath']}`) and indexed it."
                    )
                else:
                    emitted_actions.append(pca)
                    label_tgt = p_tgt or p_val
                    if p_act == "todo_add":
                        msg = (
                            f"Đã xác nhận và thêm việc cần làm vào Todo: `{label_tgt}`."
                            if lang == "vi"
                            else f"Confirmed and added Todo task: `{label_tgt}`."
                        )
                    elif p_act == "quicknote_add":
                        msg = (
                            f"Đã xác nhận và lưu ghi chú vào QuickNotes (`{p_tgt or 'Companion Note'}`)."
                            if lang == "vi"
                            else f"Confirmed and saved note to QuickNotes (`{p_tgt or 'Companion Note'}`)."
                        )
                    else:
                        msg = (
                            f"Đã xác nhận và thực thi thao tác `{p_act}`."
                            if lang == "vi"
                            else f"Confirmed and executed `{p_act}`."
                        )
                res = _rt._format_reply(
                    msg,
                    expression="happy",
                    status="completed",
                    language=lang,
                    requires_confirmation=False,
                    session_ctx=session_ctx,
                )
            else:
                msg = (
                    "Đã huỷ thao tác ghi đang chờ; dữ liệu Todo, QuickNotes và Nexus được giữ nguyên."
                    if lang == "vi"
                    else "Cancelled pending write action; Todo, QuickNotes, and Nexus remain unchanged."
                )
                res = _rt._format_reply(msg, expression="idle", status="cancelled", language=lang, session_ctx=session_ctx)
            pca_summary = a2ui_validator._clean_str(msg, 280).strip()
            history_store.lock_confirm_surfaces(pca_cid, resolution=pca_res_state, outcome_summary=pca_summary)
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {
                "handled": True,
                "intent": kind,
                "clientActions": emitted_actions,
                "resolvedConfirmId": pca_cid,
                "resolvedConfirmResolution": pca_res_state,
                "resolvedConfirmSummary": pca_summary,
                **res,
                "userMessageId": u_id,
                "assistantMessageId": a_id,
                "historySaved": saved,
            }

        if session_ctx.get("pendingMemoryForget"):
            mem_target = session_ctx.get("pendingMemoryForget")
            mem_cid = str((mem_target or {}).get("confirmId") or session_ctx.get("pendingConfirmId") or "")
            session_ctx["pendingMemoryForget"] = None
            session_ctx["pendingConfirmId"] = ""
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            mem_res_state = "confirmed" if decision == "confirm" else "cancelled"
            if decision == "confirm":
                if mem_target.get("all"):
                    cnt = memory_store.forget_all()
                    msg = (
                        f"Đã xoá {cnt} ghi nhớ trong bộ nhớ Companion. Lưu ý: các bản sao trong Obsidian hoặc bản backup bên ngoài (nếu có) không bị xoá."
                        if lang == "vi"
                        else f"Removed {cnt} saved memory item(s) from Companion's local store. Note: external Obsidian notes or backups may remain."
                    )
                else:
                    memory_store.forget_one(int(mem_target["id"]))
                    msg = (
                        f"Đã xoá ghi nhớ #{mem_target['id']} ('{mem_target.get('text', '')}'). Các bản sao hoặc backup bên ngoài không bị thay đổi."
                        if lang == "vi"
                        else f"Forgot memory #{mem_target['id']} ('{mem_target.get('text', '')}'). External copies or backups remain unchanged."
                    )
                res = _rt._format_reply(msg, expression="happy", status="completed", language=lang, session_ctx=session_ctx)
            else:
                msg = "Đã huỷ yêu cầu xoá ghi nhớ; dữ liệu được giữ nguyên." if lang == "vi" else "Cancelled memory deletion; your saved memories are unchanged."
                res = _rt._format_reply(msg, expression="idle", status="cancelled", language=lang, session_ctx=session_ctx)
            mem_summary = a2ui_validator._clean_str(msg, 280).strip()
            history_store.lock_confirm_surfaces(mem_cid, resolution=mem_res_state, outcome_summary=mem_summary)
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {
                "handled": True,
                "intent": kind,
                "resolvedConfirmId": mem_cid,
                "resolvedConfirmResolution": mem_res_state,
                "resolvedConfirmSummary": mem_summary,
                **res,
                "userMessageId": u_id,
                "assistantMessageId": a_id,
                "historySaved": saved,
            }

        if session_ctx.get("pendingDeletePath"):
            del_path = session_ctx.get("pendingDeletePath")
            del_cid = str(session_ctx.get("pendingDeleteConfirmId") or session_ctx.get("pendingConfirmId") or "")
            session_ctx["pendingDeletePath"] = ""
            session_ctx["pendingDeleteConfirmId"] = ""
            session_ctx["pendingConfirmId"] = ""
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            del_res_state = "confirmed" if decision == "confirm" else "cancelled"
            if decision == "confirm":
                _rt.agent_file_op({"op": "delete", "targetPath": del_path, "confirmStep": 0, "nowMs": now_ms})
                _rt.agent_file_op({"op": "delete", "targetPath": del_path, "confirmStep": 1, "nowMs": now_ms + 1})
                deleted = _rt.agent_file_op({"op": "delete", "targetPath": del_path, "confirmStep": 2, "nowMs": now_ms + 2})
                msg = (
                    f"Đã xoá `{Path(del_path).name}` theo xác nhận của bạn ({deleted['summary']}). Bạn có thể nói 'hoàn tác' nếu muốn khôi phục tệp văn bản vừa xoá."
                    if lang == "vi"
                    else f"Deleted `{Path(del_path).name}` per your confirmation ({deleted['summary']}). You can say 'undo' to restore a deleted text file."
                )
                res = _rt._format_reply(msg, expression="happy", status="completed", language=lang, session_ctx=session_ctx)
            else:
                _rt.agent_file_op({"op": "cancel_delete", "targetPath": del_path, "nowMs": now_ms})
                msg = f"Đã huỷ xoá `{Path(del_path).name}`. Tệp vẫn an toàn." if lang == "vi" else f"Cancelled deleting `{Path(del_path).name}`. The file was not touched."
                res = _rt._format_reply(msg, expression="idle", status="cancelled", language=lang, session_ctx=session_ctx)
            del_summary = a2ui_validator._clean_str(msg, 280).strip()
            history_store.lock_confirm_surfaces(del_cid, resolution=del_res_state, outcome_summary=del_summary)
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {
                "handled": True,
                "intent": kind,
                "resolvedConfirmId": del_cid,
                "resolvedConfirmResolution": del_res_state,
                "resolvedConfirmSummary": del_summary,
                **res,
                "userMessageId": u_id,
                "assistantMessageId": a_id,
                "historySaved": saved,
            }

        resolved_conf = resolve_pending_confirmation(decision="confirm" if decision == "confirm" else "cancel", source="user_prompt", now_ms=now_ms)
        if resolved_conf:
            res_cid = str(resolved_conf.get("confirmId") or "")
            res_state = "confirmed" if decision == "confirm" else "cancelled"
            session_ctx["pendingConfirmId"] = ""
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            if decision == "confirm":
                payload = resolved_conf.get("payload") or {}
                grant_msg = f"Đã xác nhận và cấp quyền cho `{resolved_conf['targetPath']}`." if lang == "vi" else f"Confirmed and granted permission for `{resolved_conf['targetPath']}`."
                grant_summary = a2ui_validator._clean_str(grant_msg, 280).strip()
                if resolved_conf["actionKind"] == "grant_directory":
                    grant_permission(
                        "directory",
                        target=resolved_conf["targetPath"],
                        levels=payload.get("levels") or ["read", "write", "execute"],
                        ttl_ms=int(payload.get("ttlMs") or 3600_000),
                        source="user_prompt",
                        now_ms=now_ms,
                    )
                    history_store.lock_confirm_surfaces(res_cid, resolution=res_state, outcome_summary=grant_summary)
                    resume_prompt = payload.get("originalPrompt")
                    if resume_prompt:
                        resumed = _rt.execute_agent_turn(
                            {**options, "prompt": resume_prompt},
                            companion_root=companion_root,
                            host_root=host_root,
                        )
                        if isinstance(resumed, dict):
                            resumed.setdefault("resolvedConfirmId", res_cid)
                            resumed.setdefault("resolvedConfirmResolution", res_state)
                            resumed.setdefault("resolvedConfirmSummary", grant_summary)
                        return resumed
                elif resolved_conf["actionKind"] == "tainted_tool_escalation":
                    tool_name = str(payload.get("tool") or resolved_conf.get("targetPath") or "").strip()
                    tool_args = payload.get("args") if isinstance(payload.get("args"), dict) else {}
                    tool_out = ""
                    if tool_name:
                        try:
                            tool_out = _rt._execute_llm_tool_call(
                                {"name": tool_name, "args": tool_args},
                                session_ctx,
                                companion_root or Path(__file__).resolve().parents[2],
                                now_ms,
                            )
                        except Exception as exc:
                            fail_msg = (
                                f"Thực thi `{tool_name}` sau xác nhận gặp lỗi: {exc}"
                                if lang == "vi"
                                else f"Confirmed `{tool_name}` failed: {exc}"
                            )
                            fail_sum = a2ui_validator._clean_str(fail_msg, 280).strip()
                            history_store.lock_confirm_surfaces(res_cid, resolution="failed", outcome_summary=fail_sum)
                            res = _rt._format_reply(fail_msg, expression="sad", status="failed", language=lang, session_ctx=session_ctx)
                            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
                            return {
                                "handled": True,
                                "intent": kind,
                                "resolvedConfirmId": res_cid,
                                "resolvedConfirmResolution": "failed",
                                "resolvedConfirmSummary": fail_sum,
                                **res,
                                "userMessageId": u_id,
                                "assistantMessageId": a_id,
                                "historySaved": saved,
                            }
                    if _rt._is_tool_failure_output(tool_out):
                        fail_msg = (
                            f"Đã xác nhận `{tool_name}`, nhưng thao tác không thực thi được:\n\n{tool_out[:1000]}"
                            if lang == "vi"
                            else f"Confirmed `{tool_name}`, but execution did not succeed:\n\n{tool_out[:1000]}"
                        )
                        fail_sum = a2ui_validator._clean_str(fail_msg, 280).strip()
                        history_store.lock_confirm_surfaces(res_cid, resolution="failed", outcome_summary=fail_sum)
                        res = _rt._format_reply(fail_msg, expression="sad", status="failed", language=lang, session_ctx=session_ctx)
                        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
                        return {
                            "handled": True,
                            "intent": kind,
                            "resolvedConfirmId": res_cid,
                            "resolvedConfirmResolution": "failed",
                            "resolvedConfirmSummary": fail_sum,
                            **res,
                            "userMessageId": u_id,
                            "assistantMessageId": a_id,
                            "historySaved": saved,
                        }
                    if _rt._is_gui_tool_call(tool_name, tool_args) and bool(_rt._tctx().live_gui_control):
                        session_ctx["guiApprovedUntilMs"] = int(now_ms) + 300_000
                        _rt.save_session_context(session_ctx, now_ms=now_ms)
                    grant_msg = (
                        f"Đã xác nhận và thực thi `{tool_name}`." + (f"\n\n{tool_out[:1200]}" if tool_out else "")
                        if lang == "vi"
                        else f"Confirmed and executed `{tool_name}`." + (f"\n\n{tool_out[:1200]}" if tool_out else "")
                    )
                    grant_summary = a2ui_validator._clean_str(grant_msg, 280).strip()
                    history_store.lock_confirm_surfaces(res_cid, resolution=res_state, outcome_summary=grant_summary)
                else:
                    history_store.lock_confirm_surfaces(res_cid, resolution=res_state, outcome_summary=grant_summary)
                msg = grant_msg
                res_summary = grant_summary
                res = _rt._format_reply(msg, expression="happy", status="completed", language=lang, session_ctx=session_ctx)
            else:
                msg = "Đã từ chối cấp quyền và huỷ thao tác đang chờ." if lang == "vi" else "Denied permission and cancelled the pending action."
                res_summary = a2ui_validator._clean_str(msg, 280).strip()
                history_store.lock_confirm_surfaces(res_cid, resolution=res_state, outcome_summary=res_summary)
                res = _rt._format_reply(msg, expression="idle", status="cancelled", language=lang, session_ctx=session_ctx)
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {
                "handled": True,
                "intent": kind,
                "resolvedConfirmId": res_cid,
                "resolvedConfirmResolution": res_state,
                "resolvedConfirmSummary": res_summary,
                **res,
                "userMessageId": u_id,
                "assistantMessageId": a_id,
                "historySaved": saved,
            }

    # 6. Resume from checkpoint / remaining steps
    if kind == "resume":
        last_run = latest_resumable_run()
        rem_steps = session_ctx.get("remainingSteps") or (last_run["checkpoint"].get("remainingSteps") if last_run else [])
        if last_run and last_run["status"] == "uncertain_after_crash":
            uncertain = last_run["checkpoint"].get("uncertainSteps") or []
            if lang == "vi":
                msg = (
                    f"Phiên chạy trước (`{last_run['runId']}`) bị ngắt giữa chừng. "
                    f"Mình đã đối chiếu trạng thái đĩa cho {len(uncertain)} thao tác dở dang và **không tự ý chạy lặp lại** thao tác có tác dụng phụ. "
                )
            else:
                msg = (
                    f"Previous run (`{last_run['runId']}`) was interrupted. "
                    f"I reconciled disk state for {len(uncertain)} in-flight step(s) without blindly repeating side effects. "
                )
            if rem_steps:
                next_goal = rem_steps.pop(0)
                session_ctx["remainingSteps"] = rem_steps
                _rt.save_session_context(session_ctx, now_ms=now_ms)
                sub = _rt.execute_agent_turn({**options, "prompt": next_goal, "persistHistory": False}, companion_root, host_root)
                combined = msg + "\n" + sub.get("text", "")
                res = _rt._format_reply(combined, expression="happy", status="completed", run_id=last_run["runId"], language=lang, session_ctx=session_ctx)
            else:
                _rt.finish_run(last_run["runId"], status="completed", now_ms=now_ms)
                res = _rt._format_reply(msg + ("Không còn bước nào tồn đọng." if lang == "vi" else "No remaining steps queued."), expression="happy", status="completed", run_id=last_run["runId"], language=lang, session_ctx=session_ctx)
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {"handled": True, "intent": "resume", **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

        if rem_steps:
            next_goal = rem_steps.pop(0)
            session_ctx["remainingSteps"] = rem_steps
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            return _rt.execute_agent_turn({**options, "prompt": next_goal}, companion_root, host_root)

        msg = "Hiện không có phần công việc nào đang tạm dừng trong checkpoint." if lang == "vi" else "There are no paused steps waiting in the checkpoint."
        res = _rt._format_reply(msg, expression="idle", status="completed", language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": "resume", **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}


    return None

def handle_governance_turn(_rt, ctx: TurnContext) -> dict | None:
    (prompt, folded_prompt, lang, intent, kind, options, session_ctx, companion_root, host_root, now_ms, persist_history, allow_screenshot, sudo_password_opt, reconciled, attached_info, run_id, receipts, observations) = _unpack_ctx(ctx)
    if kind == "permission_manage":
        sub = intent["subkind"]
        if sub == "inspect":
            info = inspect_permissions({"nowMs": now_ms})
            dirs_summary = ", ".join(f"`{d['path']}` ({'/'.join(d['levels'])})" for d in info["directories"][:5]) or "none"
            net_str = "bật" if info["networkAllowed"] else "tắt (local-only)"
            msg = (
                f"Quyền hiệu lực hiện tại:\n- Toàn quyền trong User Home (`{Path.home()}`): {'bật' if info.get('homeFullAccess', True) else 'tắt'}\n- Đường dẫn hệ thống (ngoài Home): yêu cầu xác nhận + mật khẩu `sudo`\n- Thư mục: {dirs_summary}\n- Mạng ngoài: {net_str}\n- Công cụ đang bật: {', '.join(k for k, v in info['tools'].items() if v)}"
                if lang == "vi"
                else f"Effective permissions:\n- User Home (`{Path.home()}`) full access: {'enabled' if info.get('homeFullAccess', True) else 'disabled'}\n- System paths (outside Home): require confirmation + `sudo` password\n- Directories: {dirs_summary}\n- External network: {'enabled' if info['networkAllowed'] else 'disabled (local-only)'}\n- Active tools: {', '.join(k for k, v in info['tools'].items() if v)}"
            )
        elif sub == "revoke":
            folded = _rt._fold_ascii(prompt)
            target_path = _rt._extract_path_from_text(prompt, session_ctx)
            if target_path:
                revoke_permission("directory", target=target_path, now_ms=now_ms)
                msg = f"Đã thu hồi quyền truy cập thư mục `{target_path}`." if lang == "vi" else f"Revoked directory permission for `{target_path}`."
            elif "shell" in folded or "lenh" in folded or "script" in folded:
                revoke_permission("tool", target="shell_run", now_ms=now_ms)
                msg = "Đã thu hồi quyền chạy lệnh shell/script." if lang == "vi" else "Revoked shell/script execution permission."
            else:
                revoke_permission(revoke_all=True, now_ms=now_ms)
                msg = "Đã thu hồi các quyền mở rộng; chỉ giữ quyền đọc cơ bản theo từng yêu cầu." if lang == "vi" else "Revoked extended permissions; keeping only per-request read access."
        else:
            target_path = _rt._extract_path_from_text(prompt, session_ctx) or session_ctx.get("lastDirectory") or str(Path.home())
            m_ttl = re.search(r"(\d+)\s*(?:phut|minutes|min)", _rt._fold_ascii(prompt))
            ttl_ms = int(m_ttl.group(1)) * 60_000 if m_ttl else 3600_000
            grant_permission("directory", target=target_path, levels=["read", "write", "execute"], ttl_ms=ttl_ms, source="user_prompt", now_ms=now_ms)
            msg = (
                f"Đã cấp quyền đọc/ghi/thực thi cho `{target_path}` (thời hạn {ttl_ms // 60000} phút)."
                if lang == "vi"
                else f"Granted read/write/execute permission for `{target_path}` (TTL {ttl_ms // 60000} min)."
            )
        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

    if kind == "rule_manage":
        sub = intent["subkind"]
        if sub == "list":
            rstate = load_rules_state(now_ms)
            rules = rstate.get("rules", [])
            rules_txt = str(rstate.get("rulesText") or "").strip()
            parts = []
            if rules_txt:
                parts.append(
                    (f"**Quy tắc hành vi (Rules):**\n{rules_txt}" if lang == "vi" else f"**Active Behavioral Rules:**\n{rules_txt}")
                )
            if rules:
                lines = [
                    f"- `{r['ruleId']}` ({r['triggerType']}, {'bật' if r['enabled'] else 'tắt'}): {r['taskPrompt']}"
                    for r in rules[:8]
                ]
                parts.append(
                    ("Danh sách quy tắc tự động:\n" if lang == "vi" else "Configured background rules:\n") + "\n".join(lines)
                )
            elif not parts:
                parts.append("Hiện chưa có quy tắc tự động nào được bật." if lang == "vi" else "No proactive background rules are currently configured.")
            msg = "\n\n".join(parts)
        elif sub == "reset":
            rstate = set_rules_text(reset=True, now_ms=now_ms)
            msg = (
                f"Đã khôi phục Quy tắc (Rules) về mặc định:\n{rstate.get('rulesText', DEFAULT_RULES_TEXT)}"
                if lang == "vi"
                else f"Reset Rules to default:\n{rstate.get('rulesText', DEFAULT_RULES_TEXT)}"
            )
        elif sub == "disable":
            m_id = re.search(r"\b(rule_[0-9a-f]{8,16})\b", prompt)
            if m_id:
                set_rule_enabled(rule_id=m_id.group(1), enabled=False, now_ms=now_ms)
                msg = f"Đã tắt quy tắc `{m_id.group(1)}`." if lang == "vi" else f"Disabled rule `{m_id.group(1)}`."
            else:
                rm_query = ""
                if re.match(r"^/rules?\b", _rt._fold_ascii(prompt)):
                    rm_query = re.sub(
                        r"^/rules?\b\s*(?:disable|delete|remove|stop|tat|xoa|huy)\s*:?\s*",
                        "",
                        prompt.strip(),
                        flags=re.IGNORECASE,
                    ).strip()
                folded_rm = _rt._fold_ascii(rm_query)
                if rm_query and folded_rm not in ("all", "tat ca", "toan bo", "everything", "rules"):
                    rm_res = remove_instruction_rule(rm_query, now_ms=now_ms)
                    removed_lines = rm_res.get("removedLines") or []
                    if removed_lines:
                        msg = (
                            f"Đã xoá khỏi Quy tắc (Rules): `{removed_lines[0]}`\n\n**Quy tắc hiện tại:**\n{rm_res.get('rulesText', '')}"
                            if lang == "vi"
                            else f"Removed from Rules: `{removed_lines[0]}`\n\n**Active Rules:**\n{rm_res.get('rulesText', '')}"
                        )
                    else:
                        set_rule_enabled(disable_all=True, enabled=False, now_ms=now_ms)
                        msg = "Đã tắt toàn bộ quy tắc tự khởi việc." if lang == "vi" else "Disabled all proactive background rules."
                else:
                    set_rule_enabled(disable_all=True, enabled=False, now_ms=now_ms)
                    msg = "Đã tắt toàn bộ quy tắc tự khởi việc." if lang == "vi" else "Disabled all proactive background rules."
        else:
            folded = _rt._fold_ascii(prompt)
            planner_events = options.get("plannerEvents") if isinstance(options.get("plannerEvents"), list) else []
            m_time = re.search(r"\b(\d{1,2}:\d{2})\b", prompt)
            m_ev = re.search(r"\b(evt_[A-Za-z0-9_\-]+)\b", prompt)
            is_trigger_rule = bool(
                m_time
                or m_ev
                or planner_events
                or any(
                    kw in folded
                    for kw in (
                        "focus", "pomodoro", "planner", "when ", "every ",
                        "khi su kien", "khi bat dau", "sau khi ket thuc", "moi ngay",
                    )
                )
            )
            if not is_trigger_rule and re.match(r"^/rules?\b", folded):
                clean_rule_line = re.sub(r"^/rules?\b\s*(?:add|create|set|them|tao)?\s*:?\s*", "", prompt.strip(), flags=re.IGNORECASE).strip()
                rstate = append_instruction_rule(clean_rule_line or prompt.strip(), now_ms=now_ms)
                msg = (
                    f"Đã thêm vào Quy tắc (Rules): `- {clean_rule_line}`\n\n**Quy tắc hiện tại:**\n{rstate.get('rulesText', '')}"
                    if lang == "vi"
                    else f"Added to Rules: `- {clean_rule_line}`\n\n**Active Rules:**\n{rstate.get('rulesText', '')}"
                )
            else:
                if "focus" in folded or "pomodoro" in folded:
                    ttype = "focus_end"
                    ev_id = ""
                    hm = ""
                elif m_time and "planner" not in folded and not m_ev:
                    ttype = "schedule_time"
                    ev_id = ""
                    hm = m_time.group(1)
                else:
                    ttype = "planner_event"
                    ev_id = m_ev.group(1) if m_ev else (str(planner_events[0].get("id")) if planner_events else "evt_planner_default")
                    hm = ""
                created = create_or_update_rule(
                    trigger_type=ttype,
                    task_prompt=prompt,
                    event_id=ev_id,
                    time_hm=hm,
                    planner_events=planner_events,
                    now_ms=now_ms,
                )
                msg = (
                    f"Đã tạo quy tắc `{created['ruleId']}` (nguồn: `{ttype}`, giới hạn: tối đa {created['budget']['maxTurns']} vòng / {created['budget']['maxRunsPerDay']} lần mỗi ngày, không chiếm quyền chuột/bàn phím)."
                    if lang == "vi"
                    else f"Created rule `{created['ruleId']}` (trigger: `{ttype}`, budget: max {created['budget']['maxTurns']} turns / {created['budget']['maxRunsPerDay']} runs per day, no GUI input takeover)."
                )
        latest_rules = load_rules_state(now_ms)
        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, "agentRules": latest_rules, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

    if kind == "memory_manage":
        sub = intent["subkind"]
        if sub == "list":
            items = memory_store.list_all()
            if not items:
                msg = "Bộ nhớ hiện đang trống." if lang == "vi" else "Your saved memory list is currently empty."
            else:
                rows = [f"- #{m['id']} ({m['scope']}): {m['text']}" for m in items[:16]]
                msg = ("Các ghi nhớ đã lưu:\n" if lang == "vi" else "Saved memories:\n") + "\n".join(rows)
            _rt.finish_run(run_id, status="completed", now_ms=now_ms)
            res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        elif sub == "save":
            cleaned = re.sub(
                r"^(?:hãy\s+|vui lòng\s+|please\s+)?(?:nhớ rằng|ghi nhớ:?|lưu vào bộ nhớ:?|remember that|save to memory:?|please remember)\s*",
                "",
                prompt,
                flags=re.IGNORECASE,
            ).strip()
            mem_id = memory_store.remember_confirmed(
                text=(cleaned or prompt)[:300],
                scope="shared",
                consent=True,
                expires_ms=0,
            )
            msg = (
                f"Đã lưu vào bộ nhớ (#{mem_id}): \"{cleaned or prompt}\"."
                if lang == "vi"
                else f"Saved to memory (#{mem_id}): \"{cleaned or prompt}\"."
            )
            _rt.finish_run(run_id, status="completed", now_ms=now_ms)
            res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        else:
            items = memory_store.list_all()
            folded = _rt._fold_ascii(prompt)
            query_words = [
                w for w in re.sub(r"^(?:hay\s+|vui long\s+|please\s+)?(?:quen|xoa|forget|delete)\s+(?:ghi nho|bo nho|memory)\s*", "", folded).split()
                if len(w) >= 2 and w not in ("tat", "ca", "all", "everything", "toan", "bo")
            ]
            matched_mem = None
            if not any(k in folded for k in ("tat ca", "toan bo", "all memories", "everything")):
                for m in items:
                    m_folded = _rt._fold_ascii(m["text"])
                    if f"#{m['id']}" in prompt or (query_words and any(w in m_folded for w in query_words)):
                        matched_mem = m
                        break
            if matched_mem:
                mem_cid = _rt._issue_confirm_id("conf")
                session_ctx["pendingMemoryForget"] = {"id": matched_mem["id"], "text": matched_mem["text"], "all": False, "confirmId": mem_cid}
                session_ctx["pendingConfirmId"] = mem_cid
                _rt.save_session_context(session_ctx, now_ms=now_ms)
                msg = (
                    f"Bạn có chắc muốn xoá ghi nhớ #{matched_mem['id']} (\"{matched_mem['text']}\") khỏi Companion không? "
                    "Hãy trả lời 'đồng ý' để xác nhận hoặc 'huỷ' để giữ lại (lưu ý: các bản sao hoặc backup bên ngoài sẽ không bị xoá)."
                    if lang == "vi"
                    else f"Confirm deleting memory #{matched_mem['id']} (\"{matched_mem['text']}\") from Companion? "
                         "Reply 'yes' to confirm or 'cancel' to keep it (external copies or backups will not be erased)."
                )
                _rt.finish_run(run_id, status="awaiting_confirmation", now_ms=now_ms)
                res = _rt._format_reply(msg, expression="alert", status="awaiting_confirmation", run_id=run_id, language=lang, requires_confirmation=True, confirm_id=mem_cid, session_ctx=session_ctx)
            elif items:
                mem_cid = _rt._issue_confirm_id("conf")
                session_ctx["pendingMemoryForget"] = {"all": True, "confirmId": mem_cid}
                session_ctx["pendingConfirmId"] = mem_cid
                _rt.save_session_context(session_ctx, now_ms=now_ms)
                msg = (
                    f"Bạn muốn xoá toàn bộ {len(items)} ghi nhớ đã lưu trong Companion phải không? Trả lời 'đồng ý' để xác nhận (bản sao/backup bên ngoài không bị ảnh hưởng)."
                    if lang == "vi"
                    else f"Do you want to delete all {len(items)} saved memories in Companion? Reply 'yes' to confirm (external copies/backups are not affected)."
                )
                _rt.finish_run(run_id, status="awaiting_confirmation", now_ms=now_ms)
                res = _rt._format_reply(msg, expression="alert", status="awaiting_confirmation", run_id=run_id, language=lang, requires_confirmation=True, confirm_id=mem_cid, session_ctx=session_ctx)
            else:
                msg = "Hiện không có ghi nhớ nào để xoá." if lang == "vi" else "There are no saved memories to delete."
                _rt.finish_run(run_id, status="completed", now_ms=now_ms)
                res = _rt._format_reply(msg, expression="idle", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

    if kind == "profile_manage":
        raw_clean = re.sub(r"^/profiles?\s*", "", prompt.strip(), flags=re.IGNORECASE).strip()
        clean_folded = _rt._fold_ascii(raw_clean)
        prof_meta: dict = {}
        mem_on = bool(options.get("memoryEnabled", True))

        if clean_folded.startswith(("refresh", "scan", "distill", "lam moi", "cap nhat", "quet")):
            dist = user_profile_store.distill_from_memories_and_nexus(memory_enabled=mem_on, now_ms=now_ms)
            prof_meta["profile"] = dist["profile"]
            cnt = len(dist.get("created") or [])
            msg = (
                f"Đã quét bộ nhớ & Nexus: phát hiện **{cnt}** gợi ý hồ sơ đang chờ xác nhận (`pending`)."
                if lang == "vi"
                else f"Scanned memories & Nexus: found **{cnt}** pending profile candidate(s) awaiting confirmation."
            )
        elif re.match(r"^(?:confirm|approve|accept|xac nhan|dong y)\s+([A-Za-z0-9_\-]+)", clean_folded):
            tid = raw_clean.split()[1].strip()
            tr = user_profile_store.confirm_trait(tid, now_ms=now_ms)
            prof_meta["profile"] = user_profile_store.get_profile_summary()
            msg = (
                f"Đã xác nhận thuộc tính hồ sơ `{tr['id']}` (`{tr['category']}`): {tr['value']}."
                if lang == "vi"
                else f"Confirmed profile trait `{tr['id']}` (`{tr['category']}`): {tr['value']}."
            )
        elif re.match(r"^(?:reject|dismiss|deny|tu choi|bo qua)\s+([A-Za-z0-9_\-]+)", clean_folded):
            tid = raw_clean.split()[1].strip()
            tr = user_profile_store.reject_trait(tid, now_ms=now_ms)
            prof_meta["profile"] = user_profile_store.get_profile_summary()
            msg = (
                f"Đã từ chối gợi ý hồ sơ `{tr['id']}` (`{tr['value']}`)."
                if lang == "vi"
                else f"Rejected profile suggestion `{tr['id']}` (`{tr['value']}`)."
            )
        elif re.match(r"^(?:delete|remove|rm|xoa)\s+([A-Za-z0-9_\-]+)", clean_folded):
            tid = raw_clean.split()[1].strip()
            ok_del = user_profile_store.delete_trait(tid, now_ms=now_ms)
            prof_meta["profile"] = user_profile_store.get_profile_summary()
            msg = (
                (f"Đã xoá thuộc tính `{tid}` khỏi hồ sơ." if ok_del else f"Không tìm thấy thuộc tính `{tid}`.")
                if lang == "vi"
                else (f"Deleted profile trait `{tid}`." if ok_del else f"Profile trait `{tid}` was not found.")
            )
        elif re.match(r"^(?:set|save|add|luu|them)\s+", clean_folded):
            body_set = re.sub(r"^(?:set|save|add|luu|them)\s+", "", raw_clean, flags=re.IGNORECASE).strip()
            if ":" in body_set:
                cat_part, val_part = [p.strip() for p in body_set.split(":", 1)]
            else:
                cat_part, val_part = "workflow_style", body_set
            saved_tr = user_profile_store.upsert_confirmed_trait(cat_part, val_part, source="manual", now_ms=now_ms)
            prof_meta["profile"] = user_profile_store.get_profile_summary()
            msg = (
                f"Đã lưu vào hồ sơ (`{saved_tr['category']}`, id `{saved_tr['id']}`): {saved_tr['value']}."
                if lang == "vi"
                else f"Saved to user profile (`{saved_tr['category']}`, id `{saved_tr['id']}`): {saved_tr['value']}."
            )
        else:
            prof = user_profile_store.get_profile_summary()
            prof_meta["profile"] = prof
            conf_rows = [f"- `{t['id']}` [{t['category']}]: {t['value']}" for t in prof["confirmed"][:12]]
            pend_rows = [f"- `{t['id']}` [{t['category']}]: {t['value']} (chờ xác nhận)" if lang == "vi" else f"- `{t['id']}` [{t['category']}]: {t['value']} (pending)" for t in prof["pending"][:10]]
            if not conf_rows and not pend_rows:
                msg = (
                    "Hồ sơ người dùng hiện đang trống. Dùng `/profile refresh` để quét từ bộ nhớ/Nexus hoặc `/profile set <danh mục>: <sở thích>`."
                    if lang == "vi"
                    else "Your structured user profile is currently empty. Use `/profile refresh` to scan memories/Nexus or `/profile set <category>: <preference>`."
                )
            else:
                sec_a = ("**Đã xác nhận:**\n" + "\n".join(conf_rows)) if conf_rows else ("**Đã xác nhận:** (chưa có)" if lang == "vi" else "**Confirmed:** (none)")
                sec_b = ("\n\n**Chờ xác nhận:**\n" + "\n".join(pend_rows)) if pend_rows else ""
                hint = "\n\nLệnh nhanh: `/profile confirm <id>`, `/profile reject <id>`, `/profile refresh`" if lang == "vi" else "\n\nCommands: `/profile confirm <id>`, `/profile reject <id>`, `/profile refresh`"
                msg = sec_a + sec_b + hint

        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, **prof_meta, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

    if kind == "pocket_manage":
        folded = _rt._fold_ascii(prompt)
        target_path = _rt._extract_path_from_text(prompt, session_ctx)
        if any(k in folded for k in ("them ", "add ")) and target_path:
            resolved = Path(target_path).expanduser().resolve(strict=False)
            state = pocket_store.dispatch({"version": 1, "consent": True, "action": "add", "urls": [resolved.as_uri()], "source": "picker"})
            msg = (
                f"Đã thêm tham chiếu metadata của `{resolved.name}` vào Pocket (tổng {len(state['items'])} mục; tệp gốc giữ nguyên tại chỗ)."
                if lang == "vi"
                else f"Added metadata reference for `{resolved.name}` to Pocket ({len(state['items'])} item(s); original file stays in place)."
            )
        elif any(k in folded for k in ("bo ", "xoa ", "remove ")) and target_path:
            items = pocket_store.dispatch({"version": 1, "consent": True, "action": "list"})["items"]
            match = next((i for i in items if target_path in i["path"] or target_path.lower() == i["name"].lower()), None)
            if match:
                pocket_store.dispatch({"version": 1, "consent": True, "action": "remove", "id": int(match["id"])})
                msg = f"Đã gỡ tham chiếu `{match['name']}` khỏi Pocket (tệp thật trên đĩa không bị xoá)." if lang == "vi" else f"Removed reference `{match['name']}` from Pocket (the file on disk was not deleted)."
            else:
                msg = "Không tìm thấy mục đó trong Pocket." if lang == "vi" else "Could not find that item in Pocket."
        elif any(k in folded for k in ("doc ", "noi dung", "read ", "content")):
            items = pocket_store.dispatch({"version": 1, "consent": True, "action": "list"})["items"]
            if not items:
                msg = "Pocket hiện đang trống." if lang == "vi" else "Pocket is currently empty."
            else:
                first_path = items[0]["path"]
                perm = _rt.check_permission("file_read", target_path=first_path, explicit_prompt_target=False, now_ms=now_ms)
                if not perm["allowed"]:
                    msg = f"Pocket giữ tham chiếu tới `{items[0]['name']}`, nhưng cần quyền đọc thư mục chứa tệp để đọc nội dung." if lang == "vi" else f"Pocket holds a reference to `{items[0]['name']}`, but read permission is required to read its content."
                else:
                    read_res = _rt.agent_file_op({"op": "access", "targetPath": first_path, "nowMs": now_ms})
                    session_ctx["lastFile"] = first_path
                    _rt.save_session_context(session_ctx, now_ms=now_ms)
                    preview = "\n".join(read_res["lines"][:20])
                    msg = (
                        f"Đã đọc tệp tham chiếu trong Pocket `{items[0]['name']}`:\n{preview}"
                        if lang == "vi"
                        else f"Read Pocket-referenced file `{items[0]['name']}`:\n{preview}"
                    )
        else:
            items = pocket_store.dispatch({"version": 1, "consent": True, "action": "list"})["items"]
            if not items:
                msg = "Trong Pocket hiện chưa có tệp nào." if lang == "vi" else "Pocket has no referenced items right now."
            else:
                listing = ", ".join(f"`{i['name']}` ({i['size']} bytes)" for i in items[:16])
                msg = f"Pocket đang lưu {len(items)} tham chiếu metadata: {listing}." if lang == "vi" else f"Pocket holds {len(items)} metadata reference(s): {listing}."
        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

    if kind == "skill_manage":
        folded = _rt._fold_ascii(prompt)
        direct_skill = str(intent.get("directSkill") or "").strip()
        raw_clean = re.sub(r"^(?:/skills?|skills?|/learn|/workflow|/reflect)\s*", "", prompt.strip(), flags=re.IGNORECASE).strip()
        clean_folded = _rt._fold_ascii(raw_clean)
        extra_skill_meta: dict = {}

        if (
            re.match(r"^proposals?(?:\s+(?:list|show|scan|refresh))?\b", clean_folded)
            or re.match(r"^scan\b", clean_folded)
        ):
            if "scan" in clean_folded or "refresh" in clean_folded:
                skill_store.synthesize_proposals_from_reflections(companion_root=companion_root, now_ms=now_ms)
            props = skill_store.list_skill_proposals(status="pending", limit=16)
            extra_skill_meta["skillProposals"] = props
            if not props:
                msg = (
                    "Hiện không có đề xuất Skill tự học nào đang chờ duyệt."
                    if lang == "vi"
                    else "There are currently no pending auto-synthesized skill proposals."
                )
            else:
                rows = [
                    f"- `{p['id']}` ({'Bổ sung' if p['mode'] == 'patch' else 'Mới'}: `{p['skillName']}`, {p.get('occurrences', 1)}x): {p.get('workflowSignature', p.get('description', ''))[:90]}"
                    if lang == "vi"
                    else f"- `{p['id']}` ({p['mode']}: `{p['skillName']}`, {p.get('occurrences', 1)}x): {p.get('workflowSignature', p.get('description', ''))[:90]}"
                    for p in props
                ]
                hint = "Dùng `/skills approve <id>` hoặc `/skills dismiss <id>` để duyệt." if lang == "vi" else "Use `/skills approve <id>` or `/skills dismiss <id>` to review."
                msg = (
                    f"Đề xuất Skill tự tổng hợp đang chờ duyệt ({len(props)}):\n" + "\n".join(rows) + f"\n\n{hint}"
                    if lang == "vi"
                    else f"Pending auto-synthesized skill proposals ({len(props)}):\n" + "\n".join(rows) + f"\n\n{hint}"
                )
        elif re.match(r"^(?:approve|duyet|chap nhan)\s+([A-Za-z0-9_\-]+)", clean_folded):
            pid = raw_clean.split()[1].strip()
            approved = skill_store.approve_skill_proposal(pid, companion_root=companion_root, now_ms=now_ms)
            sk = approved["skill"]
            extra_skill_meta["skill"] = sk["name"]
            extra_skill_meta["skillProposals"] = skill_store.list_skill_proposals(status="pending", limit=16)
            msg = (
                f"Đã kiểm chứng và kích hoạt Skill `{sk['name']}` (v{sk.get('version', '1.0.0')}) từ đề xuất `{pid}`."
                if lang == "vi"
                else f"Verified and activated Skill `{sk['name']}` (v{sk.get('version', '1.0.0')}) from proposal `{pid}`."
            )
        elif re.match(r"^(?:dismiss|reject|bo qua|tu choi)\s+([A-Za-z0-9_\-]+)", clean_folded):
            pid = raw_clean.split()[1].strip()
            skill_store.dismiss_skill_proposal(pid, now_ms=now_ms)
            extra_skill_meta["skillProposals"] = skill_store.list_skill_proposals(status="pending", limit=16)
            msg = (
                f"Đã bỏ qua đề xuất Skill `{pid}`."
                if lang == "vi"
                else f"Dismissed skill proposal `{pid}`."
            )
        elif direct_skill:
            arg_text = re.sub(rf"^/{re.escape(direct_skill)}\s*", "", prompt.strip(), flags=re.IGNORECASE).strip()
            ran = skill_store.run_skill(
                direct_skill,
                prompt=arg_text,
                companion_root=companion_root,
                workspace=session_ctx.get("lastProject") or session_ctx.get("lastDirectory"),
            )
            if ran.get("ponytailMode"):
                session_ctx["ponytailMode"] = ran["ponytailMode"]
                _rt.save_session_context(session_ctx, now_ms=now_ms)
                extra_skill_meta["ponytailMode"] = ran["ponytailMode"]
            extra_skill_meta["skill"] = ran["skill"]
            details = ran["output"] if ran["output"] else ran["instructions"][:900]
            msg = (
                f"Đã kích hoạt Skill `{ran['skill']}` (v{ran.get('version', 1)} — {ran['description']}):\n{details}"
                if lang == "vi"
                else f"Executed Skill `{ran['skill']}` (v{ran.get('version', 1)} — {ran['description']}):\n{details}"
            )
        elif (
            re.match(r"^/reflect\b", folded)
            or (re.match(r"^/workflow\b", folded) and not raw_clean)
            or re.match(r"^(?:reflections?|history|lich su)\b", clean_folded)
            or any(k in folded for k in ("rut kinh nghiem", "workflow reflections"))
        ):
            refs = skill_store.list_workflow_reflections(limit=8)
            if not refs and raw_clean:
                learned = skill_store.learn_skill(
                    raw_clean,
                    session_ctx={"workspace": session_ctx.get("lastProject") or session_ctx.get("lastDirectory"), "history": []},
                    companion_root=companion_root,
                )
                sk = learned["skill"]
                msg = (
                    f"Đã tự học và cập nhật Skill `{sk['name']}` (v{sk.get('version', 1)}): {sk['description']}"
                    if lang == "vi"
                    else f"Self-learned and updated Skill `{sk['name']}` (v{sk.get('version', 1)}): {sk['description']}"
                )
            else:
                rows = [
                    f"- `{r.get('prompt', 'task')[:60]}` ({r.get('status', 'completed')}): {r.get('lesson') or r.get('summary', '')[:120]}"
                    for r in refs
                ] or (["- (Chưa có bản ghi tự phản tư nào; dùng `/learn <quy trình>` để dạy Companion quy trình mới.)"] if lang == "vi" else ["- (No workflow reflections yet; use `/learn <workflow>` to teach Companion a new workflow.)"])
                msg = (
                    f"Nhật ký tự học & điều chỉnh quy trình ({len(refs)} mục gần nhất):\n" + "\n".join(rows)
                    if lang == "vi"
                    else f"Self-learning & workflow reflections ({len(refs)} recent entries):\n" + "\n".join(rows)
                )
        elif (
            re.match(r"^/(?:learn|workflow)\b", folded)
            or re.match(r"^(?:learn|adapt|hoc|tu hoc)\b", clean_folded)
            or any(k in folded for k in ("tu hoc", "hoc quy trinh", "luu quy trinh", "dieu chinh quy trinh", "learn skill", "learn workflow", "adapt workflow", "self-learn"))
        ):
            learn_target = re.sub(
                r"^(?:hay\s+|vui long\s+|please\s+)?(?:tu hoc\s+quy\s+trinh|tự học\s+quy\s+trình|tu hoc\s+skill|tự học\s+skill|tu hoc\s+ky\s+nang|tự học\s+kỹ\s+năng|hoc quy trinh|học quy trình|luu quy trinh|lưu quy trình|dieu chinh quy trinh|điều chỉnh quy trình|tu hoc|tự học|learn skill|learn workflow|adapt workflow|self-learn|learn)\s*:?\s*",
                "",
                raw_clean or prompt,
                flags=re.IGNORECASE,
            ).strip()
            learned = skill_store.learn_skill(
                learn_target,
                session_ctx={
                    "workspace": session_ctx.get("lastProject") or session_ctx.get("lastDirectory"),
                },
                companion_root=companion_root,
            )
            sk = learned["skill"]
            refs_str = f" (references: {', '.join(sk.get('references', []))})" if sk.get("references") else ""
            act_vi = "đã cập nhật/tinh chỉnh" if learned["action"] == "patched" else "đã tổng hợp mới"
            act_en = "patched/refined" if learned["action"] == "patched" else "synthesized new"
            msg = (
                f"Companion {act_vi} Skill `{sk['name']}` (v{sk.get('version', 1)}, chế độ `{learned['mode']}`){refs_str}:\n"
                f"{sk['description']}\n\n{sk['instructions'][:1000]}"
                if lang == "vi"
                else f"Companion {act_en} Skill `{sk['name']}` (v{sk.get('version', 1)}, mode `{learned['mode']}`){refs_str}:\n"
                     f"{sk['description']}\n\n{sk['instructions'][:1000]}"
            )
        elif (
            re.match(r"^(?:patch|update|refine|adjust|cap nhat|dieu chinh|chinh sua|bo sung)\s+", clean_folded)
            or any(k in folded for k in ("cap nhat skill", "dieu chinh skill", "chinh sua skill", "bo sung skill", "patch skill", "update skill"))
        ):
            m_pt = re.search(
                r"(?:patch|update|refine|adjust|cap nhat|cập nhật|dieu chinh|điều chỉnh|chinh sua|chỉnh sửa|bo sung|bổ sung)(?:\s+skill|\s+ky\s+nang|\s+kỹ\s+năng)?\s+([A-Za-z0-9_\-]+)\s*:\s*([\s\S]+)$",
                prompt,
                re.IGNORECASE,
            )
            if not m_pt:
                raise SkillError("invalid_skill_patch", "Usage: /skills patch <name>: <adjustment or old -> new>")
            sname = m_pt.group(1).strip()
            patch_body = m_pt.group(2).strip()
            if "->" in patch_body:
                old_part, new_part = [p.strip() for p in patch_body.split("->", 1)]
                patched = skill_store.patch_skill(sname, old_text=old_part, new_text=new_part, companion_root=companion_root)
            else:
                patched = skill_store.patch_skill(sname, append_note=patch_body, companion_root=companion_root)
            msg = (
                f"Đã cập nhật Skill `{patched['name']}` lên phiên bản v{patched.get('version', 2)} ({patched['description']})."
                if lang == "vi"
                else f"Patched Skill `{patched['name']}` to v{patched.get('version', 2)} ({patched['description']})."
            )
        elif re.match(r"^(?:create|add|tao|them)\s+", clean_folded) or any(k in folded for k in ("tao skill", "tao ky nang", "create skill")):
            m_cr = re.search(r"(?:create|add|tao|tạo|them|thêm)(?:\s+skill|\s+ky\s+nang|\s+kỹ\s+năng)?\s+([A-Za-z0-9_\-]+)\s*:\s*([\s\S]+)$", prompt, re.IGNORECASE)
            if not m_cr:
                raise SkillError("invalid_skill_spec", "Usage: /skill create <name>: <description> | <instructions>")
            sname = m_cr.group(1).strip()
            spec_body = m_cr.group(2).strip()
            if "|" in spec_body:
                desc_part, inst_part = [p.strip() for p in spec_body.split("|", 1)]
            else:
                desc_part, inst_part = spec_body[:160], spec_body
            created = skill_store.create_skill(sname, desc_part, inst_part)
            msg = (
                f"Đã tạo Skill `{created['name']}` tại `{created['path']}` ({created['description']})."
                if lang == "vi"
                else f"Created Skill `{created['name']}` at `{created['path']}` ({created['description']})."
            )
        elif re.match(r"^(?:delete|remove|rm|xoa)\s+", clean_folded) or any(k in folded for k in ("xoa skill", "delete skill")):
            sname = raw_clean.split()[-1]
            skill_store.delete_skill(sname, companion_root=companion_root)
            msg = f"Đã xoá Skill `{sname}`." if lang == "vi" else f"Deleted Skill `{sname}`."
        elif re.match(r"^(?:enable|bat|disable|tat)\s+", clean_folded) or any(k in folded for k in ("bat skill", "tat skill", "enable skill", "disable skill")):
            en = any(w in clean_folded.split()[:2] for w in ("enable", "bat"))
            sname = raw_clean.split()[-1]
            updated = skill_store.set_skill_enabled(sname, enabled=en, companion_root=companion_root)
            msg = (
                f"Đã {'bật' if updated['enabled'] else 'tắt'} Skill `{updated['name']}`."
                if lang == "vi"
                else f"{'Enabled' if updated['enabled'] else 'Disabled'} Skill `{updated['name']}`."
            )
        elif re.match(r"^(?:reference|ref)\s+", clean_folded):
            parts = raw_clean.split()
            if len(parts) < 3:
                raise SkillError("invalid_reference", "Usage: /skills reference <skill_name> <reference_file>")
            ref_res = skill_store.read_skill_reference(parts[1], parts[2], companion_root=companion_root)
            msg = (
                f"Tài liệu tham chiếu `{ref_res['reference']}` của Skill `{ref_res['skill']}`:\n{ref_res['content'][:1600]}"
                if lang == "vi"
                else f"Reference `{ref_res['reference']}` from Skill `{ref_res['skill']}`:\n{ref_res['content'][:1600]}"
            )
        elif re.match(r"^(?:inspect|info|show|view|chi tiet)\s+", clean_folded):
            sname = raw_clean.split()[-1]
            sk = skill_store.inspect_skill(sname, companion_root=companion_root)
            refs_line = f"\nReferences: {', '.join(sk.get('references', []))}" if sk.get("references") else ""
            msg = (
                f"Skill `{sk['name']}` (v{sk.get('version', 1)}, {sk['source']}, {'bật' if sk['enabled'] else 'tắt'}, dùng {sk.get('usageCount', 0)} lần):\n{sk['description']}{refs_line}\n\n{sk['instructions'][:1200]}"
                if lang == "vi"
                else f"Skill `{sk['name']}` (v{sk.get('version', 1)}, {sk['source']}, {'enabled' if sk['enabled'] else 'disabled'}, used {sk.get('usageCount', 0)}x):\n{sk['description']}{refs_line}\n\n{sk['instructions'][:1200]}"
            )
        elif (
            re.match(r"^(?:run|use|exec|chay|dung)\s+", clean_folded)
            or any(k in folded for k in ("chay skill", "dung skill", "dung ky nang", "run skill", "use skill"))
            or any(b in folded for b in ("system-diagnostics", "code-assistant", "rag-researcher", "focus-planner", "screen-copilot", "desktop-organizer", "window-workspace-layout", "git-daily-brief", "system-tuner", "clipboard-transformer", "niri-wm", "quickshell-qml", "arch-linux", "ponytail", "docx", "pdf", "xlsx"))
        ):
            m_run_sk = re.search(
                r"(?:run|use|exec|chay|chạy|dung|dùng)(?:\s+skill|\s+ky\s+nang|\s+kỹ\s+năng)?\s+([A-Za-z0-9_\-]+)(?:\s+([\s\S]+))?$",
                raw_clean,
                re.IGNORECASE,
            )
            if m_run_sk:
                sname = m_run_sk.group(1).strip()
                arg_text = (m_run_sk.group(2) or "").strip()
            else:
                matched = skill_store.match_skills(prompt, companion_root=companion_root, max_results=1)
                if not matched:
                    raise SkillError("skill_not_found", "Specify a skill name to run.")
                sname = matched[0]["name"]
                arg_text = raw_clean
            ran = skill_store.run_skill(
                sname,
                prompt=arg_text,
                companion_root=companion_root,
                workspace=session_ctx.get("lastProject") or session_ctx.get("lastDirectory"),
            )
            if ran.get("ponytailMode"):
                session_ctx["ponytailMode"] = ran["ponytailMode"]
                _rt.save_session_context(session_ctx, now_ms=now_ms)
                extra_skill_meta["ponytailMode"] = ran["ponytailMode"]
            extra_skill_meta["skill"] = ran["skill"]
            details = ran["output"] if ran["output"] else ran["instructions"][:900]
            msg = (
                f"Đã kích hoạt Skill `{ran['skill']}` ({ran['description']}):\n{details}"
                if lang == "vi"
                else f"Executed Skill `{ran['skill']}` ({ran['description']}):\n{details}"
            )
        else:
            skills = skill_store.list_skills(companion_root=companion_root)
            rows = [
                f"- `{s['name']}` (v{s.get('version', 1)}, {s['source']}, {'bật' if s['enabled'] else 'tắt'}): {s['description']}"
                for s in skills
            ]
            msg = (
                f"Danh sách Agent Skills (`SKILL.md`) hiện có ({len(skills)} kỹ năng — gõ `/<tên-skill>` để chạy hoặc `/learn` để tự học):\n" + "\n".join(rows)
                if lang == "vi"
                else f"Available Agent Skills (`SKILL.md`, {len(skills)} skill(s) — type `/<skill-name>` to run or `/learn` to self-learn):\n" + "\n".join(rows)
            )
        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, **extra_skill_meta, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

    if kind == "preference_manage":
        folded = _rt._fold_ascii(prompt)
        field = "personality"
        after_val = "lively"
        for cand in ("calm", "balanced", "energetic", "lively", "shy"):
            if cand in folded:
                field = "personality"
                after_val = cand
                break
        for cand in ("gentle", "witty", "playful", "concise"):
            if cand in folded:
                field = "dialogueTone"
                after_val = cand
                break
        prop = propose_edit({"field": field, "beforeValue": "balanced" if field == "personality" else "gentle", "afterValue": after_val, "nowMs": now_ms})
        confirmed = confirm_edit({"proposalId": prop["proposalId"], "confirmed": True, "nowMs": now_ms + 1})
        receipts.append(confirmed["receiptId"])
        msg = (
            f"Đã cập nhật thiết lập `{field}` thành `{after_val}` (receipt `{confirmed['receiptId']}`)."
            if lang == "vi"
            else f"Updated preference `{field}` to `{after_val}` (receipt `{confirmed['receiptId']}`)."
        )
        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, receipts=receipts, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}


    return None

def handle_knowledge_turn(_rt, ctx: TurnContext) -> dict | None:
    (prompt, folded_prompt, lang, intent, kind, options, session_ctx, companion_root, host_root, now_ms, persist_history, allow_screenshot, sudo_password_opt, reconciled, attached_info, run_id, receipts, observations) = _unpack_ctx(ctx)
    if kind == "rag_query":
        folded = _rt._fold_ascii(prompt)
        raw_clean = re.sub(r"^(?:/rag|rag)\s*", "", prompt.strip(), flags=re.IGNORECASE).strip()
        if intent.get("subkind") == "check_config" or domain_rag.is_config_check_query(prompt):
            msg = domain_rag.inspect_user_configuration(prompt, lang=lang, companion_root=companion_root)
            rag_synthesized = True
        elif intent.get("subkind") == "domain_concepts" or domain_rag.is_domain_concept_or_command_query(prompt):
            msg = domain_rag.format_domain_concepts_reply(prompt, lang=lang, companion_root=companion_root)
            rag_synthesized = True
        elif intent.get("subkind") == "domain_capability" or domain_rag.is_domain_capability_query(prompt):
            msg = domain_rag.format_domain_rag_capability_reply(prompt, lang=lang, companion_root=companion_root)
            rag_synthesized = True
        elif (
            not raw_clean
            or re.match(r"^(?:list|sources|status|danh sach|nguon)\b", _rt._fold_ascii(raw_clean))
            or any(k in folded for k in ("xem nguon rag", "danh sach nguon rag", "list rag sources", "rag sources"))
        ) and not any(k in folded for k in ("them", "add", "xoa", "remove", "save", "luu")):
            sources = rag_store.list_sources()
            active_paths = rag_store.active_source_paths(include_pocket=True)
            sinfo = rag_store.storage_info()
            nx_ov = nexus_rag.get_nexus_overview(vault_path=_rt._tctx().current_turn_nexus_vault) if sinfo.get("storageMode") == "nexus" else {}
            nx_note_cnt = int((nx_ov.get("stats") or {}).get("noteCount") or nx_ov.get("indexedNotes") or 0)
            rows = [f"- `{s['label']}` (`{s['path']}`)" for s in sources] or (["- (chưa có nguồn tuỳ chỉnh; đang dùng tài liệu tích hợp & AquaPocket)"] if lang == "vi" else ["- (no custom sources; using built-in docs & AquaPocket)"])
            storage_note = (
                (
                    f"\n- Lưu trữ Nexus: `{sinfo['ragVaultDir']}` ({nx_note_cnt} ghi chú Vault)\n- Chỉ mục FTS5 ngoài Vault: `{sinfo['ragDbPath']}`"
                    if lang == "vi"
                    else f"\n- Nexus Storage: `{sinfo['ragVaultDir']}` ({nx_note_cnt} Vault notes)\n- External FTS5 Index: `{sinfo['ragDbPath']}`"
                )
                if sinfo.get("storageMode") == "nexus"
                else ""
            )
            msg = (
                f"Nguồn tri thức RAG đang hoạt động ({len(active_paths)} đường dẫn + tài liệu tích hợp):\n" + "\n".join(rows) + storage_note
                if lang == "vi"
                else f"Active RAG knowledge sources ({len(active_paths)} path(s) + built-in docs):\n" + "\n".join(rows) + storage_note
            )
        elif re.match(r"^(?:save|luu)\s+", _rt._fold_ascii(raw_clean)):
            body_raw = re.sub(r"^(?:save|luu|lưu)\s+", "", raw_clean, flags=re.IGNORECASE).strip()
            if ":" in body_raw:
                t_part, b_part = body_raw.split(":", 1)
            else:
                t_part, b_part = (body_raw[:48] or "Companion Note"), body_raw
            rag_cid = _rt._issue_confirm_id("conf")
            session_ctx["pendingClientAction"] = {
                "confirmId": rag_cid,
                "action": "rag_note_save",
                "target": t_part.strip() or "Companion Note",
                "value": b_part.strip() or t_part.strip(),
                "folder": "Knowledge",
                "vaultPath": _rt._tctx().current_turn_nexus_vault,
            }
            session_ctx["pendingConfirmId"] = rag_cid
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            _rt.finish_run(run_id, status="awaiting_confirmation", now_ms=now_ms)
            confirm_msg = (
                f"Xác nhận lưu ghi chú RAG **`{t_part.strip()}`** vào thư mục Nexus (`90_System/99_RAG/Knowledge/`)? Trả lời **đồng ý** hoặc **huỷ**."
                if lang == "vi"
                else f"Confirm saving RAG note **`{t_part.strip()}`** to Nexus (`90_System/99_RAG/Knowledge/`)? Reply **confirm** or **cancel**."
            )
            res = _rt._format_reply(
                confirm_msg,
                expression="thinking",
                status="awaiting_confirmation",
                run_id=run_id,
                language=lang,
                requires_confirmation=True,
                confirm_id=rag_cid,
                session_ctx=session_ctx,
            )
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}
        elif re.match(r"^(?:sync|update|refresh|dong bo|cap nhat)\b", _rt._fold_ascii(raw_clean)) or any(k in folded for k in ("dong bo rag", "cap nhat rag", "sync rag", "update rag")):
            canon = domain_rag.sync_canonical_docs(allow_network=True)
            pers = domain_rag.sync_personal_context(force=True)
            msg = (
                f"Đã đồng bộ hệ thống RAG 3 tầng: Canonical ({canon['totalDocuments']} tài liệu, cập nhật {canon['updatedCount']}, không đổi {canon['notModifiedCount']}), Personal ({pers['watchedFileCount']} tệp đã lập chỉ mục)."
                if lang == "vi"
                else f"Synchronized 3-stage Domain RAG: Canonical ({canon['totalDocuments']} docs, {canon['updatedCount']} updated, {canon['notModifiedCount']} unchanged), Personal ({pers['watchedFileCount']} files indexed)."
            )
        elif re.match(r"^(?:add|them)\b", _rt._fold_ascii(raw_clean)) or any(k in folded for k in ("them vao rag", "them nguon rag", "add to rag")):
            target_p = _rt._extract_path_from_text(prompt, session_ctx) or re.sub(r"^(?:add|them|thêm)(?:\s+nguon|\s+nguồn|\s+source)?\s+", "", raw_clean, flags=re.IGNORECASE).strip()
            added = rag_store.add_source(target_p, now_ms=now_ms)
            msg = (
                f"Đã thêm nguồn tri thức RAG `{added['label']}` (`{added['path']}`)."
                if lang == "vi"
                else f"Added RAG knowledge source `{added['label']}` (`{added['path']}`)."
            )
        elif re.match(r"^(?:remove|delete|rm|xoa)\b", _rt._fold_ascii(raw_clean)) or any(k in folded for k in ("xoa khoi rag", "xoa nguon rag", "remove from rag")):
            target_p = _rt._extract_path_from_text(prompt, session_ctx) or re.sub(r"^(?:remove|delete|rm|xoa|xoá)(?:\s+nguon|\s+nguồn|\s+source)?\s+", "", raw_clean, flags=re.IGNORECASE).strip()
            removed = rag_store.remove_source(target_p)
            msg = (
                (f"Đã gỡ nguồn RAG `{target_p}`." if removed else f"Không tìm thấy nguồn RAG `{target_p}`.")
                if lang == "vi"
                else (f"Removed RAG source `{target_p}`." if removed else f"RAG source `{target_p}` was not found.")
            )
        else:
            query_text = re.sub(r"^(?:search|query|tim|tìm|tra cuu|tra cứu)\s+", "", raw_clean, flags=re.IGNORECASE).strip() or prompt
            home_resolved = Path.home().resolve(strict=False)
            extra = [
                d["path"]
                for d in inspect_permissions({"nowMs": now_ms})["directories"]
                if Path(str(d.get("path") or "")).expanduser().resolve(strict=False) != home_resolved
            ]
            rag = retrieve_rag(query_text, companion_root=companion_root, extra_dirs=extra, token_budget=480, page=1, page_size=3)
            rag_synthesized = False
            if rag["snippets"]:
                cites = "\n".join(f"- {s}" for s in rag["snippets"])
                msg = (
                    f"Thông tin trích xuất từ RAG có dẫn nguồn ({rag['estimatedTokens']} tokens):\n{cites}"
                    if lang == "vi"
                    else f"Grounded RAG results with citations ({rag['estimatedTokens']} tokens):\n{cites}"
                )
                if options.get("synthesizeWithLlm") is True:
                    synth = _rt._synthesize_observations_with_llm(prompt, cites, options, lang, "")
                    if synth:
                        msg += f"\n\n### {'Tổng hợp' if lang == 'vi' else 'Synthesis'}\n{synth}"
                        rag_synthesized = True
            else:
                msg = "Không tìm thấy đoạn tài liệu khớp với truy vấn trong phạm vi được cấp." if lang == "vi" else "No matching documentation snippets found within permitted scope."
        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {
            "handled": True,
            "intent": kind,
            "synthesized": locals().get("rag_synthesized", False),
            "attachedContextMarkdown": attached_info["contextMarkdown"],
            **res,
            "userMessageId": u_id,
            "assistantMessageId": a_id,
            "historySaved": saved,
        }

    if kind == "alis_local_info":
        topic = str(intent.get("topic") or "all")
        step_id = _rt.record_step_start(run_id, 1, f"alis_{topic}", side_effect=False, now_ms=now_ms)
        live_res = alis_local_bridge.format_live_state(_rt._tctx().current_turn_live_snapshot, topic=topic, query=prompt, lang=lang)
        msg = str(live_res.get("markdown") or "")
        if topic == "system":
            try:
                tel_res = desktop_control.get_system_telemetry()
                tel_lines = "\n".join(tel_res.get("lines", [])[:6])
                if tel_lines and tel_lines not in msg:
                    msg = f"{msg}\n\n{tel_lines}"
            except Exception:
                pass
        _rt.record_step_finish(step_id, status="completed", detail=live_res.get("data"))
        _rt.advance_turn(run_id, now_ms=now_ms)
        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(
            msg,
            spoken_text=str(live_res.get("spoken") or ""),
            expression="happy",
            status="completed",
            run_id=run_id,
            language=lang,
            session_ctx=session_ctx,
        )
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {
            "handled": True,
            "intent": kind,
            "topic": topic,
            **res,
            "userMessageId": u_id,
            "assistantMessageId": a_id,
            "historySaved": saved,
        }

    if kind == "alis_service_control":
        act = str(intent.get("action") or "")
        tgt = str(intent.get("target") or "")
        val = str(intent.get("value") or "")
        req_conf = bool(intent.get("requiresConfirmation", False))
        if req_conf or act in alis_local_bridge.WRITE_CONFIRM_CLIENT_ACTIONS:
            ctrl_cid = _rt._issue_confirm_id("conf")
            session_ctx["pendingClientAction"] = {
                "confirmId": ctrl_cid,
                "action": act,
                "target": tgt,
                "value": val,
                "vaultPath": _rt._tctx().current_turn_nexus_vault,
            }
            session_ctx["pendingConfirmId"] = ctrl_cid
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            _rt.finish_run(run_id, status="awaiting_confirmation", now_ms=now_ms)
            desc_tgt = tgt or val
            if act == "todo_add":
                msg = (
                    f"Xác nhận thêm việc cần làm **`{desc_tgt}`** vào Todo? Trả lời **đồng ý** hoặc **huỷ**."
                    if lang == "vi"
                    else f"Confirm adding Todo task **`{desc_tgt}`**? Reply **confirm** or **cancel**."
                )
            elif act == "quicknote_add":
                msg = (
                    f"Xác nhận lưu ghi chú **`{tgt or 'Companion Note'}`** vào QuickNotes? Trả lời **đồng ý** hoặc **huỷ**."
                    if lang == "vi"
                    else f"Confirm saving QuickNote **`{tgt or 'Companion Note'}`**? Reply **confirm** or **cancel**."
                )
            else:
                msg = (
                    f"Xác nhận thực thi thao tác `{act}` (`{desc_tgt}`)? Trả lời **đồng ý** hoặc **huỷ**."
                    if lang == "vi"
                    else f"Confirm executing `{act}` (`{desc_tgt}`)? Reply **confirm** or **cancel**."
                )
            res = _rt._format_reply(
                msg,
                expression="thinking",
                status="awaiting_confirmation",
                run_id=run_id,
                language=lang,
                requires_confirmation=True,
                confirm_id=ctrl_cid,
                session_ctx=session_ctx,
            )
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {
                "handled": True,
                "intent": kind,
                "clientActions": [],
                **res,
                "userMessageId": u_id,
                "assistantMessageId": a_id,
                "historySaved": saved,
            }

        step_id = _rt.record_step_start(run_id, 1, f"alis_ctrl_{act}", side_effect=True, now_ms=now_ms)
        client_act = {"action": act, "target": tgt, "value": val}
        action_labels_vi = {
            "weather_refresh": "Đã kích hoạt làm mới dữ liệu Thời tiết & AQI.",
            "music_toggle": "Đã chuyển trạng thái phát/tạm dừng Local Music.",
            "music_next": "Đã chuyển sang bài tiếp theo.",
            "music_prev": "Đã quay lại bài trước đó.",
            "music_shuffle": "Đã bật/tắt chế độ trộn bài (Shuffle).",
            "music_stop": "Đã dừng phát nhạc.",
            "music_play_query": f"Đang tìm và phát bài `{tgt}` trong thư viện Local Music.",
            "pomodoro_toggle": "Đã bật/tạm dừng bộ đếm Pomodoro.",
            "pomodoro_start": "Đã bắt đầu phiên tập trung Pomodoro.",
            "pomodoro_pause": "Đã tạm dừng Pomodoro.",
            "pomodoro_reset": "Đã đặt lại Pomodoro.",
            "night_light_set": f"Đã {'bật' if val == 'on' else 'tắt'} Night Light.",
            "night_light_toggle": "Đã bật/tắt Night Light.",
            "gamemode_set": f"Đã {'bật' if val == 'on' else 'tắt'} Game Mode.",
            "gamemode_toggle": "Đã bật/tắt Game Mode.",
            "dnd_set": f"Đã {'bật' if val == 'on' else 'tắt'} chế độ Không làm phiền (DND).",
            "dnd_toggle": "Đã bật/tắt chế độ Không làm phiền (DND).",
            "nexus_open": "Đang mở không gian làm việc Nexus.",
            "nexus_open_daily": "Đang mở Daily Note hôm nay trong Nexus.",
        }
        action_labels_en = {
            "weather_refresh": "Triggered Alis Weather & AQI refresh.",
            "music_toggle": "Toggled Local Music playback.",
            "music_next": "Skipped to the next track.",
            "music_prev": "Returned to the previous track.",
            "music_shuffle": "Toggled Local Music shuffle mode.",
            "music_stop": "Stopped Local Music playback.",
            "music_play_query": f"Searching Local Music library to play `{tgt}`.",
            "pomodoro_toggle": "Toggled Pomodoro focus timer.",
            "pomodoro_start": "Started Pomodoro focus timer.",
            "pomodoro_pause": "Paused Pomodoro focus timer.",
            "pomodoro_reset": "Reset Pomodoro focus timer.",
            "night_light_set": f"Turned Night Light {val}.",
            "night_light_toggle": "Toggled Night Light.",
            "gamemode_set": f"Turned Game Mode {val}.",
            "gamemode_toggle": "Toggled Game Mode.",
            "dnd_set": f"Turned Do Not Disturb {val}.",
            "dnd_toggle": "Toggled Do Not Disturb.",
            "nexus_open": "Opening Nexus workspace.",
            "nexus_open_daily": "Opening today's Daily Note in Nexus.",
        }
        msg = (action_labels_vi if lang == "vi" else action_labels_en).get(act, f"Executed `{act}`.")
        _rt.record_step_finish(step_id, status="completed", detail=client_act)
        _rt.advance_turn(run_id, now_ms=now_ms)
        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {
            "handled": True,
            "intent": kind,
            "clientActions": [client_act],
            **res,
            "userMessageId": u_id,
            "assistantMessageId": a_id,
            "historySaved": saved,
        }

    if kind == "nexus_knowledge":
        sub_k = str(intent.get("subkind") or "search").strip().lower()
        q_nx = str(intent.get("query") or prompt).strip()
        v_override = _rt._tctx().current_turn_nexus_vault
        if sub_k == "save_rag_note":
            if ":" in q_nx:
                t_part, b_part = q_nx.split(":", 1)
            else:
                t_part, b_part = (q_nx[:48] or "Companion Note"), q_nx
            nx_cid = _rt._issue_confirm_id("conf")
            session_ctx["pendingClientAction"] = {
                "confirmId": nx_cid,
                "action": "rag_note_save",
                "target": t_part.strip() or "Companion Note",
                "value": b_part.strip() or t_part.strip(),
                "folder": "Knowledge",
                "vaultPath": v_override,
            }
            session_ctx["pendingConfirmId"] = nx_cid
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            _rt.finish_run(run_id, status="awaiting_confirmation", now_ms=now_ms)
            msg = (
                f"Xác nhận lưu ghi chú **`{t_part.strip()}`** vào thư mục RAG trong Nexus (`90_System/99_RAG/Knowledge/`)? Trả lời **đồng ý** hoặc **huỷ**."
                if lang == "vi"
                else f"Confirm saving note **`{t_part.strip()}`** into Nexus RAG (`90_System/99_RAG/Knowledge/`)? Reply **confirm** or **cancel**."
            )
            res = _rt._format_reply(
                msg,
                expression="thinking",
                status="awaiting_confirmation",
                run_id=run_id,
                language=lang,
                requires_confirmation=True,
                confirm_id=nx_cid,
                session_ctx=session_ctx,
            )
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

        step_id = _rt.record_step_start(run_id, 1, f"nexus_{sub_k}", side_effect=False, now_ms=now_ms)
        nx_synth = False
        if sub_k == "read":
            try:
                note_d = nexus_rag.read_nexus_note(q_nx, vault_path=v_override)
                msg = alis_local_bridge.format_nexus_reply("read", note_d, query=q_nx, lang=lang)
            except NexusRagError as exc:
                msg = str(exc.message)
            nx_detail = {"subkind": sub_k}
        elif sub_k in ("overview", "journal", "finance", "collections"):
            ov = nexus_rag.get_nexus_overview(vault_path=v_override, topic=sub_k)
            msg = alis_local_bridge.format_nexus_reply(sub_k, ov, query=q_nx, lang=lang)
            nx_detail = ov.get("stats")
        else:
            nx_res = nexus_rag.search_nexus_knowledge(q_nx, vault_path=v_override, top_k=5, token_budget=900)
            raw_md = alis_local_bridge.format_nexus_reply("search", nx_res, query=q_nx, lang=lang)
            msg = raw_md
            if options.get("synthesizeWithLlm") is True and (nx_res.get("snippets") or nx_res.get("matchedCollections")):
                obs_txt = "\n".join(nx_res.get("snippets") or [])
                synth = _rt._synthesize_observations_with_llm(prompt, obs_txt, lang, options)
                if synth:
                    msg = f"{synth}\n\n{raw_md}"
                    nx_synth = True
            nx_detail = {"matches": len(nx_res.get("citations") or []), "indexedNotes": nx_res.get("indexedNotes", 0)}
        _rt.record_step_finish(step_id, status="completed", detail=nx_detail)
        _rt.advance_turn(run_id, now_ms=now_ms)
        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {
            "handled": True,
            "intent": kind,
            "synthesized": nx_synth,
            **res,
            "userMessageId": u_id,
            "assistantMessageId": a_id,
            "historySaved": saved,
        }

    if kind == "mcp_manage":
        folded = _rt._fold_ascii(prompt)
        raw_clean = re.sub(r"^(?:/mcp|mcp)\s*", "", prompt.strip(), flags=re.IGNORECASE).strip()
        clean_folded = _rt._fold_ascii(raw_clean)

        if re.match(r"^(?:add|them)\s+", clean_folded) or any(k in folded for k in ("them mcp server", "add mcp server")):
            m_add = re.search(r"(?:add|them|thêm)(?:\s+mcp)?(?:\s+server)?\s+([A-Za-z0-9_.\-]+)\s+(.+)$", raw_clean, re.IGNORECASE)
            if not m_add:
                raise McpError("invalid_server_config", "Usage: /mcp add <name> <command or http://url>")
            sname = m_add.group(1).strip()
            rest = m_add.group(2).strip()
            if rest.startswith(("http://", "https://")):
                srv = mcp_client.add_server(name=sname, url=rest)
            else:
                parts = rest.split()
                srv = mcp_client.add_server(name=sname, command=parts[0], args=parts[1:])
            msg = (
                f"Đã đăng ký MCP server `{srv['name']}` (transport `{srv['transport']}`)."
                if lang == "vi"
                else f"Registered MCP server `{srv['name']}` (transport `{srv['transport']}`)."
            )
        elif re.match(r"^(?:remove|delete|rm|xoa)\s+", clean_folded) or any(k in folded for k in ("xoa mcp server", "remove mcp server")):
            m_rm = re.search(r"(?:remove|delete|rm|xoa|xoá)(?:\s+mcp)?(?:\s+server)?\s+([A-Za-z0-9_.\-]+)", raw_clean, re.IGNORECASE)
            sname = m_rm.group(1) if m_rm else raw_clean.split()[-1]
            removed = mcp_client.remove_server(sname)
            msg = (
                (f"Đã xoá MCP server `{sname}`." if removed else f"Không tìm thấy MCP server `{sname}`.")
                if lang == "vi"
                else (f"Removed MCP server `{sname}`." if removed else f"MCP server `{sname}` not found.")
            )
        elif re.match(r"^(?:check[-_\s]?updates?|kiem tra cap nhat)\b", clean_folded):
            servers = mcp_client.check_updates()
            upd_rows = [
                f"- `{s['name']}`: v{s.get('version', '1.0.0')} -> v{s.get('latestVersion', '1.0.0')}"
                for s in servers
                if s.get("hasUpdate")
            ]
            if upd_rows:
                msg = (
                    f"Có {len(upd_rows)} MCP server có bản cập nhật mới:\n" + "\n".join(upd_rows)
                    if lang == "vi"
                    else f"{len(upd_rows)} MCP server update(s) available:\n" + "\n".join(upd_rows)
                )
            else:
                msg = "Tất cả MCP server đều đã ở phiên bản mới nhất." if lang == "vi" else "All MCP servers are up to date."
        elif re.match(r"^(?:update|upgrade|cap nhat)\s+", clean_folded) or any(k in folded for k in ("cap nhat mcp", "update mcp")):
            m_up = re.search(r"(?:update|upgrade|cap nhat|cập nhật)(?:\s+mcp)?(?:\s+server)?\s+([A-Za-z0-9_.\-]+)", raw_clean, re.IGNORECASE)
            sname = m_up.group(1).strip() if m_up else raw_clean.split()[-1]
            srv = mcp_client.update_server(sname)
            msg = (
                f"Đã cập nhật MCP server `{srv['name']}` lên phiên bản `v{srv['version']}`."
                if lang == "vi"
                else f"Updated MCP server `{srv['name']}` to `v{srv['version']}`."
            )
        elif re.match(r"^(?:enable|bat|disable|tat)\s+", clean_folded):
            parts = raw_clean.split()
            en = _rt._fold_ascii(parts[0]) in ("enable", "bat")
            sname = parts[-1]
            srv = mcp_client.set_server_enabled(sname, enabled=en)
            msg = (
                f"Đã {'bật' if srv['enabled'] else 'tắt'} MCP server `{srv['name']}`."
                if lang == "vi"
                else f"{'Enabled' if srv['enabled'] else 'Disabled'} MCP server `{srv['name']}`."
            )
        elif re.match(r"^(?:resources|tai nguyen)\b", clean_folded) or "mcp resource" in folded or "tai nguyen mcp" in folded:
            resources = mcp_client.list_resources()
            rows = [f"- `{r['uri']}` ({r['server']}): {r['description']}" for r in resources[:16]]
            msg = (
                f"Tài nguyên MCP hiện có ({len(resources)}):\n" + "\n".join(rows)
                if lang == "vi"
                else f"Available MCP resources ({len(resources)}):\n" + "\n".join(rows)
            )
        elif re.match(r"^(?:read|doc)\s+", clean_folded) or "companion://" in raw_clean:
            m_uri = re.search(r"([a-zA-Z0-9_.\-]+://[^\s]+)", raw_clean)
            uri = m_uri.group(1) if m_uri else raw_clean.split()[-1]
            r_data = mcp_client.read_resource("companion-system", uri)
            msg = (
                f"Nội dung tài nguyên MCP `{r_data['uri']}`:\n{r_data['text']}"
                if lang == "vi"
                else f"MCP Resource `{r_data['uri']}`:\n{r_data['text']}"
            )
        elif re.match(r"^(?:call|run|goi)\s+", clean_folded) or any(k in folded for k in ("goi mcp", "call mcp")):
            m_call = re.search(r"(?:call|run|goi|gọi)(?:\s+mcp)?(?:\s+tool)?\s+([A-Za-z0-9_.\-]+)(?:\s+([\s\S]+))?$", raw_clean, re.IGNORECASE)
            if not m_call:
                raise McpError("invalid_tool", "Usage: /mcp call [server.]<tool> [json_args]")
            target_spec = m_call.group(1).strip()
            raw_args = (m_call.group(2) or "").strip()
            if "." in target_spec:
                srv_name, t_name = target_spec.split(".", 1)
            else:
                srv_name, t_name = "", target_spec
            args_dict = {}
            if raw_args:
                if raw_args.startswith("{"):
                    try:
                        args_dict = json.loads(raw_args)
                    except ValueError:
                        args_dict = {"query": raw_args}
                else:
                    args_dict = {"query": raw_args}
            called = mcp_client.call_tool(srv_name, t_name, args_dict, companion_root=companion_root)
            out_text = "\n".join(c.get("text", "") for c in called.get("content", []) if c.get("text"))
            msg = (
                f"Kết quả MCP `{called['server']}.{called['tool']}`:\n{out_text}"
                if lang == "vi"
                else f"MCP `{called['server']}.{called['tool']}` output:\n{out_text}"
            )
        elif re.match(r"^(?:tools|cong cu)\b", clean_folded) or "mcp tool" in folded or "cong cu mcp" in folded:
            tools = mcp_client.list_tools()
            rows = [f"- `{t['server']}.{t['name']}`: {t['description']}" for t in tools[:20]]
            msg = (
                f"Các công cụ MCP đang hoạt động ({len(tools)}):\n" + "\n".join(rows)
                if lang == "vi"
                else f"Active MCP tools ({len(tools)}):\n" + "\n".join(rows)
            )
        else:
            servers = mcp_client.list_servers()
            tools = mcp_client.list_tools()
            s_rows = [
                f"- `{s['name']}` (v{s.get('version', '1.0.0')}"
                + (f" -> v{s.get('latestVersion')}" if s.get("hasUpdate") else "")
                + f", {s['transport']}, {'bật' if s['enabled'] else 'tắt'}): {s['description']}"
                for s in servers
            ]
            t_names = ", ".join(f"`{t['name']}`" for t in tools[:10])
            msg = (
                f"Hệ thống MCP (Model Context Protocol) — {len(servers)} server, {len(tools)} công cụ ({t_names}):\n" + "\n".join(s_rows)
                if lang == "vi"
                else f"MCP (Model Context Protocol) — {len(servers)} server(s), {len(tools)} tool(s) ({t_names}):\n" + "\n".join(s_rows)
            )
        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

    if kind == "web_task":
        sub = intent.get("subkind") or "search"
        folded = _rt._fold_ascii(prompt)
        raw_clean = re.sub(r"^/(?:web|search|browser|fetch)\s*", "", prompt.strip(), flags=re.IGNORECASE).strip()
        dom_elements = []
        dom_action_res = {}

        m_url = re.search(r"(https?://[^\s'\"`<>]+)", raw_clean)
        if sub == "dom_snapshot":
            target_url = m_url.group(1) if m_url else (raw_clean.split()[-1] if raw_clean else "")
            step_id = _rt.record_step_start(run_id, 1, "browser_snapshot", side_effect=False, target_path=target_url, now_ms=now_ms)
            called = mcp_client.call_tool(
                "playwright-mcp",
                "browser_snapshot",
                {"url": target_url, "maxElements": 40},
                companion_root=companion_root,
                enabled_overrides={"playwright-mcp": True},
            )
            snap_struct = called.get("structured") or {}
            dom_elements = snap_struct.get("elements") or []
            _rt.record_step_finish(step_id, status="completed", detail={"url": target_url, "elementCount": len(dom_elements)})
            _rt.advance_turn(run_id, now_ms=now_ms)
            out_text = "\n".join(c.get("text", "") for c in called.get("content", []) if c.get("text"))
            msg = (
                f"Cây DOM tương tác qua `playwright-mcp` ({len(dom_elements)} phần tử):\n{out_text}"
                if lang == "vi"
                else f"Interactive DOM snapshot via `playwright-mcp` ({len(dom_elements)} element(s)):\n{out_text}"
            )
        elif sub == "dom_action":
            m_ref = re.search(r"\[?(e\d+)\]?", prompt, re.IGNORECASE)
            ref_id = m_ref.group(1).lower() if m_ref else "e1"
            if any(k in folded for k in ("fill", "dien")):
                dom_act = "fill"
            elif any(k in folded for k in ("type", "go ")):
                dom_act = "type"
            elif any(k in folded for k in ("select", "chon")):
                dom_act = "select"
            else:
                dom_act = "click"
            m_val = re.search(r"""['"`]([^'"`]+)['"`]""", prompt)
            val_str = m_val.group(1) if m_val else ""
            target_url = m_url.group(1) if m_url else ""
            step_id = _rt.record_step_start(run_id, 1, f"browser_{dom_act}", side_effect=True, target_path=ref_id, now_ms=now_ms)
            called = mcp_client.call_tool(
                "playwright-mcp",
                f"browser_{dom_act}",
                {"url": target_url, "ref": ref_id, "value": val_str},
                companion_root=companion_root,
                enabled_overrides={"playwright-mcp": True},
            )
            dom_action_res = called.get("structured") or {}
            _rt.record_step_finish(step_id, status="completed", detail=dom_action_res)
            _rt.advance_turn(run_id, now_ms=now_ms)
            out_text = "\n".join(c.get("text", "") for c in called.get("content", []) if c.get("text"))
            msg = (
                f"Đã thực hiện thao tác DOM qua `playwright-mcp`: {out_text}"
                if lang == "vi"
                else f"Executed DOM action via `playwright-mcp`: {out_text}"
            )
        elif sub == "fetch_url" or (m_url and sub != "open_browser"):
            target_url = m_url.group(1) if m_url else raw_clean.split()[-1]
            step_id = _rt.record_step_start(run_id, 1, "fetch_url", side_effect=False, target_path=target_url, now_ms=now_ms)
            called = mcp_client.call_tool(
                "fetch-mcp",
                "fetch_url",
                {"url": target_url, "maxChars": 3200},
                companion_root=companion_root,
                enabled_overrides={"fetch-mcp": True},
            )
            _rt.record_step_finish(step_id, status="completed", detail={"url": target_url})
            _rt.advance_turn(run_id, now_ms=now_ms)
            fetch_structured = called.get("structured") or {}
            out_text = "\n".join(c.get("text", "") for c in called.get("content", []) if c.get("text"))
            fetch_has_content = bool(
                not called.get("isError")
                and fetch_structured.get("ok") is not False
                and (
                    bool(fetch_structured.get("lines"))
                    or bool(fetch_structured.get("headings"))
                    or (not fetch_structured and out_text.strip() and "(No readable text" not in out_text and "Error:" not in out_text)
                )
            )
            msg = (
                f"Nội dung trích xuất từ trang web qua `fetch-mcp` (Eyes):\n{out_text}"
                if lang == "vi"
                else f"Webpage content extracted via `fetch-mcp` (Eyes):\n{out_text}"
            )
        elif sub == "open_browser":
            from web_tools import extract_clean_browser_query, short_source_domain
            engine = "google"
            if "youtube" in folded or re.search(r"\b(?:yt|mo bai|phat bai|bat bai|nghe bai|mo ca khuc|phat ca khuc|mo video|phat video|xem video|play song|play a song|play the song|play music|play video|play a video|play the video|play track|listen to)\b", folded):
                engine = "youtube"
            elif "github" in folded:
                engine = "github"
            elif "wikipedia" in folded or re.search(r"\bwiki\b", folded):
                engine = "wikipedia"
            elif "duckduckgo" in folded or re.search(r"\bddg\b", folded):
                engine = "duckduckgo"

            cleaned_q = extract_clean_browser_query(raw_clean, engine=engine)
            has_multi_query = bool(
                m_url
                and not cleaned_q.get("isDirectUrl")
                and cleaned_q.get("query")
                and str(cleaned_q.get("query")).strip() != m_url.group(1)
            )
            use_direct_url = bool(m_url and not has_multi_query)
            if use_direct_url:
                target_str = m_url.group(1)
                clean_query = target_str
                wants_play = False
            else:
                clean_query = str(cleaned_q.get("query") or "").strip()
                engine = str(cleaned_q.get("engine") or engine)
                wants_play = bool(cleaned_q.get("wantsPlay"))
                target_str = clean_query or raw_clean

            step_id = _rt.record_step_start(run_id, 1, "browser_open", side_effect=True, target_path=target_str, now_ms=now_ms)
            opened_call = mcp_client.call_tool(
                "playwright-mcp",
                "browser_open",
                {"target": raw_clean if not use_direct_url else target_str, "engine": engine, "playMedia": wants_play},
                companion_root=companion_root,
                enabled_overrides={"playwright-mcp": True},
            )
            opened_info = opened_call.get("structured") or {}
            _rt.record_step_finish(step_id, status="completed", detail=opened_info)
            _rt.advance_turn(run_id, now_ms=now_ms)

            opened_url = str(opened_info.get("url") or target_str)
            short_dom = short_source_domain(opened_url) if opened_url.startswith(("http://", "https://")) else opened_url
            md_link = f"[{short_dom}]({opened_url})" if opened_url.startswith(("http://", "https://")) else f"`{opened_url}`"
            clean_q_disp = str(opened_info.get("cleanQuery") or clean_query or "").strip()
            if opened_info.get("playedVideo"):
                vid_title = str(opened_info.get("videoTitle") or clean_q_disp or target_str)
                msg = (
                    f"Đã mở trình duyệt và phát **{vid_title}** trên YouTube ({md_link})."
                    if lang == "vi"
                    else f"Opened YouTube and started playing **{vid_title}** ({md_link})."
                )
            elif engine == "youtube" and clean_q_disp and not use_direct_url:
                msg = (
                    f"Đã mở YouTube và tìm kiếm **{clean_q_disp}** ({md_link})."
                    if lang == "vi"
                    else f"Opened YouTube and searched for **{clean_q_disp}** ({md_link})."
                )
            elif clean_q_disp and not use_direct_url:
                msg = (
                    f"Đã mở trình duyệt và tìm kiếm **{clean_q_disp}** ({md_link})."
                    if lang == "vi"
                    else f"Opened default browser and searched for **{clean_q_disp}** ({md_link})."
                )
            else:
                msg = (
                    f"Đã mở trình duyệt mặc định ({md_link})."
                    if lang == "vi"
                    else f"Opened default browser ({md_link})."
                )
        else:
            tool_to_use = "web_search"
            if re.search(
                r"\b(?:tim tren github|tim kiem tren github|tra cuu github|search github|on github|github repo|github repositories)\b",
                folded,
            ):
                tool_to_use = "github_search"
            elif re.search(
                r"\b(?:tim tren wikipedia|tim kiem tren wikipedia|tra cuu wikipedia|search wikipedia|on wikipedia)\b",
                folded,
            ):
                tool_to_use = "wikipedia_search"

            query_str = re.sub(
                r"^(?:/(?:web|search)\s+)?(?:hay\s+|hãy\s+|vui long\s+|vui lòng\s+|please\s+)?(?:tim kiem tren web|tìm kiếm trên web|tim tren web|tìm trên web|tim kiem tren mang|tìm kiếm trên mạng|tim tren mang|tìm trên mạng|tra cuu tren web|tra cứu trên web|tra cuu tren mang|tra cứu trên mạng|tra cuu tren internet|tra cứu trên internet|tra cuu thong tin tren internet|tra cứu thông tin trên internet|su dung internet|sử dụng internet|dung internet|dùng internet|tim tren github|tìm trên github|search github|tim tren wikipedia|tìm trên wikipedia|search wikipedia|tra cuu wikipedia|tra cứu wikipedia|tim google|tìm google|search google|search web|web search)(?:\s+(?:de\s+tong\s+hop\s+thong\s+tin|để\s+tổng\s+hợp\s+thông\s+tin))?(?:\s+(?:ve|về|cho toi|cho tôi|cho mình|for|about))?\s*:?\s*",
                "",
                raw_clean,
                flags=re.IGNORECASE,
            ).strip() or raw_clean
            query_str = _rt.web_tools.clean_search_query(query_str, for_plan=False) or query_str

            step_id = _rt.record_step_start(run_id, 1, tool_to_use, side_effect=False, target_path=query_str, now_ms=now_ms)
            called = mcp_client.call_tool(
                "web-search-mcp",
                tool_to_use,
                {"query": query_str, "maxResults": 5},
                companion_root=companion_root,
                enabled_overrides={"web-search-mcp": True},
            )
            structured = called.get("structured") or {}
            w_results = structured.get("results") or []
            _rt.record_step_finish(step_id, status="completed", detail={"query": query_str, "count": len(w_results)})
            web_steps: list[dict] = [{"stepId": step_id, "tool": tool_to_use, "status": "completed", "targetPath": query_str}]
            _rt.advance_turn(run_id, now_ms=now_ms)
            lines = structured.get("lines") or []
            body = "\n".join(lines) if lines else ("(Không tìm thấy kết quả phù hợp)" if lang == "vi" else "(No matching results found)")
            sources_md = str(structured.get("sources_markdown") or _rt.web_tools.format_markdown_sources(w_results, max_sources=5))
            sources_footer = (
                f"\n\n📚 **Nguồn tra cứu:** {sources_md}"
                if (sources_md and lang == "vi")
                else (f"\n\n📚 **Sources:** {sources_md}" if sources_md else "")
            )
            msg = (
                f"Kết quả tìm kiếm dữ liệu qua `web-search-mcp` ({structured.get('engine', 'web')}) cho **{query_str}**:\n{body}{sources_footer}"
                if lang == "vi"
                else f"Search results via `web-search-mcp` ({structured.get('engine', 'web')}) for **{query_str}**:\n{body}{sources_footer}"
            )
            fetched_pages_text = ""
            should_deep_read = (
                (options.get("synthesizeWithLlm") is True or str(options.get("runSource") or "") == "interactive")
                and os.environ.get("AQUA_TEST_AGENT_ENABLED") != "1"
                and not os.environ.get("AQUA_TEST_ENDPOINT")
                and not (bool(os.environ.get("ALIS_TEST_ISOLATED")) and not bool(options.get("endpoint")) and not bool(os.environ.get("AQUA_TEST_WEB_FIXTURE")))
            )
            if w_results and should_deep_read and options.get("fetchTopPages") is not False:
                effort_lvl = str(options.get("thinkingEffort") or "medium").strip().lower()
                max_fetch_pages = int(options.get("maxFetchPages") or (3 if effort_lvl in ("max", "xhigh", "high") else 2))
                _, fetched_pages_text = _rt._fetch_top_search_pages(
                    run_id,
                    w_results,
                    web_steps,
                    max_pages=max_fetch_pages,
                    max_chars_per_page=1800,
                    timeout_sec=4.0,
                    now_ms=now_ms,
                )

        web_synthesized = False
        has_grounding_to_synthesize = (
            bool(locals().get("w_results"))
            or bool(locals().get("fetch_has_content"))
        )
        if has_grounding_to_synthesize and (
            options.get("synthesizeWithLlm") is True or (sub == "search" and locals().get("should_deep_read", False))
        ):
            obs_input = msg
            if locals().get("fetched_pages_text"):
                obs_input = f"{msg}\n\n## Fetched Webpage Content\n{locals()['fetched_pages_text']}"
            synth_seq = len(locals().get("web_steps") or [{"stepId": 1}]) + 1
            _, synth_mdl = _rt._resolve_live_llm(options)
            s_step = _rt.record_step_start(
                run_id,
                synth_seq,
                "llm_synthesize",
                side_effect=False,
                target_path=synth_mdl or str(options.get("model") or "local-llm"),
                now_ms=now_ms,
            )
            synth = _rt._synthesize_observations_with_llm(prompt, obs_input, options, lang, locals().get("sources_md", ""))
            _rt.record_step_finish(
                s_step,
                status="completed" if synth else "failed",
                target_path=synth_mdl or str(options.get("model") or "local-llm"),
                detail={"chars": len(synth or "")},
            )
            if synth:
                if sub == "search":
                    msg = synth
                else:
                    msg += f"\n\n### {'Tổng hợp' if lang == 'vi' else 'Synthesis'}\n{synth}"
                web_synthesized = True

        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {
            "handled": True,
            "intent": kind,
            "synthesized": web_synthesized,
            "domElements": dom_elements,
            "domAction": dom_action_res,
            **res,
            "userMessageId": u_id,
            "assistantMessageId": a_id,
            "historySaved": saved,
        }


    return None

def handle_desktop_turn(_rt, ctx: TurnContext) -> dict | None:
    (prompt, folded_prompt, lang, intent, kind, options, session_ctx, companion_root, host_root, now_ms, persist_history, allow_screenshot, sudo_password_opt, reconciled, attached_info, run_id, receipts, observations) = _unpack_ctx(ctx)
    if kind == "voice_task":
        sub = str(intent.get("subkind") or "status")
        step_id = _rt.record_step_start(run_id, 1, f"voice_{sub}", side_effect=(sub == "tts"), now_ms=now_ms)
        voice_local_ep = str(options.get("localSttEndpoint") or "").strip()
        voice_local_only = bool(options.get("voiceLocalOnly", options.get("localOnly", False)))
        if sub == "tts":
            clean_tts = re.sub(
                r"^(?:/tts\s+|/speak\s+|(?:hãy\s+|hay\s+|vui lòng\s+|vui long\s+|please\s+)?(?:đọc to|doc to|phát âm|phat am|nói to|noi to|speak aloud|read aloud|say out loud))\s*:?\s*",
                "",
                prompt.strip(),
                flags=re.IGNORECASE,
            ).strip() or prompt.strip()
            v_res = desktop_control.voice_tts(
                text=clean_tts,
                language=lang,
                context_prompt=str(prompt or ""),
                local_only=voice_local_only,
            )
            tts_backend = str(v_res.get("ttsBackend") or v_res.get("backend") or "tts")
            if v_res.get("spoken") is False:
                msg = (
                    f"🔇 Không thể đọc ngoại tuyến (`{v_res.get('error') or 'tts_unavailable'}`): {v_res.get('summary', '')}"
                    if lang == "vi"
                    else f"🔇 Could not speak aloud (`{v_res.get('error') or 'tts_unavailable'}`): {v_res.get('summary', '')}"
                )
            else:
                msg = (
                    f"🔊 Đã đọc thành tiếng qua `{tts_backend}`: \"{clean_tts}\""
                    if lang == "vi"
                    else f"🔊 Spoke aloud via `{tts_backend}`: \"{clean_tts}\""
                )
        elif sub == "stt":
            audio_p = str(options.get("audioPath") or _rt._extract_path_from_text(prompt, session_ctx) or "").strip()
            v_res = desktop_control.voice_stt(
                audio_path=audio_p,
                duration_sec=int(options.get("durationSec") or 4),
                language=str(options.get("sttLanguage") or lang),
                local_stt_endpoint=voice_local_ep,
                local_only=voice_local_only,
            )
            transcript = str(v_res.get("transcript") or "").strip()
            stt_backend = str(v_res.get("sttBackend") or v_res.get("backend") or "stt")
            msg = (
                f"🎙 Nhận diện giọng nói (`{stt_backend}`): \"{transcript}\""
                if lang == "vi"
                else f"🎙 Voice transcription (`{stt_backend}`): \"{transcript}\""
            )
        else:
            v_res = desktop_control.voice_status(local_stt_endpoint=voice_local_ep)
            msg = (
                f"🎙 Trạng thái Voice ngoại tuyến: {v_res.get('summary', '')}"
                if lang == "vi"
                else f"🎙 Offline Voice status: {v_res.get('summary', '')}"
            )
        _rt.record_step_finish(step_id, status="completed", detail=v_res)
        _rt.advance_turn(run_id, now_ms=now_ms)
        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {
            "handled": True,
            "intent": kind,
            "voiceResult": v_res,
            **({"voiceStatus": v_res} if sub == "status" else {}),
            **res,
            "userMessageId": u_id,
            "assistantMessageId": a_id,
            "historySaved": saved,
        }

    if kind == "screen_observe":
        sc = _rt._run_screen_observe_core(
            prompt=prompt,
            intent=intent,
            options=options,
            session_ctx=session_ctx,
            companion_root=companion_root,
            allow_screenshot=allow_screenshot,
            lang=lang,
            run_id=run_id,
            now_ms=now_ms,
            step_idx=1,
        )
        observations.append(sc["observation"])
        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(
            sc["display"],
            spoken_text=sc["spoken"],
            expression="working",
            status="completed",
            run_id=run_id,
            language=lang,
            observations=observations,
            session_ctx=session_ctx,
            images=sc["images"],
        )
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {
            "handled": True,
            "intent": kind,
            "elements": sc["elements"],
            "semanticSnapshot": sc["semanticSnapshot"],
            "somImagePath": sc["somImagePath"],
            **res,
            "userMessageId": u_id,
            "assistantMessageId": a_id,
            "historySaved": saved,
        }

    if kind == "compound_task":
        subtasks = [s for s in (intent.get("subtasks") or []) if isinstance(s, dict)]
        display_sections: list[str] = []
        spoken_parts: list[str] = []
        all_images: list[str] = []
        all_obs: list[dict] = []
        all_client_actions: list[dict] = []
        subtask_labels: list[str] = []
        som_meta: dict = {}

        section_titles_vi = {
            "weather": "Thời tiết",
            "music": "Nhạc cục bộ",
            "timers": "Pomodoro & Tập trung",
            "todos": "Việc cần làm",
            "schedule": "Lịch trình",
            "quicknotes": "QuickNotes",
            "notifications": "Thông báo",
            "screentime": "Thời gian dùng máy",
            "learning": "Spaced Repetition",
            "fitness": "Tập luyện",
            "system": "Hệ thống",
        }
        section_titles_en = {
            "weather": "Weather",
            "music": "Local Music",
            "timers": "Pomodoro & Focus",
            "todos": "Todos",
            "schedule": "Schedule",
            "quicknotes": "QuickNotes",
            "notifications": "Notifications",
            "screentime": "ScreenTime",
            "learning": "Spaced Repetition",
            "fitness": "Workouts",
            "system": "System",
        }
        ctrl_labels_vi = {
            "weather_refresh": "Đã kích hoạt làm mới dữ liệu Thời tiết & AQI.",
            "music_shuffle": "Đã bật/tắt chế độ trộn bài (Shuffle).",
            "pomodoro_start": "Đã bắt đầu phiên tập trung Pomodoro.",
            "pomodoro_pause": "Đã tạm dừng Pomodoro.",
            "pomodoro_reset": "Đã đặt lại Pomodoro.",
            "nexus_open": "Đang mở không gian làm việc Nexus.",
            "nexus_open_daily": "Đang mở Daily Note hôm nay trong Nexus.",
        }
        ctrl_labels_en = {
            "weather_refresh": "Triggered Alis Weather & AQI refresh.",
            "music_shuffle": "Toggled Local Music shuffle mode.",
            "pomodoro_start": "Started Pomodoro focus timer.",
            "pomodoro_pause": "Paused Pomodoro focus timer.",
            "pomodoro_reset": "Reset Pomodoro focus timer.",
            "nexus_open": "Opening Nexus workspace.",
            "nexus_open_daily": "Opening today's Daily Note in Nexus.",
        }

        for s_idx, sub in enumerate(subtasks, start=1):
            skind = str(sub.get("kind") or "")
            if skind == "screen_observe":
                subtask_labels.append("screen_observe")
                sc = _rt._run_screen_observe_core(
                    prompt=prompt,
                    intent=sub,
                    options=options,
                    session_ctx=session_ctx,
                    companion_root=companion_root,
                    allow_screenshot=allow_screenshot,
                    lang=lang,
                    run_id=run_id,
                    now_ms=now_ms,
                    step_idx=s_idx,
                    vlm_prompt_override=(
                        "Mô tả súc tích những gì đang hiển thị trên màn hình."
                        if lang == "vi"
                        else "Concisely describe what is currently visible on the screen."
                    ),
                )
                all_obs.append(sc["observation"])
                for im_p in sc["images"]:
                    if im_p and im_p not in all_images:
                        all_images.append(im_p)
                if sc.get("elements") or sc.get("somImagePath"):
                    som_meta = {
                        "elements": sc["elements"],
                        "semanticSnapshot": sc["semanticSnapshot"],
                        "somImagePath": sc["somImagePath"],
                    }
                hdr = "Màn hình" if lang == "vi" else "Screen"
                display_sections.append(f"**{hdr}**\n{sc['display']}")
                if sc.get("spoken"):
                    spoken_parts.append(str(sc["spoken"]).strip())

            elif skind == "alis_local_info":
                topic = str(sub.get("topic") or "all")
                subtask_labels.append(f"alis_local_info:{topic}")
                st_id = _rt.record_step_start(run_id, s_idx, f"alis_{topic}", side_effect=False, now_ms=now_ms)
                live_res = alis_local_bridge.format_live_state(_rt._tctx().current_turn_live_snapshot, topic=topic, query=prompt, lang=lang)
                md_part = str(live_res.get("markdown") or "").strip()
                if topic == "system":
                    try:
                        tel_res = desktop_control.get_system_telemetry()
                        tel_lines = "\n".join(tel_res.get("lines", [])[:4])
                        if tel_lines and tel_lines not in md_part:
                            md_part = f"{md_part}\n{tel_lines}".strip()
                    except Exception:
                        pass
                _rt.record_step_finish(st_id, status="completed", detail=live_res.get("data"))
                _rt.advance_turn(run_id, now_ms=now_ms)
                hdr = (section_titles_vi if lang == "vi" else section_titles_en).get(topic, topic.title())
                display_sections.append(f"**{hdr}**\n{md_part}")
                sp_part = str(live_res.get("spoken") or "").strip()
                if sp_part:
                    spoken_parts.append(sp_part)

            elif skind == "alis_service_control":
                act = str(sub.get("action") or "")
                tgt = str(sub.get("target") or "")
                val = str(sub.get("value") or "")
                subtask_labels.append(f"alis_service_control:{act}")
                st_id = _rt.record_step_start(run_id, s_idx, f"alis_ctrl_{act}", side_effect=True, now_ms=now_ms)
                client_act = {"action": act, "target": tgt, "value": val}
                all_client_actions.append(client_act)
                if act in ("night_light_set", "gamemode_set", "dnd_set"):
                    lbl_base = {"night_light_set": "Night Light", "gamemode_set": "Game Mode", "dnd_set": "Do Not Disturb"}[act]
                    act_msg = (f"Đã {'bật' if val == 'on' else 'tắt'} {lbl_base}." if lang == "vi" else f"Turned {lbl_base} {val}.")
                else:
                    act_msg = (ctrl_labels_vi if lang == "vi" else ctrl_labels_en).get(act, f"Executed {act}.")
                _rt.record_step_finish(st_id, status="completed", detail=client_act)
                _rt.advance_turn(run_id, now_ms=now_ms)
                display_sections.append(act_msg)
                spoken_parts.append(act_msg)

            elif skind == "nexus_knowledge":
                sub_k = str(sub.get("subkind") or "search").strip().lower()
                q_nx = str(sub.get("query") or prompt).strip()
                v_override = _rt._tctx().current_turn_nexus_vault
                subtask_labels.append(f"nexus_knowledge:{sub_k}")
                st_id = _rt.record_step_start(run_id, s_idx, f"nexus_{sub_k}", side_effect=False, now_ms=now_ms)
                if sub_k in ("overview", "journal", "finance", "collections"):
                    ov = nexus_rag.get_nexus_overview(vault_path=v_override, topic=sub_k)
                    nx_md = alis_local_bridge.format_nexus_reply(sub_k, ov, query=q_nx, lang=lang)
                    nx_det = ov.get("stats")
                else:
                    nx_res = nexus_rag.search_nexus_knowledge(q_nx, vault_path=v_override, top_k=4, token_budget=700)
                    nx_md = alis_local_bridge.format_nexus_reply("search", nx_res, query=q_nx, lang=lang)
                    nx_det = {"matches": len(nx_res.get("citations") or [])}
                _rt.record_step_finish(st_id, status="completed", detail=nx_det)
                _rt.advance_turn(run_id, now_ms=now_ms)
                display_sections.append(f"**Nexus**\n{nx_md}")
                nx_spoken = desktop_control._clean_text_for_tts(nx_md, context_prompt=prompt, max_chars=260)
                if nx_spoken:
                    spoken_parts.append(nx_spoken)

        observations.extend(all_obs)
        display_msg = "\n\n".join(s for s in display_sections if s).strip()
        clean_spoken_parts = []
        for sp in spoken_parts:
            sp_s = " ".join(sp.split()).strip()
            if not sp_s:
                continue
            if sp_s[-1] not in ".!?;:…":
                sp_s += "."
            clean_spoken_parts.append(sp_s)
        spoken_msg = " ".join(clean_spoken_parts).strip()

        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(
            display_msg,
            spoken_text=spoken_msg,
            expression="working",
            status="completed",
            run_id=run_id,
            language=lang,
            observations=observations,
            session_ctx=session_ctx,
            images=all_images,
        )
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {
            "handled": True,
            "intent": kind,
            "subtaskIntents": subtask_labels,
            "clientActions": all_client_actions,
            **som_meta,
            **res,
            "userMessageId": u_id,
            "assistantMessageId": a_id,
            "historySaved": saved,
        }

    if kind == "gui_action":
        run_source = str(options.get("runSource") or "interactive")
        if run_source == "rule":
            raise AgentPermissionError("rule_gui_forbidden", "Background rules are not allowed to control mouse/keyboard or focus.")
        folded_gui = _rt._fold_ascii(prompt)
        sub_gui = str(intent.get("subkind") or "")
        is_fill_action = sub_gui == "fill" or bool(
            re.search(r"\b(?:fill|set_text|type|nhap|dien)\s+(?:vao\s+|into\s+)?(?:\[\d+\]|@e\d+\b)", folded_gui)
        )
        is_focus_elem = sub_gui == "focus_element" or bool(
            re.search(r"\bfocus(?:_element)?\s+(?:vao\s+|on\s+)?(?:\[\d+\]|@e\d+\b)", folded_gui)
        )
        is_atspi_action = sub_gui == "atspi_action" or bool(
            re.search(r"\batspi_action\b", folded_gui)
        )
        is_som_click = (
            is_fill_action
            or is_focus_elem
            or is_atspi_action
            or sub_gui == "som_click"
            or bool(
                re.search(
                    r"\b(?:som_click|click\s+(?:mark\s+|element\s+|button\s+|into\s+)?(?:\[?#?\d+\]?|@e\d+\b)|click\s+(?:button|element|nut)\s+['\"`][^'\"`]+['\"`])",
                    folded_gui,
                )
            )
        )
        try:
            if is_som_click:
                m_ref = re.search(r"(@e\d+)\b", folded_gui)
                m_mark = (
                    re.search(r"(?:mark|element|o|so|\[|#|@e)\s*(\d+)\b", folded_gui)
                    or re.search(r"\b(?:click|bam|nhan|tap|press|chon|fill|set_text|type|nhap|dien|focus|focus_element|atspi_action)\s+(?:vao\s+|into\s+|on\s+|mark\s+|element\s+|button\s+|nut\s+)?(?:\[?#?(\d+)\]?|@e(\d+)\b)", folded_gui)
                    or re.search(r"^/som\s+(?:\[?#?(\d+)\]?|@e(\d+)\b)", folded_gui)
                )
                m_elem = re.search(r"""(?:button|element|nut|click)\s+['"`]([^'"`]+)['"`]""", prompt, re.IGNORECASE)
                m_role = re.search(r"\b(button|entry|text|link|checkbox|menuitem|tab)\b", folded_gui)
                m_win_explicit = re.search(r"(?:window|cua so)\s+#?(\d+)\b", folded_gui)
                win_id = int(m_win_explicit.group(1)) if m_win_explicit else None
                ref_val = m_ref.group(1) if m_ref else ""
                mark_digits = next((g for g in (m_mark.groups() if m_mark else ()) if g and g.isdigit()), None)
                mark_val = int(mark_digits) if mark_digits else None
                elem_val = m_elem.group(1).strip() if m_elem else ""
                role_val = m_role.group(1).strip() if m_role else ""
                fill_text = ""
                if is_fill_action:
                    m_q_txt = re.search(r"""['"`]([^'"`]+)['"`]""", prompt)
                    if m_q_txt:
                        fill_text = m_q_txt.group(1)
                    else:
                        m_after_ref = re.search(r"(?:@e\d+|\[\d+\])\s+(?:with\s+|voi\s+|to\s+)?(.+)$", prompt, re.IGNORECASE)
                        if m_after_ref:
                            fill_text = m_after_ref.group(1).strip()
                mcp_tool_name = (
                    "fill"
                    if is_fill_action
                    else ("focus_element" if is_focus_elem else ("atspi_action" if is_atspi_action else "som_click"))
                )
                mcp_gui = mcp_client.call_tool(
                    "computer-use-linux",
                    mcp_tool_name,
                    {
                        "ref": ref_val,
                        "markId": mark_val,
                        "element": elem_val,
                        "role": role_val,
                        "text": fill_text,
                        "targetWindowId": win_id,
                        "requireScale": True,
                        "allowLiveInput": _rt._tctx().live_gui_control,
                        "nowMs": now_ms,
                    },
                    companion_root=companion_root,
                    enabled_overrides={"computer-use-linux": True},
                )
                gui_res = mcp_gui.get("structured")
                if not isinstance(gui_res, dict) or "observation" not in gui_res:
                    gui_res = perform_gui_action(
                        action_type=mcp_tool_name,
                        target_window_id=win_id,
                        require_scale=True,
                        allow_live_input=_rt._tctx().live_gui_control,
                        now_ms=now_ms,
                        text=fill_text,
                        mark_id=mark_val,
                        element_name=elem_val,
                        role=role_val,
                        ref=ref_val,
                    )
            else:
                m_win = re.search(r"\b(\d+)\b", prompt)
                win_id = int(m_win.group(1)) if m_win else session_ctx.get("lastWindowId")
                req_scale = "click" in folded_gui or "toa do" in folded_gui
                mcp_gui = mcp_client.call_tool(
                    "computer-use-linux",
                    "window_action",
                    {
                        "action": "focus_window" if m_win else "inspect_window",
                        "targetWindowId": win_id,
                        "requireScale": req_scale,
                        "allowLiveInput": _rt._tctx().live_gui_control,
                        "nowMs": now_ms,
                    },
                    companion_root=companion_root,
                    enabled_overrides={"computer-use-linux": True},
                )
                gui_res = mcp_gui.get("structured")
                if not isinstance(gui_res, dict) or "observation" not in gui_res:
                    gui_res = perform_gui_action(
                        action_type="focus_window" if m_win else "inspect_window",
                        target_window_id=win_id,
                        require_scale=req_scale,
                        allow_live_input=_rt._tctx().live_gui_control,
                        now_ms=now_ms,
                    )
        except McpError as exc:
            raise ScreenContextError(exc.code, exc.message) from exc
        observations.append(gui_res["observation"])
        gui_ok = gui_res.get("ok") is not False
        if gui_ok:
            msg = (
                f"Đã thực hiện thao tác cửa sổ có kiểm chứng: {gui_res['summary']}."
                if lang == "vi"
                else f"Completed verified window action: {gui_res['summary']}."
            )
        else:
            msg = str(gui_res.get("summary") or "GUI action could not be executed.")
        _rt.finish_run(run_id, status="completed" if gui_ok else "failed", now_ms=now_ms)
        res = _rt._format_reply(
            msg,
            expression="happy" if gui_ok else "thinking",
            status="completed" if gui_ok else "failed",
            run_id=run_id,
            language=lang,
            observations=observations,
            session_ctx=session_ctx,
        )
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        is_explicit_som_cmd = folded_gui.startswith("/som")
        return {
            "handled": True,
            "intent": kind if is_explicit_som_cmd else ("screen_observe" if is_som_click else kind),
            "targetElement": gui_res.get("resolvedElement") or gui_res.get("targetElement"),
            "ref": gui_res.get("ref") or (gui_res.get("resolvedElement") or {}).get("ref") or "",
            "clickedCoords": {"x": gui_res.get("x"), "y": gui_res.get("y")} if "x" in gui_res else gui_res.get("clickedCoords"),
            "cursorEvent": gui_res.get("cursorEvent"),
            **res,
            "userMessageId": u_id,
            "assistantMessageId": a_id,
            "historySaved": saved,
        }

    if kind == "system_control":
        sub = intent["subkind"]
        folded = _rt._fold_ascii(prompt)
        step_id = _rt.record_step_start(run_id, 1, f"system_{sub}", side_effect=(sub == "process" and "kill" in folded), now_ms=now_ms)
        if sub == "process":
            if any(k in folded for k in ("dung tien trinh", "tat tien trinh", "kill process", "kill pid")):
                m_pid = re.search(r"\b(\d{2,8})\b", prompt)
                pid_val = int(m_pid.group(1)) if m_pid else 0
                proc_res = desktop_control.manage_processes(action="kill", pid=pid_val)
            elif any(k in folded for k in ("tim tien trinh", "find process", "search process")):
                q_match = re.sub(
                    r"^(?:hay\s+|vui long\s+|please\s+)?(?:/process(?:es)?\s+|tim tien trinh|tìm tiến trình|find process|search process)\s*",
                    "",
                    prompt,
                    flags=re.IGNORECASE,
                ).strip()
                proc_res = desktop_control.manage_processes(action="search", query=q_match)
            else:
                proc_res = desktop_control.manage_processes(action="list")
            _rt.record_step_finish(step_id, status="completed", detail=proc_res)
            _rt.advance_turn(run_id, now_ms=now_ms)
            body = "\n".join(f"- `{ln}`" for ln in proc_res.get("lines", []))
            msg = f"{proc_res['summary']}" + (f":\n{body}" if body else "")
        elif sub == "network_or_service":
            if "service" in folded:
                m_srv = re.search(r"(?:service)\s+([A-Za-z0-9_.\-@]+)", prompt, re.IGNORECASE)
                sname = m_srv.group(1) if m_srv else ""
                act = "service_restart" if ("restart" in folded or "khoi dong lai" in folded) else "service_status"
                net_res = desktop_control.inspect_network_or_service(action=act, target=sname, user_scope=True)
            else:
                net_res = desktop_control.inspect_network_or_service(action="network")
            _rt.record_step_finish(step_id, status="completed", detail=net_res)
            _rt.advance_turn(run_id, now_ms=now_ms)
            body = "\n".join(f"- {ln}" for ln in net_res.get("lines", []))
            msg = f"{net_res['summary']}" + (f":\n{body}" if body else "")
        else:
            tel_res = desktop_control.get_system_telemetry()
            _rt.record_step_finish(step_id, status="completed", detail=tel_res)
            _rt.advance_turn(run_id, now_ms=now_ms)
            body = "\n".join(tel_res.get("lines", []))
            live_sys = alis_local_bridge.format_live_state(_rt._tctx().current_turn_live_snapshot, topic="system", query=prompt, lang=lang)
            extra_sys = str(live_sys.get("markdown") or "").strip() if _rt._tctx().current_turn_live_snapshot else ""
            msg = (
                f"Trạng thái hệ thống hiện tại ({tel_res['summary']}):\n{body}"
                if lang == "vi"
                else f"System telemetry ({tel_res['summary']}):\n{body}"
            )
            if extra_sys:
                msg += f"\n\n{extra_sys}"
        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(msg, expression="working", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

    if kind == "desktop_control":
        sub = intent["subkind"]
        folded = _rt._fold_ascii(prompt)
        step_id = _rt.record_step_start(run_id, 1, f"desktop_{sub}", side_effect=(sub != "windows"), now_ms=now_ms)
        if sub == "windows":
            if any(k in folded for k in ("dong cua so", "close window")):
                m_id = re.search(r"\b(\d+)\b", prompt)
                desk_res = desktop_control.manage_desktop(action="close_window", target=m_id.group(1) if m_id else "")
            elif re.search(r"\b(?:chuyen|dua)\s+cua\s+so(?:\s+#?\d+)?\s+sang\s+workspace|\b(?:move|send)\s+window(?:\s+#?\d+)?\s+to\s+workspace", folded):
                m_ws = re.search(r"(?:workspace)\s+#?(\d+)", folded)
                m_win = re.search(r"(?:window|cua so)\s+#?(\d+)", folded)
                ws_target = m_ws.group(1) if m_ws else "1"
                win_target = m_win.group(1) if m_win else ""
                desk_res = desktop_control.manage_desktop(action="move_window_to_workspace", target=ws_target, value=win_target)
            elif any(k in folded for k in ("consume or expel", "gop hoac tach cua so")):
                dir_val = "right" if ("right" in folded or "phai" in folded) else "left"
                desk_res = desktop_control.manage_desktop(action="consume_or_expel_window", value=dir_val)
            elif any(k in folded for k in ("gop cua so vao cot", "consume window into column", "consume into column", "consume window")):
                desk_res = desktop_control.manage_desktop(action="consume_window_into_column")
            elif any(k in folded for k in ("tach cua so khoi cot", "expel window from column", "expel from column", "expel window")):
                desk_res = desktop_control.manage_desktop(action="expel_window_from_column")
            elif any(k in folded for k in ("do rong cot", "column width", "set column width", "resize column", "resize window")):
                m_pct = re.search(r"([+\-]?\d+\s*%|\d+\s*px)", prompt)
                val = m_pct.group(1).replace(" ", "") if m_pct else "50%"
                desk_res = desktop_control.manage_desktop(action="set_column_width", value=val)
            elif any(k in folded for k in ("chieu cao cua so", "window height", "set window height")):
                m_pct = re.search(r"([+\-]?\d+\s*%|\d+\s*px)", prompt)
                val = m_pct.group(1).replace(" ", "") if m_pct else "50%"
                desk_res = desktop_control.manage_desktop(action="set_window_height", value=val)
            elif any(k in folded for k in ("toan man hinh", "fullscreen window", "toggle fullscreen")):
                m_id = re.search(r"\b(\d+)\b", prompt)
                desk_res = desktop_control.manage_desktop(action="fullscreen_window", target=m_id.group(1) if m_id else "")
            elif any(k in folded for k in ("cua so noi", "float window", "floating window", "toggle floating", "unfloat window")):
                m_id = re.search(r"\b(\d+)\b", prompt)
                desk_res = desktop_control.manage_desktop(action="toggle_window_floating", target=m_id.group(1) if m_id else "")
            elif any(k in folded for k in ("can giua cot", "center column")):
                desk_res = desktop_control.manage_desktop(action="center_column")
            elif any(k in folded for k in ("maximize column", "phong to cot")):
                desk_res = desktop_control.manage_desktop(action="maximize_column")
            elif any(k in folded for k in ("expand column", "mo rong cot")):
                desk_res = desktop_control.manage_desktop(action="expand_column_to_available_width")
            elif any(k in folded for k in ("chuyen workspace", "switch workspace", "go to workspace")):
                m_ws = re.search(r"\b(\d+)\b", prompt)
                desk_res = desktop_control.manage_desktop(action="switch_workspace", target=m_ws.group(1) if m_ws else "1")
            else:
                desk_res = desktop_control.manage_desktop(action="list_windows")
        elif sub == "launch":
            m_app = re.search(
                r"^(?:hãy\s+|vui lòng\s+|please\s+)?(?:mở ứng dụng|mo ung dung|chạy ứng dụng|chay ung dung|khởi động ứng dụng|khoi dong ung dung|open app|launch app|start app)\s+(.+)$",
                prompt,
                re.IGNORECASE,
            )
            target_app = (m_app.group(1) if m_app else prompt.split()[-1]).strip().strip("'\"`")
            desk_res = desktop_control.manage_desktop(action="launch_app", target=target_app)
        elif sub == "volume":
            if "tat tieng" in folded or (re.search(r"\bmute\b", folded) and "unmute" not in folded):
                val = "mute"
            elif "bat tieng" in folded or "unmute" in folded:
                val = "unmute"
            elif "tang" in folded or "up" in folded:
                m_num = re.search(r"(\d+)\s*%", prompt)
                val = f"+{m_num.group(1)}%" if m_num else "up"
            elif "giam" in folded or "down" in folded:
                m_num = re.search(r"(\d+)\s*%", prompt)
                val = f"-{m_num.group(1)}%" if m_num else "down"
            else:
                m_num = re.search(r"(\d+)\s*%?", prompt)
                val = f"{m_num.group(1)}%" if m_num else "get"
            desk_res = desktop_control.manage_desktop(action="volume", value=val)
        elif sub == "brightness":
            if "tang" in folded or "up" in folded:
                val = "up"
            elif "giam" in folded or "down" in folded:
                val = "down"
            else:
                m_num = re.search(r"(\d+)\s*%?", prompt)
                val = f"{m_num.group(1)}%" if m_num else "get"
            desk_res = desktop_control.manage_desktop(action="brightness", value=val)
        elif sub == "media":
            if "tiep theo" in folded or "next" in folded:
                val = "next"
            elif "truoc" in folded or "previous" in folded or "prev" in folded:
                val = "previous"
            elif "tam dung" in folded or "pause" in folded:
                val = "pause"
            elif "phat" in folded or "play" in folded:
                val = "play"
            else:
                val = "play-pause"
            desk_res = desktop_control.manage_desktop(action="media", value=val)
        elif sub == "clipboard":
            if any(k in folded for k in ("copy vao", "ghi vao", "luu vao", "set clipboard", "copy to clipboard")):
                m_col = re.search(r":\s*([\s\S]+)$", prompt)
                m_q = re.search(r"""['"`]([^'"`]+)['"`]""", prompt)
                clip_val = m_col.group(1).strip() if m_col else (m_q.group(1) if m_q else "")
                desk_res = desktop_control.manage_desktop(action="clipboard_set", value=clip_val)
            else:
                desk_res = desktop_control.manage_desktop(action="clipboard_get")
        elif sub in ("bluetooth", "wifi", "audio_device", "power_profile", "session_power"):
            def _queue_desktop_confirm(c_act: str, c_tgt: str, c_val: str, c_vi: str, c_en: str) -> dict:
                cid = _rt._issue_confirm_id("conf")
                session_ctx["pendingDesktopControl"] = {
                    "confirmId": cid,
                    "action": c_act,
                    "target": c_tgt,
                    "value": c_val,
                }
                session_ctx["pendingConfirmId"] = cid
                _rt.save_session_context(session_ctx, now_ms=now_ms)
                _rt.record_step_finish(step_id, status="awaiting_confirmation", detail={"action": c_act, "target": c_tgt, "value": c_val, "confirmId": cid})
                _rt.finish_run(run_id, status="awaiting_confirmation", now_ms=now_ms)
                c_msg = c_vi if lang == "vi" else c_en
                c_res = _rt._format_reply(
                    c_msg,
                    expression="thinking",
                    status="awaiting_confirmation",
                    run_id=run_id,
                    language=lang,
                    requires_confirmation=True,
                    confirm_id=cid,
                    session_ctx=session_ctx,
                )
                u_id, a_id, saved = _rt._persist_turn_to_history(prompt, c_res["text"]) if persist_history else (0, 0, False)
                return {"handled": True, "intent": kind, **c_res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

            if sub == "session_power":
                sp_val = "suspend" if any(k in folded for k in ("nghi", "ngu", "sleep", "suspend", "tam ngung")) else "lock"
                lbl_vi = "tạm ngủ (suspend) hệ thống" if sp_val == "suspend" else "khoá màn hình (lock session)"
                lbl_en = "suspend the system" if sp_val == "suspend" else "lock the screen"
                return _queue_desktop_confirm(
                    "session_power", "", sp_val,
                    f"Xác nhận **{lbl_vi}**? Trả lời **đồng ý** hoặc **huỷ**.",
                    f"Confirm action to **{lbl_en}**? Reply **confirm** or **cancel**.",
                )
            if sub == "bluetooth":
                if any(k in folded for k in ("ngat ket noi", "disconnect", "ngat bluetooth")):
                    m_dev = re.search(r"(?:bluetooth|ket noi|disconnect)\s+([^\n,.;]+)$", prompt, re.I)
                    bt_tgt = m_dev.group(1).strip() if m_dev else ""
                    return _queue_desktop_confirm(
                        "bluetooth_disconnect", bt_tgt, "",
                        f"Xác nhận ngắt kết nối Bluetooth `{bt_tgt or 'thiết bị'}`? Trả lời **đồng ý** hoặc **huỷ**.",
                        f"Confirm disconnecting Bluetooth `{bt_tgt or 'device'}`? Reply **confirm** or **cancel**.",
                    )
                if any(k in folded for k in ("ket noi", "connect")):
                    m_dev = re.search(r"(?:bluetooth|ket noi|connect(?:\s+to)?)\s+([^\n,.;]+)$", prompt, re.I)
                    bt_tgt = m_dev.group(1).strip() if m_dev else ""
                    desk_res = desktop_control.manage_desktop(action="bluetooth_connect", target=bt_tgt)
                elif any(k in folded for k in ("bat", "turn on", "enable")) and "trang thai" not in folded:
                    desk_res = desktop_control.manage_desktop(action="bluetooth_toggle", value="on")
                elif any(k in folded for k in ("tat", "turn off", "disable")) and "trang thai" not in folded:
                    return _queue_desktop_confirm(
                        "bluetooth_toggle", "", "off",
                        "Xác nhận **tắt Bluetooth** (có thể ngắt tai nghe/thiết bị đang kết nối)? Trả lời **đồng ý** hoặc **huỷ**.",
                        "Confirm **turning off Bluetooth** (may disconnect paired audio/input devices)? Reply **confirm** or **cancel**.",
                    )
                elif "toggle" in folded or "dao" in folded:
                    desk_res = desktop_control.manage_desktop(action="bluetooth_toggle", value="toggle")
                else:
                    desk_res = desktop_control.manage_desktop(action="bluetooth_status")
            elif sub == "wifi":
                if any(k in folded for k in ("tat wifi", "turn off wifi", "disable wifi")):
                    return _queue_desktop_confirm(
                        "wifi_toggle", "", "off",
                        "Xác nhận **tắt Wi-Fi** (có thể làm gián đoạn kết nối mạng)? Trả lời **đồng ý** hoặc **huỷ**.",
                        "Confirm **turning off Wi-Fi** (may drop active network connections)? Reply **confirm** or **cancel**.",
                    )
                if any(k in folded for k in ("bat wifi", "turn on wifi", "enable wifi")):
                    desk_res = desktop_control.manage_desktop(action="wifi_toggle", value="on")
                elif any(k in folded for k in ("danh sach wifi", "wifi list", "scan wifi", "mang wifi")):
                    desk_res = desktop_control.manage_desktop(action="wifi_list")
                elif any(k in folded for k in ("ket noi wifi", "connect wifi", "connect to wifi")):
                    m_q = re.search(r"""wifi\s+(?:to\s+|vao\s+)?["']([^"']+)["']""", prompt, re.I)
                    m_ss = m_q or re.search(r"(?:ket\s*noi|connect)(?:\s+to)?\s+wifi\s+(?:to\s+|vao\s+)?([^\n,.;]+)", prompt, re.I) or re.search(r"\bwifi\s+(?:to\s+|vao\s+)?([^\n,.;]+)", prompt, re.I)
                    ssid_tgt = m_ss.group(1).strip() if m_ss else ""
                    desk_res = desktop_control.manage_desktop(action="wifi_connect", target=ssid_tgt)
                else:
                    desk_res = desktop_control.manage_desktop(action="wifi_status")
            elif sub == "audio_device":
                if any(k in folded for k in ("tat mic", "khoa mic", "mute mic")):
                    desk_res = desktop_control.manage_desktop(action="mic_mute", value="mute")
                elif any(k in folded for k in ("bat mic", "mo mic", "unmute mic")):
                    desk_res = desktop_control.manage_desktop(action="mic_mute", value="unmute")
                elif "toggle mic" in folded:
                    desk_res = desktop_control.manage_desktop(action="mic_mute", value="toggle")
                elif any(k in folded for k in ("chuyen loa", "doi loa", "doi tai nghe", "set sink", "switch speaker", "output device")):
                    m_au = re.search(r"(?:sang|to|sink|speaker|loa|tai nghe)\s+([^\n,.;]+)$", prompt, re.I)
                    desk_res = desktop_control.manage_desktop(action="audio_set_sink", target=m_au.group(1).strip() if m_au else "")
                elif any(k in folded for k in ("doi micro", "chuyen mic", "set source", "input device")):
                    m_au = re.search(r"(?:sang|to|source|mic|micro)\s+([^\n,.;]+)$", prompt, re.I)
                    desk_res = desktop_control.manage_desktop(action="audio_set_source", target=m_au.group(1).strip() if m_au else "")
                else:
                    desk_res = desktop_control.manage_desktop(action="audio_devices")
            else:
                if any(k in folded for k in ("power-saver", "power saver", "tiet kiem")):
                    p_val = "power-saver"
                elif any(k in folded for k in ("performance", "hieu nang")):
                    p_val = "performance"
                elif any(k in folded for k in ("balanced", "can bang")):
                    p_val = "balanced"
                else:
                    p_val = "get"
                desk_res = desktop_control.manage_desktop(action="power_profile", value=p_val)
        else:
            m_col = re.search(r":\s*([\s\S]+)$", prompt)
            body_txt = m_col.group(1).strip() if m_col else prompt
            desk_res = desktop_control.manage_desktop(action="notify", target="Alis Companion", value=body_txt)

        ok_dc = bool(desk_res.get("ok", True)) and desk_res.get("status") != "failed"
        _rt.record_step_finish(step_id, status="completed" if ok_dc else "failed", detail=desk_res)
        _rt.advance_turn(run_id, now_ms=now_ms)
        body_lines = "\n".join(f"- {ln}" for ln in desk_res.get("lines", []))
        msg = f"{desk_res['summary']}" + (f":\n{body_lines}" if body_lines else "")
        _rt.finish_run(run_id, status="completed" if ok_dc else "failed", now_ms=now_ms)
        res = _rt._format_reply(
            msg,
            expression="happy" if ok_dc else "sad",
            status="completed" if ok_dc else "failed",
            run_id=run_id,
            language=lang,
            session_ctx=session_ctx,
        )
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {
            "handled": True,
            "intent": kind,
            "desktopResult": desk_res,
            **res,
            "userMessageId": u_id,
            "assistantMessageId": a_id,
            "historySaved": saved,
        }

    if kind == "desktop_schedule":
        folded = _rt._fold_ascii(prompt)
        step_id = _rt.record_step_start(run_id, 1, "desktop_schedule", side_effect=True, now_ms=now_ms)
        jobs_for_card: list[dict] = []
        sched_total = 0
        try:
            m_cancel_id = re.search(r"\b((?:rem|rec|watch|job)_[A-Za-z0-9_]+)\b", prompt)
            if any(k in folded for k in ("huy nhac nho", "huy lich hen", "cancel reminder", "cancel schedule")) or re.match(r"^/(?:remind|schedule)\s+cancel\b", folded):
                if not m_cancel_id:
                    raise SchedulerError("missing_job_id", "Specify a job ID (e.g. `rem_...`) to cancel.")
                cancelled = scheduler_store.cancel_job(m_cancel_id.group(1))
                all_jobs = scheduler_store.list_jobs()
                jobs_for_card = all_jobs[:4]
                sched_total = len(all_jobs)
                msg = (
                    f"Đã huỷ lịch hẹn `{cancelled['id']}` ({cancelled['title']})."
                    if lang == "vi"
                    else f"Cancelled scheduled job `{cancelled['id']}` ({cancelled['title']})."
                )
            elif any(k in folded for k in ("danh sach nhac nho", "xem lich hen", "list reminders", "scheduled jobs")) or re.match(r"^/(?:jobs|watches)\b", folded):
                all_jobs = scheduler_store.list_jobs()
                jobs_for_card = all_jobs[:4]
                sched_total = len(all_jobs)
                if all_jobs:
                    lines = [f"- `{j['id']}` ({j['kind']}): {j['title']}" for j in all_jobs[:12]]
                    msg = ("Lịch hẹn đang hoạt động:\n" if lang == "vi" else "Active scheduled jobs:\n") + "\n".join(lines)
                else:
                    msg = "Hiện chưa có nhắc nhở hoặc lịch hẹn nào đang hoạt động." if lang == "vi" else "No active scheduled jobs right now."
            elif any(k in folded for k in ("theo doi tien trinh", "bao khi tien trinh", "watch process", "notify when process")) or re.match(r"^/watch\b", folded):
                m_pid = re.search(r"\bpid\s*[:=]?\s*(\d+)\b|(?:^|\s)(\d{2,7})(?=$|\s)", folded)
                pid_val = int(m_pid.group(1) or m_pid.group(2)) if m_pid else None
                pname = ""
                if pid_val is None:
                    m_pn = re.search(r"(?:tien trinh|process|/watch)\s+([A-Za-z0-9_.+-]+)", prompt, re.I)
                    pname = m_pn.group(1).strip() if m_pn else ""
                created = scheduler_store.create_process_watch(
                    title=prompt[:120],
                    pid=pid_val,
                    process_name=pname,
                    prompt=prompt,
                    now_ms=now_ms,
                )
                all_jobs = scheduler_store.list_jobs()
                jobs_for_card = [created] + [j for j in all_jobs if j["id"] != created["id"]][:3]
                sched_total = len(all_jobs)
                msg = (
                    f"Đang theo dõi tiến trình `{created['watchName'] or created['watchPid']}` (mã `{created['id']}`) và sẽ báo khi kết thúc."
                    if lang == "vi"
                    else f"Watching process `{created['watchName'] or created['watchPid']}` (`{created['id']}`) and will notify on exit."
                )
            else:
                matched_days: list[str] = []
                for pat, code in (
                    (r"\b(?:monday|thu\s*2)\b", "mon"),
                    (r"\b(?:tuesday|thu\s*3)\b", "tue"),
                    (r"\b(?:wednesday|thu\s*4)\b", "wed"),
                    (r"\b(?:thursday|thu\s*5)\b", "thu"),
                    (r"\b(?:friday|thu\s*6)\b", "fri"),
                    (r"\b(?:saturday|thu\s*7)\b", "sat"),
                    (r"\b(?:sunday|chu\s*nhat)\b", "sun"),
                ):
                    if re.search(pat, folded) and code not in matched_days:
                        matched_days.append(code)
                is_recurring_req = (
                    bool(re.search(r"\b(?:daily@\d{1,2}:\d{2}|weekly@[a-z,]+@\d{1,2}:\d{2}|every:\d+m)\b", folded))
                    or any(k in folded for k in ("moi ngay", "moi sang", "moi toi", "hang ngay", "hang tuan", "moi tuan", "daily at", "weekly on"))
                    or bool(re.search(r"\b(?:every|moi)\s+\d+\s*(?:phut|minutes?|mins?)\b", folded))
                    or (bool(matched_days) and any(k in folded for k in ("every", "moi", "hang", "weekly")))
                )
                if is_recurring_req:
                    m_spec = re.search(r"\b((?:daily@\d{1,2}:\d{2}|weekly@[a-z,]+@\d{1,2}:\d{2}|every:\d+m))\b", folded)
                    m_every = re.search(r"\b(?:every|moi)\s+(\d+)\s*(?:phut|minutes?|mins?)\b", folded)
                    m_hhmm = re.search(r"\b(\d{1,2}:\d{2})\b", prompt)
                    hhmm_str = m_hhmm.group(1) if m_hhmm else "09:00"
                    if m_spec:
                        rec_spec = m_spec.group(1)
                    elif m_every:
                        rec_spec = f"every:{int(m_every.group(1))}m"
                    elif matched_days or "weekly" in folded or "hang tuan" in folded or "moi tuan" in folded:
                        days_tok = ",".join(matched_days) if matched_days else "mon"
                        rec_spec = f"weekly@{days_tok}@{hhmm_str}"
                    else:
                        rec_spec = f"daily@{hhmm_str}"
                    clean_ttl = re.sub(r"^/(?:remind|schedule)\s+", "", prompt, flags=re.I).strip()
                    created = scheduler_store.create_recurring(clean_ttl[:160] or rec_spec, rec_spec, prompt=prompt, now_ms=now_ms)
                    all_jobs = scheduler_store.list_jobs()
                    jobs_for_card = [created] + [j for j in all_jobs if j["id"] != created["id"]][:3]
                    sched_total = len(all_jobs)
                    msg = (
                        f"Đã tạo lịch lặp `{created['id']}` (`{created['recurrence']}`): {created['title']}."
                        if lang == "vi"
                        else f"Created recurring schedule `{created['id']}` (`{created['recurrence']}`): {created['title']}."
                    )
                else:
                    m_combo = re.search(
                        r"\b(\d+)\s*(?:gio|tieng|hours?|hrs?|h)\s*(?:(?:va|and)\s*)?(\d+)\s*(?:phut|minutes?|mins?|m)\b",
                        folded,
                    )
                    m_hrs = re.search(r"\b(?:sau\s+|in\s+)?(\d+)\s*(?:gio|tieng|hours?|hrs?|h)\b", folded)
                    m_mins = re.search(r"\b(?:sau\s+|in\s+)?(\d+)\s*(?:phut|minutes?|mins?|m)\b", folded)
                    m_hhmm = re.search(r"\b(\d{1,2}:\d{2})\b", prompt)
                    delay_m = None
                    at_t = ""
                    used_default = False
                    if m_combo:
                        delay_m = int(m_combo.group(1)) * 60 + int(m_combo.group(2))
                    elif m_hrs and m_mins:
                        delay_m = int(m_hrs.group(1)) * 60 + int(m_mins.group(1))
                    elif m_mins:
                        delay_m = int(m_mins.group(1))
                    elif m_hrs:
                        delay_m = int(m_hrs.group(1)) * 60
                    elif m_hhmm:
                        at_t = m_hhmm.group(1)
                    else:
                        delay_m = 5
                        used_default = True
                    clean_ttl = re.sub(r"^/(?:remind|schedule)\s+", "", prompt, flags=re.I).strip()
                    clean_ttl = re.sub(r"^(?:nhắc\s+tôi|nhac\s+toi|hẹn\s+giờ|hen\s+gio|remind\s+me)\s*", "", clean_ttl, flags=re.I).strip() or prompt[:120]
                    created = scheduler_store.create_reminder(
                        clean_ttl[:160],
                        delay_minutes=delay_m,
                        at_time=at_t,
                        prompt=prompt,
                        now_ms=now_ms,
                    )
                    all_jobs = scheduler_store.list_jobs()
                    jobs_for_card = [created] + [j for j in all_jobs if j["id"] != created["id"]][:3]
                    sched_total = len(all_jobs)
                    fallback_note = (
                        " (chưa thấy mốc giờ/phút cụ thể, tạm đặt mặc định 5 phút)"
                        if (used_default and lang == "vi")
                        else (" (no explicit duration found, defaulted to 5 minutes)" if used_default else "")
                    )
                    msg = (
                        f"Đã tạo nhắc nhở `{created['id']}`{fallback_note}: {created['title']}."
                        if lang == "vi"
                        else f"Created reminder `{created['id']}`{fallback_note}: {created['title']}."
                    )
            _rt.record_step_finish(step_id, status="completed", detail={"jobs": len(jobs_for_card), "totalActive": sched_total})
            _rt.advance_turn(run_id, now_ms=now_ms)
            _rt.finish_run(run_id, status="completed", now_ms=now_ms)
            res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {
                "handled": True,
                "intent": kind,
                "scheduleJobs": jobs_for_card,
                "scheduleTotalCount": sched_total,
                **res,
                "userMessageId": u_id,
                "assistantMessageId": a_id,
                "historySaved": saved,
            }
        except SchedulerError as exc:
            _rt.record_step_finish(step_id, status="failed", detail={"error": exc.code})
            _rt.finish_run(run_id, status="failed", now_ms=now_ms)
            err_msg = f"Không thể tạo/huỷ lịch hẹn ({exc.code}): {exc.message}" if lang == "vi" else f"Scheduler error ({exc.code}): {exc.message}"
            res = _rt._format_reply(err_msg, expression="sad", status="failed", run_id=run_id, language=lang, session_ctx=session_ctx)
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {"handled": True, "intent": kind, "errorCode": exc.code, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}


    return None

def handle_workspace_turn(_rt, ctx: TurnContext) -> dict | None:
    (prompt, folded_prompt, lang, intent, kind, options, session_ctx, companion_root, host_root, now_ms, persist_history, allow_screenshot, sudo_password_opt, reconciled, attached_info, run_id, receipts, observations) = _unpack_ctx(ctx)
    if kind == "code_task":
        sub = intent["subkind"]
        folded_plan_check = _rt._fold_ascii(prompt)
        raw_plan_path = _rt._extract_path_from_text(prompt, session_ctx) if sub == "plan" else None
        explicit_plan_path = (
            raw_plan_path
            if raw_plan_path and Path(raw_plan_path).expanduser().exists()
            else None
        )
        is_code_plan = bool(
            sub != "plan"
            or explicit_plan_path
            or re.search(
                r"\b(?:code|coding|project|du an|repo|repository|module|file|tep|thu muc|folder|directory|script|app|ung dung|kien truc|architecture|bug|test|tests|diagnostics|lsp|refactor|api|ui|qml|python|rust|js|ts|css|html|shader|plugin|mcp|skill|git|commit|branch|database|sql)\b",
                folded_plan_check,
            )
        )
        if is_code_plan:
            workspace, _ = _rt._resolve_conversational_target(prompt, session_ctx, expect_dir=True)
            if Path(workspace).is_file():
                workspace = str(Path(workspace).parent)
            session_ctx["lastProject"] = workspace
            session_ctx["lastDirectory"] = workspace
            _rt.save_session_context(session_ctx, now_ms=now_ms)
        else:
            workspace = ""

        if sub == "run_tests":
            perm = _rt.check_permission("shell_run", target_path=workspace, explicit_prompt_target=True, now_ms=now_ms)
            if not perm["allowed"]:
                if perm.get("requiresSudo"):
                    return _rt._prompt_for_system_sudo("run", workspace, prompt, lang, run_id, session_ctx, now_ms, persist_history=persist_history)
                conf = create_pending_confirmation("grant_directory", workspace, f"Run tests in {workspace}", {"levels": ["read", "write", "execute"], "originalPrompt": prompt}, now_ms)
                session_ctx["pendingConfirmId"] = str(conf.get("confirmId") or "")
                _rt.save_session_context(session_ctx, now_ms=now_ms)
                _rt.finish_run(run_id, status="awaiting_confirmation", now_ms=now_ms)
                msg = (
                    f"Để chạy kiểm tra trong `{workspace}`, bạn có đồng ý cấp quyền thực thi cho thư mục này không? (Trả lời 'đồng ý' hoặc 'huỷ')"
                    if lang == "vi"
                    else f"To run tests in `{workspace}`, do you grant execution permission for this folder? (Reply 'yes' or 'cancel')"
                )
                res = _rt._format_reply(msg, expression="thinking", status="awaiting_confirmation", run_id=run_id, language=lang, requires_confirmation=True, confirm_id=conf["confirmId"], session_ctx=session_ctx)
                u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
                return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

            test_res = run_project_tests(workspace)
            out_preview = "\n".join(test_res["lines"][:16])
            msg = (
                f"Kết quả chạy kiểm tra trong `{Path(workspace).name}` (`{test_res['status']}`, mã thoát `{test_res['exitCode']}`):\n{out_preview}"
                if lang == "vi"
                else f"Test execution in `{Path(workspace).name}` (`{test_res['status']}`, exit `{test_res['exitCode']}`):\n{out_preview}"
            )
        elif sub == "diagnostics_or_fix":
            diag_res = _rt.query_lsp(workspace, action="diagnostics")
            diags = diag_res["diagnostics"]
            if not diags:
                rmap = build_repo_map(workspace, token_budget=320)
                msg = (
                    f"Đã kiểm tra `{Path(workspace).name}` ({rmap['fileCount']} tệp, LSP `{diag_res['lspBinary']}`, tắt build scripts/proc-macro tự động): không phát hiện lỗi cú pháp/diagnostics nào."
                    if lang == "vi"
                    else f"Checked `{Path(workspace).name}` ({rmap['fileCount']} files, LSP `{diag_res['lspBinary']}`, buildScripts/procMacro disabled): no syntax or diagnostic errors found."
                )
            else:
                d_lines = "\n".join(f"- `{d['file']}:{d['line']}`: {d['message']}" for d in diags[:12])
                msg = (
                    f"Phát hiện {len(diags)} lỗi trong `{Path(workspace).name}`:\n{d_lines}"
                    if lang == "vi"
                    else f"Found {len(diags)} diagnostic error(s) in `{Path(workspace).name}`:\n{d_lines}"
                )
        elif sub == "plan":
            goal_text = re.sub(
                r"^(?:/plan\s+)?(?:(?:hãy|hay|vui lòng|vui long|giúp tôi|giup toi|giúp mình|giup minh|please)\s+)?(?:lap ke hoach|lập kế hoạch|len ke hoach|lên kế hoạch|thiet ke ke hoach|thiết kế kế hoạch|create a plan for|implementation plan(?:\s+for)?)?\s*:?\s*",
                "",
                prompt.strip(),
                flags=re.IGNORECASE,
            ).strip()
            goal_text = re.sub(r"^/plan\s*:?\s*", "", goal_text, flags=re.IGNORECASE).strip() or (Path(workspace).name if workspace else prompt.strip())
            display_goal = _rt.web_tools.clean_search_query(goal_text, for_plan=False) or goal_text
            display_goal = re.sub(r"^(?:cho\s+|for\s+)", "", display_goal, flags=re.IGNORECASE).strip() or goal_text

            # Perform live web search + top webpage reading when planning real-world / personal / travel / research tasks or when internet search is requested
            llm_plan_reply = ""
            web_context_text = ""
            fetched_pages_text = ""
            web_sources_md = ""
            web_highlights_lines: list[str] = []
            plan_steps: list[dict] = []
            plan_synthesized = False
            is_live_desktop = (
                (str(options.get("runSource") or "") == "interactive" or options.get("synthesizeWithLlm") is True)
                and os.environ.get("AQUA_TEST_AGENT_ENABLED") != "1"
                and not os.environ.get("AQUA_TEST_ENDPOINT")
                and not (bool(os.environ.get("ALIS_TEST_ISOLATED")) and not bool(options.get("endpoint")) and not bool(os.environ.get("AQUA_TEST_WEB_FIXTURE")))
            )
            folded_prompt = _rt._fold_ascii(prompt)
            wants_web_for_plan = (not is_code_plan) or any(
                kw in folded_prompt
                for kw in (
                    "internet",
                    "tra cuu",
                    "tim kiem",
                    "google",
                    "web",
                    "online",
                    "dia diem",
                    "thoi tiet",
                    "du lich",
                    "da ngoai",
                    "can tho",
                    "ha noi",
                    "sai gon",
                    "da nang",
                    "da lat",
                )
            )
            if is_live_desktop and wants_web_for_plan:
                search_q = _rt._extract_plan_search_query(goal_text, lang)
                if search_q:
                    w_step = _rt.record_step_start(run_id, 1, "web_search", side_effect=False, target_path=search_q, now_ms=now_ms)
                    try:
                        web_res = _rt.web_tools.web_search(search_q, max_results=5, timeout_sec=6.0)
                        w_results = web_res.get("results") or []
                        _rt.record_step_finish(w_step, status="completed", detail={"query": search_q, "count": len(w_results)})
                        plan_steps.append({"stepId": w_step, "tool": "web_search", "status": "completed", "targetPath": search_q})
                        if w_results:
                            web_sources_md = str(web_res.get("sources_markdown") or _rt.web_tools.format_markdown_sources(w_results, max_sources=5))
                            ctx_rows: list[str] = []
                            for idx, item in enumerate(w_results[:5], 1):
                                t_str = str(item.get("title") or "").strip()
                                s_str = str(item.get("snippet") or "").strip()
                                u_str = str(item.get("url") or "").strip()
                                dom_str = _rt.web_tools.short_source_domain(u_str)
                                ctx_rows.append(f"{idx}. {t_str} ({dom_str}): {s_str}")
                                if t_str and len(web_highlights_lines) < 3:
                                    web_highlights_lines.append(f"  - **{t_str}** ([{dom_str}]({u_str})): {s_str[:160]}")
                            web_context_text = "\n".join(ctx_rows)
                            if options.get("fetchTopPages") is not False:
                                effort_lvl = str(options.get("thinkingEffort") or "medium").strip().lower()
                                max_fetch_pages = int(options.get("maxFetchPages") or (3 if effort_lvl in ("max", "xhigh", "high") else 2))
                                _, fetched_pages_text = _rt._fetch_top_search_pages(
                                    run_id,
                                    w_results,
                                    plan_steps,
                                    max_pages=max_fetch_pages,
                                    max_chars_per_page=1800,
                                    timeout_sec=4.0,
                                    now_ms=now_ms,
                                )
                    except Exception as exc:
                        _rt.record_step_finish(w_step, status="failed", error_text=str(exc))

            if is_live_desktop:
                plan_endpoint, clean_model = _rt._resolve_live_llm(options)
                if plan_endpoint:
                    t0_llm = int(time.time() * 1000)
                    s_step = _rt.record_step_start(
                        run_id,
                        len(plan_steps) + 1,
                        "llm_synthesize",
                        side_effect=False,
                        target_path=clean_model or "local-llm",
                        now_ms=now_ms,
                    )
                    try:
                        effort = str(options.get("thinkingEffort") or "medium").strip().lower()
                        plan_max_tokens = 1800 if effort in ("max", "xhigh", "high") else (1200 if effort == "medium" else 700)
                        combined_web_ctx = web_context_text
                        if fetched_pages_text:
                            combined_web_ctx = (combined_web_ctx + "\n\n" + fetched_pages_text).strip()
                        if is_code_plan and workspace:
                            rmap_ctx = build_repo_map(workspace, token_budget=300)
                            files_ctx = ", ".join(e["path"] for e in rmap_ctx["entries"][:8])
                            sys_prompt = (
                                "Bạn là Alis-Companion. Hãy lập kế hoạch kỹ thuật chi tiết, rõ ràng bằng Markdown tiếng Việt (dùng tiêu đề ### và các bước cụ thể). Không sinh thẻ <think>. {REASON:none}"
                                if lang == "vi"
                                else "You are Alis-Companion. Write a thorough, actionable technical implementation plan in English Markdown (use ### headings and clear steps). Do not output <think>. {REASON:none}"
                            )
                            usr_prompt = f"{{REASON:none}}\nMục tiêu: {display_goal}\nWorkspace: {workspace} (Các tệp chính: {files_ctx})"
                            if combined_web_ctx:
                                usr_prompt += f"\n\nThông tin tra cứu trên Internet:\n{combined_web_ctx[:3600]}"
                        else:
                            if combined_web_ctx.strip():
                                sys_prompt = (
                                    "Bạn là Alis-Companion. Dựa trên kết quả tìm kiếm và nội dung chi tiết các trang web vừa đọc, hãy lập một kế hoạch đầy đủ, súc tích (~200-280 từ, mỗi mục 2-3 gạch đầu dòng ngắn gọn) bằng Markdown tiếng Việt với đủ 4 mục ###: "
                                    "1. Ý tưởng chủ đề & Chuẩn bị ngay, 2. Danh sách cần chuẩn bị (Đồ ăn & Thức uống, Vật dụng, Âm nhạc & Trò chơi), 3. Lịch trình theo khung giờ, và 4. Mẹo & Lưu ý quan trọng. "
                                    "Trích dẫn gọn tên miền nguồn tham khảo có thực trong dữ liệu bên dưới. Không sinh thẻ <think>. {REASON:none}"
                                    if lang == "vi"
                                    else "You are Alis-Companion. Using the web search results and webpage excerpts below, write a complete, concise, actionable plan (~200-280 words, 2-3 brief bullet points per section) in English Markdown covering all 4 ### sections: "
                                    "1. Concept, Theme & Immediate Prep, 2. Essential Checklist (Food & Drinks, Supplies, Music & Activities), 3. Time-Slotted Schedule, and 4. Host Tips. "
                                    "Cite key recommendations inline only from the provided domain names (e.g. [domain.com]). Ensure all 4 sections finish with complete sentences. Do not output <think>. {REASON:none}"
                                )
                                usr_prompt = (
                                    f"{{REASON:none}}\nPlanning Request: {display_goal}\n\n"
                                    f"Live Web Search & Webpage Excerpts:\n{combined_web_ctx[:4200]}\n\n"
                                    f"Synthesize these findings into a complete 4-section plan."
                                )
                            else:
                                sys_prompt = (
                                    "Bạn là Alis-Companion. Không có kết quả tìm kiếm web trực tuyến nào được trả về. Hãy lập một kế hoạch thực tế, đầy đủ, súc tích (~200-280 từ, mỗi mục 2-3 gạch đầu dòng ngắn gọn) bằng Markdown tiếng Việt với đủ 4 mục ###: "
                                    "1. Ý tưởng chủ đề & Chuẩn bị ngay, 2. Danh sách cần chuẩn bị (Đồ ăn & Thức uống, Vật dụng, Âm nhạc & Trò chơi), 3. Lịch trình theo khung giờ, và 4. Mẹo & Lưu ý quan trọng. "
                                    "Tuyệt đối KHÔNG bịa đặt tên miền, URL hay nguồn trích dẫn web. Không sinh thẻ <think>. {REASON:none}"
                                    if lang == "vi"
                                    else "You are Alis-Companion. No live web search results were retrieved. Write a complete, concise, actionable offline plan (~200-280 words, 2-3 brief bullet points per section) in English Markdown covering all 4 ### sections: "
                                    "1. Concept, Theme & Immediate Prep, 2. Essential Checklist (Food & Drinks, Supplies, Music & Activities), 3. Time-Slotted Schedule, and 4. Host Tips. "
                                    "Do NOT invent or cite any domain names, URLs, or web sources. Ensure all 4 sections finish with complete sentences. Do not output <think>. {REASON:none}"
                                )
                                usr_prompt = (
                                    f"{{REASON:none}}\nPlanning Request: {display_goal}\n\n"
                                    f"Note: Live web search returned 0 results. Provide a grounded offline plan without fabricating any web citations."
                                )
                        body = {
                            "model": clean_model or "default",
                            "messages": [
                                {"role": "system", "content": sys_prompt},
                                {"role": "user", "content": usr_prompt},
                            ],
                            "max_tokens": plan_max_tokens,
                            "temperature": (
                                round(max(0.0, min(2.0, float(options["temperature"]))), 2)
                                if isinstance(options.get("temperature"), (int, float))
                                else 0.45
                            ),
                            "reasoning_effort": "none",
                            "chat_template_kwargs": {"enable_thinking": False},
                        }
                        if _rt._is_mtp_model(clean_model):
                            body["repetition_penalty"] = 1.0
                            body["repeat_penalty"] = 1.0
                        raw_content = _rt._call_chat_completion_text(plan_endpoint, body, chunk_timeout=65.0, max_wall_sec=120.0)
                        if raw_content:
                            llm_plan_reply = raw_content
                            plan_synthesized = True
                        _rt.record_step_finish(
                            s_step,
                            status="completed" if llm_plan_reply else "failed",
                            target_path=clean_model or "local-llm",
                            detail={"chars": len(llm_plan_reply)},
                        )
                    except Exception as exc:
                        _rt.record_step_finish(s_step, status="failed", target_path=clean_model or "local-llm", error_text=str(exc))
                    finally:
                        dt_llm = max(1, int(round((int(time.time() * 1000) - t0_llm) / 1000.0)))
                        _rt._emit_activity_step(f"Thought for {dt_llm}s ›", kind="llm_think", status="completed")

            folded_goal = _rt._fold_ascii(display_goal)
            is_party_or_evening = any(
                k in folded_goal
                for k in ("tiec", "party", "sinh nhat", "birthday", "bbq", "8 gio toi", "20:00", "20h", "buoi toi", "toi mai", "dinner", "lien hoan")
            )
            if is_code_plan and workspace:
                rmap = build_repo_map(workspace, token_budget=400)
                matched_sk = skill_store.match_skills(goal_text, companion_root=companion_root, max_results=2)
                sk_names = ", ".join(f"`{s['name']}`" for s in matched_sk) if matched_sk else ("(không có)" if lang == "vi" else "(none)")
                top_files = "\n".join(f"  - {e['summary']}" for e in rmap["entries"][:8])
                if llm_plan_reply:
                    msg = (
                        f"### Kế hoạch thực thi cho: {display_goal}\n"
                        f"- **Workspace:** `{workspace}` ({rmap['fileCount']} tệp) · **Skills:** {sk_names}\n\n"
                        f"{llm_plan_reply}"
                        if lang == "vi"
                        else f"### Implementation Plan: {display_goal}\n"
                        f"- **Workspace:** `{workspace}` ({rmap['fileCount']} files) · **Skills:** {sk_names}\n\n"
                        f"{llm_plan_reply}"
                    )
                elif lang == "vi":
                    msg = (
                        f"### Kế hoạch thực thi cho: {display_goal}\n"
                        f"- **Workspace:** `{workspace}` ({rmap['fileCount']} tệp)\n"
                        f"- **Skills liên quan:** {sk_names}\n"
                        f"- **Cấu trúc tệp trọng tâm:**\n{top_files}\n"
                        f"- **Các bước đề xuất:**\n"
                        f"  1. Kiểm tra ngữ cảnh và các tệp liên quan trong `{Path(workspace).name}`.\n"
                        f"  2. Thực hiện chỉnh sửa nguyên tử đúng phạm vi được giao (hỏi ý kiến nếu ảnh hưởng module khác và tự động hoàn tác nếu không hiệu quả).\n"
                        f"  3. Chạy `/tests` hoặc `/diagnostics` để xác minh không có hồi quy.\n"
                        f"  4. Dùng `/learn` để lưu lại quy trình hoặc bài học mới vào Skill."
                    )
                else:
                    msg = (
                        f"### Implementation Plan: {display_goal}\n"
                        f"- **Workspace:** `{workspace}` ({rmap['fileCount']} files)\n"
                        f"- **Matched Skills:** {sk_names}\n"
                        f"- **Key Workspace Files:**\n{top_files}\n"
                        f"- **Execution Steps:**\n"
                        f"  1. Inspect affected files and contracts in `{Path(workspace).name}`.\n"
                        f"  2. Apply focused surgical edits (ask with options if other components are affected, and revert ineffective changes).\n"
                        f"  3. Run `/tests` or `/diagnostics` to verify zero regressions.\n"
                        f"  4. Run `/learn` to consolidate new workflow insights into a reusable Skill."
                    )
            else:
                if llm_plan_reply:
                    msg = llm_plan_reply
                elif lang == "vi":
                    highlights_block = (
                        "\n- **Gợi ý nổi bật từ Internet:**\n" + "\n".join(web_highlights_lines)
                        if web_highlights_lines
                        else ""
                    )
                    if is_party_or_evening:
                        msg = (
                            f"### Kế hoạch chi tiết: {display_goal}{highlights_block}\n"
                            f"- **1. Ý tưởng chủ đề & Danh sách chuẩn bị:**\n"
                            f"  - Xác nhận không gian tổ chức (tại nhà, sân thượng BBQ hoặc nhà hàng), số lượng khách mời và thực đơn chính kèm đồ uống.\n"
                            f"  - Chuẩn bị loa Bluetooth/playlist nhạc, ánh sáng ấm, bộ dụng cụ ăn uống, đá lạnh và trò chơi tương tác nhóm (Boardgame / Minigame).\n"
                            f"- **2. Lịch trình khung giờ buổi tối (20:00):**\n"
                            f"  - **19:00 – Chuẩn bị & Đón khách:** Bày trí bàn tiệc, kiểm tra âm thanh/ánh sáng và chuẩn bị đồ uống chào mừng (welcome drink).\n"
                            f"  - **20:00 – Khai tiệc & Ẩm thực:** Bắt đầu bữa tiệc chính lúc 8 giờ tối, nâng ly chúc mừng và thưởng thức các món chính.\n"
                            f"  - **21:00 – Giao lưu & Hoạt động nhóm:** Tổ chức minigame/boardgame, âm nhạc thư giãn, cắt bánh và chụp ảnh kỷ niệm.\n"
                            f"  - **22:00 – Kết thúc & Thu dọn:** Dùng tráng miệng nhẹ, hỗ trợ khách đặt xe về an toàn và thu dọn không gian.\n"
                            f"- **3. Lưu ý:** Chuẩn bị thêm món nhẹ/không cồn, lưu ý giảm âm lượng nhạc sau 22:00 và bố trí phương tiện di chuyển an toàn."
                        )
                    else:
                        msg = (
                            f"### Kế hoạch chi tiết: {display_goal}{highlights_block}\n"
                            f"- **1. Chuẩn bị & vật dụng cần thiết:**\n"
                            f"  - Xác định địa điểm cụ thể, thời gian xuất phát và kiểm tra dự báo thời tiết.\n"
                            f"  - Chuẩn bị đồ ăn nhẹ, nước uống, thảm trải, túi đựng rác và vật dụng cá nhân.\n"
                            f"- **2. Lịch trình gợi ý:**\n"
                            f"  - **08:30 – Buổi sáng:** Tập trung, di chuyển đến địa điểm, dựng khu vực nghỉ ngơi và tham quan/chụp ảnh.\n"
                            f"  - **11:30 – Buổi trưa:** Dùng bữa trưa, thưởng thức đặc sản địa phương, nghỉ ngơi thư giãn và vui chơi nhóm.\n"
                            f"  - **15:30 – Buổi chiều:** Tham gia hoạt động ngoài trời, thu dọn vệ sinh sạch sẽ và di chuyển về trước khi trời tối.\n"
                            f"- **3. Lưu ý:** Mang theo sạc dự phòng, kem chống nắng/mũ nón và thuốc y tế cơ bản."
                        )
                else:
                    highlights_block = (
                        "\n- **Top Web Highlights:**\n" + "\n".join(web_highlights_lines)
                        if web_highlights_lines
                        else ""
                    )
                    if is_party_or_evening:
                        msg = (
                            f"### Action Plan: {display_goal}{highlights_block}\n"
                            f"- **1. Theme & Preparation Checklist:**\n"
                            f"  - Confirm venue (home, rooftop BBQ, or private lounge), guest count, main menu, and beverages.\n"
                            f"  - Prepare speaker/playlist, warm lighting, tableware, ice, and group party games.\n"
                            f"- **2. Evening Schedule (20:00 Start):**\n"
                            f"  - **19:00 – Setup & Welcome:** Arrange the table, test lighting/music, and serve welcome drinks.\n"
                            f"  - **20:00 – Kickoff & Main Course:** Start the party at 8:00 PM with a toast and main dishes.\n"
                            f"  - **21:00 – Games & Socializing:** Group games, music, dessert/cake, and group photos.\n"
                            f"  - **22:00 – Wrap-Up:** Wind down, arrange safe rides home for guests, and tidy up.\n"
                            f"- **3. Host Tips:** Keep non-alcoholic and dietary options ready, lower music volume after 22:00, and plan safe transport."
                        )
                    else:
                        msg = (
                            f"### Action Plan: {display_goal}{highlights_block}\n"
                            f"- **1. Preparation & Checklist:**\n"
                            f"  - Confirm location, departure time, and weather forecast.\n"
                            f"  - Pack food, drinks, mat/blanket, trash bags, and personal essentials.\n"
                            f"- **2. Suggested Schedule:**\n"
                            f"  - **08:30 – Morning:** Arrive at the location, set up the base spot, and enjoy outdoor activities.\n"
                            f"  - **11:30 – Midday:** Lunch break, relaxation, and group games.\n"
                            f"  - **15:30 – Afternoon:** Clean up the area thoroughly and head back before sunset.\n"
                            f"- **3. Tips:** Bring a power bank, sunscreen/light jacket, and basic first-aid items."
                        )
            if web_sources_md and web_sources_md not in msg:
                src_label = "📚 **Nguồn tra cứu:**" if lang == "vi" else "📚 **Sources:**"
                msg = f"{msg.rstrip()}\n\n{src_label} {web_sources_md}"
            plan_clarification = None
            if "—" not in prompt:
                plan_goal_prefix = (
                    (f"Lên kế hoạch cho {display_goal}" if not re.search(r"\b(?:kế hoạch|ke hoach)\b", display_goal, re.I) else display_goal)
                    if lang == "vi"
                    else (f"Create a plan for {display_goal}" if not re.search(r"\bplan\b", display_goal, re.I) else display_goal)
                )
                if is_party_or_evening:
                    clar_q = (
                        "Để mình tinh chỉnh thực đơn, chi phí và kịch bản sát nhất cho buổi tiệc của bạn, bạn muốn chọn phong cách nào?"
                        if lang == "vi"
                        else "To tailor the menu, budget, and schedule to your exact party style, which option do you prefer?"
                    )
                    clar_opts = (
                        [
                            {
                                "label": "Tiệc ấm cúng tại nhà (Home Party / Đồ nướng & Lẩu)",
                                "description": "Chủ động không gian, tối ưu chi phí và dễ chuẩn bị cho nhóm 5–12 người",
                                "value": "Tiệc ấm cúng tại nhà với thực đơn đồ nướng/lẩu và boardgame",
                                "recommended": True,
                            },
                            {
                                "label": "Tiệc BBQ ngoài trời / Sân thượng (Chill & Acoustic)",
                                "description": "Không gian thoáng đãng, phù hợp tiệc nướng tối và giao lưu âm nhạc",
                                "value": "Tiệc BBQ ngoài trời/sân thượng phong cách chill & acoustic",
                                "recommended": False,
                            },
                            {
                                "label": "Đặt bàn tại Nhà hàng / Lounge riêng tư",
                                "description": "Tiện lợi trọn gói, không mất thời gian nấu nướng và dọn dẹp",
                                "value": "Tổ chức tại nhà hàng/lounge riêng tư phục vụ trọn gói",
                                "recommended": False,
                            },
                        ]
                        if lang == "vi"
                        else [
                            {
                                "label": "Cozy Home Party (Finger Food / Hotpot & Boardgames)",
                                "description": "Flexible, budget-friendly setup ideal for 5–12 guests",
                                "value": "Cozy home party with finger food and boardgames",
                                "recommended": True,
                            },
                            {
                                "label": "Outdoor / Rooftop BBQ & Acoustic Night",
                                "description": "Open-air evening vibe with grilled dishes and music",
                                "value": "Outdoor rooftop BBQ and acoustic party",
                                "recommended": False,
                            },
                            {
                                "label": "Private Restaurant / Lounge Reservation",
                                "description": "Full-service dining with zero prep or cleanup",
                                "value": "Private restaurant or lounge reservation",
                                "recommended": False,
                            },
                        ]
                    )
                elif is_code_plan:
                    clar_q = (
                        "Bạn muốn mình triển khai bước tiếp theo cho kế hoạch kỹ thuật này theo hướng nào?"
                        if lang == "vi"
                        else "How would you like to proceed with implementing this technical plan?"
                    )
                    clar_opts = (
                        [
                            {
                                "label": "Thực thi đúng phạm vi được giao & tự động hoàn tác nếu không hiệu quả",
                                "description": "Chỉ sửa các tệp được chỉ định, hỏi nếu ảnh hưởng phần khác và chạy test xác minh",
                                "value": "Thực thi đúng phạm vi chỉ định và chạy kiểm thử",
                                "recommended": True,
                            },
                            {
                                "label": "Kiểm tra ảnh hưởng chéo giữa các module trước khi sửa",
                                "description": "Phân tích phụ thuộc và hiển thị diff preview để bạn duyệt trước",
                                "value": "Phân tích ảnh hưởng chéo và xem trước diff",
                                "recommended": False,
                            },
                            {
                                "label": "Viết bản mẫu tối giản (Prototype) để kiểm chứng nhanh",
                                "description": "Thử nghiệm giải pháp nhỏ gọn trước khi áp dụng rộng",
                                "value": "Tạo bản mẫu tối giản (Prototype)",
                                "recommended": False,
                            },
                        ]
                        if lang == "vi"
                        else [
                            {
                                "label": "Execute strictly within assigned scope & auto-revert if ineffective",
                                "description": "Modify only assigned files, ask if other modules are affected, and verify with tests",
                                "value": "Execute strictly within assigned scope and run tests",
                                "recommended": True,
                            },
                            {
                                "label": "Audit cross-component impact & preview diff first",
                                "description": "Inspect dependent callers and show diff preview before editing",
                                "value": "Audit cross-component impact and preview diff",
                                "recommended": False,
                            },
                            {
                                "label": "Build a minimal prototype first",
                                "description": "Validate the core idea with minimal code changes",
                                "value": "Build a minimal prototype",
                                "recommended": False,
                            },
                        ]
                    )
                else:
                    clar_q = (
                        "Để mình hoàn thiện kế hoạch chi tiết sát với nhu cầu của bạn hơn, bạn muốn ưu tiên hướng nào?"
                        if lang == "vi"
                        else "To refine this plan further, which direction would you like to prioritize?"
                    )
                    clar_opts = (
                        [
                            {
                                "label": "Chi tiết hoá lịch trình, ngân sách dự kiến & danh sách chuẩn bị",
                                "description": "Bổ sung bảng chi phí ước tính và checklist mua sắm cụ thể",
                                "value": "Chi tiết hoá lịch trình, ngân sách dự kiến và checklist mua sắm",
                                "recommended": True,
                            },
                            {
                                "label": "Gợi ý thêm các địa điểm & hoạt động trải nghiệm",
                                "description": "So sánh các lựa chọn địa điểm và hoạt động nhóm phù hợp",
                                "value": "Gợi ý thêm địa điểm và hoạt động trải nghiệm đặc sắc",
                                "recommended": False,
                            },
                            {
                                "label": "Phương án tối giản, gọn nhẹ & tiết kiệm thời gian",
                                "description": "Ưu tiên dịch vụ có sẵn và giảm thiểu khâu chuẩn bị",
                                "value": "Phương án tối giản, gọn nhẹ và tiết kiệm thời gian",
                                "recommended": False,
                            },
                        ]
                        if lang == "vi"
                        else [
                            {
                                "label": "Detailed schedule, budget breakdown & shopping checklist",
                                "description": "Add estimated costs and an itemized preparation checklist",
                                "value": "Detailed schedule, budget breakdown, and shopping checklist",
                                "recommended": True,
                            },
                            {
                                "label": "Compare alternative venues & group activities",
                                "description": "Explore top venue options and interactive activities",
                                "value": "Compare alternative venues and group activities",
                                "recommended": False,
                            },
                            {
                                "label": "Minimal-prep, time-saving setup",
                                "description": "Streamline supplies and use ready-made services",
                                "value": "Minimal-prep, time-saving setup",
                                "recommended": False,
                            },
                        ]
                    )
                plan_clarification = _rt._build_clarification_payload(
                    question=clar_q,
                    options=clar_opts,
                    original_prompt=plan_goal_prefix,
                    language=lang,
                    kind="plan_followup",
                )
                session_ctx["pendingClarification"] = plan_clarification
                _rt.save_session_context(session_ctx, now_ms=now_ms)
                opt_lines = []
                for item in plan_clarification["options"]:
                    rec_tag = (" (Khuyên dùng)" if lang == "vi" else " (Recommended)") if item.get("recommended") else ""
                    desc_part = f" — {item['description']}" if item.get("description") else ""
                    opt_lines.append(f"{item['number']}. **{item['label']}{rec_tag}**{desc_part}")
                msg = f"{msg.rstrip()}\n\n**{plan_clarification['question']}**\n" + "\n".join(opt_lines)
        else:
            plan_synthesized = False
            plan_clarification = None
            folded = _rt._fold_ascii(prompt)
            if "repo map" in folded or "cau truc" in folded:
                rmap = build_repo_map(workspace, token_budget=480)
                rows = "\n".join(f"- {e['summary']}" for e in rmap["entries"][:16])
                msg = (
                    f"Cấu trúc dự án `{Path(workspace).name}` ({rmap['fileCount']} tệp, {rmap['estimatedTokens']}/{rmap['tokenBudget']} tokens):\n{rows}"
                    if lang == "vi"
                    else f"Repo map for `{Path(workspace).name}` ({rmap['fileCount']} files, {rmap['estimatedTokens']}/{rmap['tokenBudget']} tokens):\n{rows}"
                )
            else:
                m_sym = re.search(r"""['"`]([A-Za-z_][A-Za-z0-9_]*)['"`]""", prompt) or re.search(r"(?:symbol|ham|function|class|def)\s+([A-Za-z_][A-Za-z0-9_]*)", prompt, re.IGNORECASE)
                sym_name = m_sym.group(1) if m_sym else ""
                lsp_res = _rt.query_lsp(workspace, action="symbols", symbol=sym_name)
                syms = lsp_res["symbols"]
                if syms:
                    session_ctx["lastFile"] = str(Path(workspace) / syms[0]["file"])
                    _rt.save_session_context(session_ctx, now_ms=now_ms)
                    s_lines = "\n".join(f"- `{s['name']}` tại `{s['file']}:{s['line']}` (`{s['signature']}`)" for s in syms[:12])
                    msg = (
                        f"Kết quả tìm symbol trong `{Path(workspace).name}`:\n{s_lines}"
                        if lang == "vi"
                        else f"Symbols found in `{Path(workspace).name}`:\n{s_lines}"
                    )
                else:
                    code_res = search_code(workspace, sym_name or prompt.split()[-1])
                    m_lines = "\n".join(f"- `{m['file']}:{m['line']}`: {m['text']}" for m in code_res["matches"][:12]) or "(no matches)"
                    msg = f"Kết quả tìm kiếm mã trong `{Path(workspace).name}`:\n{m_lines}" if lang == "vi" else f"Code search results in `{Path(workspace).name}`:\n{m_lines}"

        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(
            msg,
            expression="working",
            status="completed",
            run_id=run_id,
            language=lang,
            session_ctx=session_ctx,
            clarification=locals().get("plan_clarification"),
        )
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, "synthesized": bool(locals().get("plan_synthesized", False)), **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

    if kind == "git_task":
        folded = _rt._fold_ascii(prompt)
        workspace, _ = _rt._resolve_conversational_target(prompt, session_ctx, expect_dir=True)
        if Path(workspace).is_file():
            workspace = str(Path(workspace).parent)
        if "diff" in folded:
            subact = "diff"
        elif "log" in folded or "commit" in folded:
            subact = "log"
        elif "branch" in folded or "nhanh" in folded:
            subact = "branch"
        else:
            subact = "status"
        step_id = _rt.record_step_start(run_id, 1, "git_inspect", side_effect=False, target_path=workspace, now_ms=now_ms)
        git_res = desktop_control.execute_git_task(workspace=workspace, subaction=subact)
        _rt.record_step_finish(step_id, status="completed", target_path=workspace, detail=git_res)
        _rt.advance_turn(run_id, now_ms=now_ms)
        body_lines = "\n".join(f"- {ln}" for ln in git_res.get("lines", []))
        msg = (
            f"Kết quả Git (`{subact}`) tại `{Path(workspace).name}` ({git_res['summary']}):\n{body_lines}"
            if lang == "vi"
            else f"Git (`{subact}`) in `{Path(workspace).name}` ({git_res['summary']}):\n{body_lines}"
        )
        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(msg, expression="working", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

    if kind == "file_task":
        sub = intent["subkind"]
        folded = _rt._fold_ascii(prompt)
        last_dir = str(session_ctx.get("lastDirectory") or "")

        if sub == "rollback":
            rb = _rt.agent_file_op({"op": "rollback", "nowMs": now_ms})
            rb_rcpt = str(rb.get("receiptId") or "")
            if rb_rcpt:
                receipts.append(rb_rcpt)
            msg = (
                f"Đã hoàn tác thành công: {rb['summary']}"
                if lang == "vi"
                else f"Rollback completed: {rb['summary']}"
            )
            _rt.finish_run(run_id, status="completed", now_ms=now_ms)
            res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, receipts=receipts, session_ctx=session_ctx)
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {
                "handled": True,
                "intent": kind,
                **res,
                "receiptId": rb_rcpt,
                "restored": str(rb.get("restored") or rb.get("targetPath") or ""),
                "existedBefore": bool(rb.get("existedBefore", False)),
                "userMessageId": u_id,
                "assistantMessageId": a_id,
                "historySaved": saved,
            }

        # Check copy / cut (move / rename) or document format conversion in natural language or command syntax
        m_copy = re.match(
            r"^(?:/agent\s+|/)?(?:(?:hãy|hay|vui\s+lòng|vui\s+long|làm\s+ơn|lam\s+on|giúp\s+tôi|giup\s+toi|giúp\s+mình|giup\s+minh|tôi\s+muốn|toi\s+muon|mình\s+muốn|minh\s+muon|please|can\s+you|could\s+you|help\s+me|i\s+want\s+to)\s+)*(convert|chuyển\s+đổi|chuyen\s+doi|copy|cp|sao\s+chép|sao\s+chep|cut|cắt|cat|move|mv|di\s+chuyển|di\s+chuyen|chuyển|chuyen|đổi\s+tên|doi\s+ten|rename)\s+(?:(?:file|tệp|tep|thư\s+mục|thu\s+muc|folder|directory)\s+)?(.+?)\s*(?:->|=>|\s+to\s+|\s+into\s+|\s+sang\s+|\s+tới\s+|\s+toi\s+|\s+vào\s+|\s+vao\s+|\s+qua\s+|\s+đến\s+|\s+den\s+|\s+thành\s+|\s+thanh\s+)\s*(?:(?:file|tệp|tep|thư\s+mục|thu\s+muc|folder|directory)\s+)?(.+)$",
            prompt.strip(),
            re.IGNORECASE,
        )
        if m_copy:
            verb_raw = re.sub(r"\s+", " ", _rt._fold_ascii(m_copy.group(1))).strip()
            src_raw = m_copy.group(2).strip().strip("'\"`")
            dst_raw = m_copy.group(3).strip().strip("'\"`")
            src_cand = str(resolve_candidate_path(src_raw, last_dir=last_dir))
            dst_cand = str(resolve_candidate_path(dst_raw, last_dir=last_dir))
            src_ext = Path(src_cand).suffix.lower()
            dst_ext = Path(dst_cand).suffix.lower()
            is_doc_convert = bool(
                verb_raw in ("convert", "chuyen doi")
                or (
                    verb_raw == "chuyen"
                    and src_ext != dst_ext
                    and (dst_ext in (".docx", ".pdf", ".xlsx") or src_ext in (".docx", ".pdf", ".xlsx"))
                    and Path(src_cand).is_file()
                )
            )
            if is_doc_convert:
                if is_system_path(src_cand) or is_system_path(dst_cand):
                    return _rt._prompt_for_system_sudo(
                        "edit",
                        dst_cand,
                        prompt,
                        lang,
                        run_id,
                        session_ctx,
                        now_ms,
                        extra_payload={"sourcePath": src_cand},
                        persist_history=persist_history,
                    )
                src_info = code_tools.read_file(src_cand, max_chars=200000)
                if not src_info.get("ok"):
                    raise ToolError("not_found", f"Source file '{src_cand}' could not be read.")
                edited = _rt.agent_file_op({
                    "op": "edit",
                    "targetPath": dst_cand,
                    "content": str(src_info.get("text") or ""),
                    "mode": "write",
                    "lastDirectory": last_dir,
                    "nowMs": now_ms,
                })
                conv_meta = convert_or_create_document(src_cand, dst_cand)
                cv_rcpt = str(edited.get("receiptId") or "")
                if cv_rcpt:
                    receipts.append(cv_rcpt)
                session_ctx["lastFile"] = edited["targetPath"]
                session_ctx["lastDirectory"] = str(Path(edited["targetPath"]).parent)
                _rt.save_session_context(session_ctx, now_ms=now_ms)
                msg = (
                    f"Đã chuyển đổi `{Path(src_cand).name}` sang `{Path(dst_cand).name}` (`{edited['targetPath']}`, {conv_meta.get('bytes', 0)} bytes)."
                    if lang == "vi"
                    else f"Converted `{Path(src_cand).name}` to `{Path(dst_cand).name}` (`{edited['targetPath']}`, {conv_meta.get('bytes', 0)} bytes)."
                )
                _rt.finish_run(run_id, status="completed", now_ms=now_ms)
                res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, receipts=receipts, session_ctx=session_ctx)
                u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
                return {
                    "handled": True,
                    "intent": kind,
                    **res,
                    "receiptId": cv_rcpt,
                    "convertedDocument": conv_meta,
                    "addedLines": int(edited.get("addedLines") or 0),
                    "removedLines": int(edited.get("removedLines") or 0),
                    "diffPreview": str(edited.get("diffPreview") or ""),
                    "userMessageId": u_id,
                    "assistantMessageId": a_id,
                    "historySaved": saved,
                }
            op_kind = "copy" if verb_raw in ("copy", "cp", "sao chep") else "cut"
            if is_system_path(src_cand) or is_system_path(dst_cand):
                return _rt._prompt_for_system_sudo(
                    op_kind,
                    src_cand,
                    prompt,
                    lang,
                    run_id,
                    session_ctx,
                    now_ms,
                    extra_payload={"destPath": dst_cand},
                    persist_history=persist_history,
                )
            moved = _rt.agent_file_op({"op": op_kind, "targetPath": src_cand, "destPath": dst_cand, "lastDirectory": last_dir, "nowMs": now_ms})
            mv_rcpt = str(moved.get("receiptId") or "")
            if mv_rcpt:
                receipts.append(mv_rcpt)
            msg = f"{moved['summary']}\n" + "\n".join(moved["lines"])
            _rt.finish_run(run_id, status="completed", now_ms=now_ms)
            res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, receipts=receipts, session_ctx=session_ctx)
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {
                "handled": True,
                "intent": kind,
                **res,
                "receiptId": mv_rcpt,
                "addedLines": int(moved.get("addedLines") or 0),
                "removedLines": int(moved.get("removedLines") or 0),
                "diffPreview": str(moved.get("diffPreview") or ""),
                "userMessageId": u_id,
                "assistantMessageId": a_id,
                "historySaved": saved,
            }

        is_list_query = bool(re.search(
            r"\b(?:thu muc|folder|directory|liet ke|list|ls|dir|tree|show files|show all|show folders|xem tat ca|xem het|danh sach)\b",
            folded,
        ))
        expect_dir = is_list_query and not any(k in folded for k in ("doc tep", "doc file", "read file", "sua tep", "sua file", "edit file", "xoa tep", "xoa file", "delete file"))
        target, ambiguous_candidates = _rt._resolve_conversational_target(prompt, session_ctx, expect_dir=expect_dir)
        if not target and attached_info["files"]:
            target = attached_info["files"][0]["path"]

        # Ambiguity clarification gate
        if ambiguous_candidates:
            names = ", ".join(f"`{Path(c).name}`" for c in ambiguous_candidates[:6])
            msg = (
                f"Có nhiều tệp phù hợp trong ngữ cảnh vừa rồi ({names}). Bạn muốn mình thao tác trên tệp nào?"
                if lang == "vi"
                else f"Multiple files match your reference ({names}). Which one would you like me to use?"
            )
            clar_opts = [
                {
                    "label": Path(c).name,
                    "description": str(Path(c).parent),
                    "value": Path(c).name,
                    "targetPath": str(c),
                    "recommended": idx == 0,
                }
                for idx, c in enumerate(ambiguous_candidates[:3])
            ]
            clar_payload = _rt._build_clarification_payload(
                question=(
                    "Có nhiều tệp phù hợp trong ngữ cảnh vừa rồi. Bạn muốn thao tác trên tệp nào?"
                    if lang == "vi"
                    else "Multiple files match your reference. Which file would you like me to use?"
                ),
                options=clar_opts,
                original_prompt=prompt,
                language=lang,
                kind="file_ambiguity",
                custom_placeholder=(
                    "Nhập tên tệp khác hoặc yêu cầu cụ thể..."
                    if lang == "vi"
                    else "Enter another filename or custom instruction..."
                ),
            )
            session_ctx["pendingClarification"] = {
                "kind": "file_ambiguity",
                "originalPrompt": prompt,
                "candidates": ambiguous_candidates[:6],
                "options": clar_payload["options"],
            }
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            _rt.finish_run(run_id, status="awaiting_confirmation", now_ms=now_ms)
            res = _rt._format_reply(
                msg,
                expression="thinking",
                status="awaiting_clarification",
                run_id=run_id,
                language=lang,
                session_ctx=session_ctx,
                clarification=clar_payload,
            )
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

        # Check if delete is requested
        if re.search(r"\b(?:xoa tep|xoa file|delete file|remove file|rm )\b", folded) or re.match(r"^(?:/agent\s+|/)?(?:delete|rm|xoa)\b", folded):
            if not target:
                raise ToolError("invalid_path", "Specify which file you want to delete.")
            resolved_del = str(resolve_candidate_path(target, last_dir=last_dir))
            if is_forbidden_path(target) or is_forbidden_path(resolved_del):
                raise AgentPermissionError("forbidden_path", f"Deletion of forbidden path '{resolved_del}' is permanently blocked.")
            if is_system_path(resolved_del):
                return _rt._prompt_for_system_sudo("delete", resolved_del, prompt, lang, run_id, session_ctx, now_ms, persist_history=persist_history)
            _rt.agent_file_op({"op": "delete", "targetPath": resolved_del, "confirmStep": 0, "lastDirectory": last_dir, "nowMs": now_ms})
            del_cid = _rt._issue_confirm_id("conf")
            session_ctx["pendingDeletePath"] = resolved_del
            session_ctx["pendingDeleteConfirmId"] = del_cid
            session_ctx["pendingConfirmId"] = del_cid
            _rt.save_session_context(session_ctx, now_ms=now_ms)
            msg = (
                f"Xác nhận xoá tệp `{Path(resolved_del).name}` (`{resolved_del}`)? "
                "Hãy trả lời 'đồng ý' để xoá hoặc 'huỷ' để giữ lại tệp."
                if lang == "vi"
                else f"Confirm deleting `{Path(resolved_del).name}` (`{resolved_del}`)? "
                     "Reply 'yes' to confirm deletion or 'cancel' to keep the file."
            )
            _rt.finish_run(run_id, status="awaiting_confirmation", now_ms=now_ms)
            res = _rt._format_reply(msg, expression="alert", status="awaiting_confirmation", run_id=run_id, language=lang, requires_confirmation=True, confirm_id=del_cid, session_ctx=session_ctx)
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

        # Check if shell command execution (`run`) is requested in natural language or command syntax
        m_run = re.match(
            r"^(?:/agent\s+|/)?(?:(?:hãy|hay|vui\s+lòng|vui\s+long|làm\s+ơn|lam\s+on|giúp\s+tôi|giup\s+toi|giúp\s+mình|giup\s+minh|tôi\s+muốn|toi\s+muon|mình\s+muốn|minh\s+muon|please|can\s+you|could\s+you|help\s+me|i\s+want\s+to)\s+)*(?:run(?:\s+command|\s+script)?|exec|execute(?:\s+command)?|chay\s+lenh|chay\s+script|chay\s+file|thuc\s+thi(?:\s+lenh)?|chạy\s+lệnh|chạy\s+script|chạy\s+file|thực\s+thi(?:\s+lệnh)?)\s*:?\s+([\s\S]+)$",
            prompt.strip(),
            re.IGNORECASE,
        )
        if m_run:
            cmd_str = m_run.group(1).strip()
            import sandbox_runner as _sr_run
            blocked_run = _sr_run.check_dangerous_command(cmd_str)
            if blocked_run:
                raise ToolError("dangerous_command_blocked", f"Blocked dangerous command ({blocked_run}).")
            work_dir = session_ctx.get("lastDirectory") or str(Path.home())
            first_tok = cmd_str.split()[0] if cmd_str.split() else ""
            if first_tok and is_forbidden_path(first_tok):
                raise AgentPermissionError("forbidden_path", f"Access to forbidden path '{first_tok}' is permanently blocked.")
            if first_tok.startswith("/") and is_system_path(first_tok):
                return _rt._prompt_for_system_sudo(
                    "run",
                    first_tok,
                    prompt,
                    lang,
                    run_id,
                    session_ctx,
                    now_ms,
                    extra_payload={"content": cmd_str},
                    persist_history=persist_history,
                )
            perm = _rt.check_permission("shell_run", target_path=work_dir, explicit_prompt_target=True, now_ms=now_ms)
            if not perm["allowed"]:
                if perm.get("requiresSudo"):
                    return _rt._prompt_for_system_sudo("run", work_dir, prompt, lang, run_id, session_ctx, now_ms, extra_payload={"content": cmd_str}, persist_history=persist_history)
                conf = create_pending_confirmation("grant_directory", work_dir, f"Run command in {work_dir}", {"levels": ["read", "write", "execute"], "originalPrompt": prompt}, now_ms)
                session_ctx["pendingConfirmId"] = str(conf.get("confirmId") or "")
                _rt.save_session_context(session_ctx, now_ms=now_ms)
                _rt.finish_run(run_id, status="awaiting_confirmation", now_ms=now_ms)
                msg = f"Cần cấp quyền thực thi trong `{work_dir}` để chạy lệnh. Trả lời 'đồng ý' hoặc 'huỷ'." if lang == "vi" else f"Execution permission in `{work_dir}` is required. Reply 'yes' or 'cancel'."
                res = _rt._format_reply(msg, expression="thinking", status="awaiting_confirmation", run_id=run_id, language=lang, requires_confirmation=True, confirm_id=conf["confirmId"], session_ctx=session_ctx)
                u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
                return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}
            ran = _rt.agent_file_op({"op": "run", "targetPath": cmd_str, "content": cmd_str, "lastDirectory": last_dir, "nowMs": now_ms})
            out_text = "\n".join(ran["lines"])
            msg = f"{ran['summary']}\n{out_text}"
            _rt.finish_run(run_id, status="completed" if ran["status"] == "completed" else "failed", now_ms=now_ms)
            res = _rt._format_reply(msg, expression="working" if ran["status"] == "completed" else "sad", status=ran["status"], run_id=run_id, language=lang, session_ctx=session_ctx)
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

        # Check if edit / write / append is requested
        m_colon_edit = re.search(r"(?:sửa|sua|ghi|thêm|them|viết|viet|tạo|tao|edit|write|append|create)[^:]*:+\s*([\s\S]+)$", prompt, re.IGNORECASE)
        is_slash_edit = bool(
            re.match(
                r"^(?:/agent\s+|/)?(?:(?:hay|vui long|lam on|please|can you|let'?s)\s+)?(?:chinh\s+sua|sua|edit|write|append|create)\b",
                folded,
            )
        )
        is_edit_intent = (
            bool(m_colon_edit)
            or is_slash_edit
            or bool(
                re.search(
                    r"\b(?:chinh\s+sua|sua|edit|tao|create)\b.*(?:~/|/|\.\.?/|\b[a-z0-9_.\-]+\.(?:txt|md|py|qml|js|cjs|mjs|ts|tsx|jsx|json|rs|toml|sh|bash|zsh|fish|yaml|yml|html|css|scss|vue|svelte|c|cpp|cc|h|hpp|go|java|kt|rb|php|lua|sql|xml|csv|tsv|env|nix|log|conf|cfg|ini|service|pdf|docx)\b)",
                    folded,
                )
            )
            or any(
                k in folded
                for k in (
                    "sua tep", "sua file", "chinh sua tep", "chinh sua file",
                    "sua code", "chinh sua code", "mo trinh sua", "de sua", "ghi them",
                    "them dong", "tao tep", "tao file", "edit file", "edit code",
                    "edit this", "edit that", "open in editor", "open editor",
                    "append to", "write to",
                )
            )
        )

        has_read_and_edit = any(k in folded for k in ("doc ", "tom tat", "read ", "summarize")) and is_edit_intent
        summary_part = ""
        if has_read_and_edit and target and Path(target).expanduser().is_file():
            read_step = _rt.record_step_start(run_id, 1, "file_inspect", side_effect=False, target_path=target, now_ms=now_ms)
            read_out = _rt.agent_file_op({"op": "access", "targetPath": target, "lastDirectory": last_dir, "nowMs": now_ms})
            _rt.record_step_finish(read_step, status="completed", target_path=read_out["targetPath"], detail=read_out)
            _rt.advance_turn(run_id, now_ms=now_ms)
            session_ctx["lastFile"] = read_out["targetPath"]
            session_ctx["lastDirectory"] = str(Path(read_out["targetPath"]).parent)
            preview_lines = "; ".join(read_out["lines"][:6])
            summary_part = (
                f"Tóm tắt `{Path(read_out['targetPath']).name}`: {preview_lines}\n"
                if lang == "vi"
                else f"Summary of `{Path(read_out['targetPath']).name}`: {preview_lines}\n"
            )

        if is_edit_intent:
            if not target:
                raise ToolError("invalid_path", "Specify the target file to edit or create.")
            resolved_target = str(resolve_candidate_path(target, last_dir=last_dir))
            content_to_write = m_colon_edit.group(1).strip() if m_colon_edit else ""
            if " — " in content_to_write:
                content_to_write = content_to_write.split(" — ", 1)[0].strip()
            has_explicit_content = bool(content_to_write)
            if not content_to_write:
                m_quote = re.search(r"""['"`]([^'"`]+)['"`]\s*$""", prompt)
                if m_quote:
                    cand_quote = m_quote.group(1).strip()
                    if cand_quote and cand_quote != target and Path(cand_quote).name != Path(resolved_target).name:
                        content_to_write = cand_quote
                        has_explicit_content = True
            mode = "append" if any(k in folded for k in ("them", "append", "cuoi tep")) and Path(resolved_target).exists() else "write"

            perm = _rt.check_permission("file_write", target_path=resolved_target, explicit_prompt_target=True, now_ms=now_ms)
            if not perm["allowed"]:
                if perm.get("requiresSudo"):
                    return _rt._prompt_for_system_sudo(
                        "edit" if has_explicit_content else "open_editor",
                        resolved_target,
                        prompt,
                        lang,
                        run_id,
                        session_ctx,
                        now_ms,
                        extra_payload={"content": content_to_write, "mode": mode},
                        persist_history=persist_history,
                    )
                if perm["requiresConfirmation"]:
                    parent_dir = str(Path(resolved_target).parent)
                    conf = create_pending_confirmation(
                        "grant_directory",
                        parent_dir,
                        f"Write to {resolved_target}",
                        {"levels": ["read", "write", "execute"], "originalPrompt": prompt},
                        now_ms=now_ms,
                    )
                    session_ctx["pendingConfirmId"] = str(conf.get("confirmId") or "")
                    _rt.save_session_context(session_ctx, now_ms=now_ms)
                    _rt.finish_run(run_id, status="awaiting_confirmation", now_ms=now_ms)
                    msg = (
                        f"Thư mục `{parent_dir}` đã bị thu hồi quyền ghi. Bạn có đồng ý cấp lại quyền cho `{parent_dir}` không? (Trả lời 'đồng ý' hoặc 'huỷ')"
                        if lang == "vi"
                        else f"Directory `{parent_dir}` had write access revoked. Do you grant write permission for `{parent_dir}`? (Reply 'yes' or 'cancel')"
                    )
                    res = _rt._format_reply(msg, expression="thinking", status="awaiting_confirmation", run_id=run_id, language=lang, requires_confirmation=True, confirm_id=conf["confirmId"], session_ctx=session_ctx)
                    u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
                    return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

            existed_before = Path(resolved_target).exists()
            has_cross_comp_keyword = bool(
                not has_explicit_content
                and "—" not in prompt
                and re.search(r"\b(?:anh huong|affect|impact|cac thanh phan khac|other components|other modules)\b", folded)
            )
            impacted_siblings = (
                _rt._detect_cross_component_impact(resolved_target, content_to_write if has_explicit_content else "")
                if existed_before
                and "—" not in prompt
                and not options.get("confirmCrossComponent")
                and (
                    (has_explicit_content and mode == "write")
                    or re.search(
                        r"\b(?:refactor|rename|doi ten|xoa ham|remove function|thay doi chu ky|change signature)\b",
                        folded,
                    )
                )
                else []
            )
            if has_cross_comp_keyword or impacted_siblings:
                if impacted_siblings and not has_cross_comp_keyword:
                    target_name = Path(resolved_target).name
                    sib_summary = ", ".join(
                        f"`{item['file']}` ({', '.join(item['symbols'])})" for item in impacted_siblings
                    )
                    if lang == "vi":
                        opt1 = f"1. Chỉ sửa gọn trong `{target_name}` và giữ nguyên chữ ký hàm/thành phần đang dùng ở {sib_summary} (Khuyên dùng)"
                        opt2 = f"2. Vẫn cập nhật `{target_name}` theo yêu cầu và đồng bộ thêm các tệp liên quan ({sib_summary})"
                        opt3 = f"3. Mở `{target_name}` trong Editor để tự kiểm tra trước khi sửa"
                        msg = (
                            f"💡 **Kiểm tra phạm vi chỉnh sửa (`{target_name}`):** Phát hiện các tệp cùng thư mục có tham chiếu trực tiếp đến thành phần trong `{target_name}`: {sib_summary}.\n\n"
                            f"Theo quy tắc **Surgical Changes**, tôi tạm dừng để tránh làm gãy các thành phần khác ngoài mục tiêu được giao. Bạn muốn xử lý theo hướng nào?\n"
                            f"- {opt1}\n- {opt2}\n- {opt3}\n\n"
                            f"*(Chọn 1 phương án bên dưới hoặc nhập yêu cầu tuỳ chỉnh)*"
                        )
                    else:
                        opt1 = f"1. Edit strictly inside `{target_name}` while preserving public signatures used by {sib_summary} (Recommended)"
                        opt2 = f"2. Apply the change to `{target_name}` and coordinate updates across {sib_summary}"
                        opt3 = f"3. Open `{target_name}` in the Editor to inspect before modifying"
                        msg = (
                            f"💡 **Surgical Scope Check (`{target_name}`):** Detected sibling files referencing symbols in `{target_name}`: {sib_summary}.\n\n"
                            f"To avoid unintended cross-component breakage, how would you like to proceed?\n"
                            f"- {opt1}\n- {opt2}\n- {opt3}\n\n"
                            f"*(Select an option below or type your custom instruction)*"
                        )
                    clar_payload = {
                        "type": "cross_component_clarification",
                        "originalPrompt": prompt,
                        "targetPath": resolved_target,
                        "impactedFiles": impacted_siblings,
                        "question": (
                            "Chọn phương án giới hạn phạm vi chỉnh sửa hoặc nhập hướng dẫn riêng:"
                            if lang == "vi"
                            else "Choose how to scope this edit or type a custom instruction:"
                        ),
                        "allowCustomInput": True,
                        "customPlaceholder": (
                            "Nhập phạm vi hoặc file được phép sửa thêm..."
                            if lang == "vi"
                            else "Type allowed scope or additional files..."
                        ),
                        "options": [
                            {"id": "opt_1", "label": opt1, "value": opt1, "recommended": True},
                            {"id": "opt_2", "label": opt2, "value": opt2, "recommended": False},
                            {"id": "opt_3", "label": opt3, "value": opt3, "recommended": False},
                        ],
                    }
                else:
                    msg, clar_payload = _rt._generate_task_clarification(prompt, lang, session_ctx)
                session_ctx["pendingClarification"] = clar_payload
                _rt.save_session_context(session_ctx, now_ms=now_ms)
                _rt.finish_run(run_id, status="awaiting_clarification", now_ms=now_ms)
                res = _rt._format_reply(
                    msg,
                    expression="thinking",
                    status="awaiting_clarification",
                    run_id=run_id,
                    language=lang,
                    session_ctx=session_ctx,
                    clarification=clar_payload,
                )
                u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
                return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

            prev_trimmed = (
                (
                    str(code_tools.read_file(resolved_target, max_chars=200000).get("text") or "").strip()
                    if Path(resolved_target).suffix.lower() in (".docx", ".pdf", ".xlsx")
                    else Path(resolved_target).read_text(encoding="utf-8", errors="replace").strip()
                )
                if existed_before and Path(resolved_target).is_file()
                else None
            )
            was_syntax_valid = (
                _rt._check_file_syntax_valid(Path(resolved_target))[0]
                if has_explicit_content and existed_before and Path(resolved_target).is_file()
                else False
            )
            step_id = _rt.record_step_start(
                run_id,
                2 if summary_part else 1,
                "file_mutate" if has_explicit_content else "file_open_editor",
                side_effect=bool(has_explicit_content or not existed_before),
                target_path=resolved_target,
                now_ms=now_ms,
            )
            if has_explicit_content:
                edited = _rt.agent_file_op({
                    "op": "edit",
                    "targetPath": resolved_target,
                    "content": content_to_write,
                    "mode": mode,
                    "lastDirectory": last_dir,
                    "nowMs": now_ms,
                })
            else:
                edited = _rt.agent_file_op({
                    "op": "open_editor",
                    "targetPath": resolved_target,
                    "lastDirectory": last_dir,
                    "nowMs": now_ms,
                })
            m_rcpt = re.search(r"(rcpt_[0-9a-f]{16})", edited["summary"])
            rcpt_id = str(edited.get("receiptId") or (m_rcpt.group(1) if m_rcpt else ""))
            added_lines = int(edited.get("addedLines") or 0)
            removed_lines = int(edited.get("removedLines") or 0)
            reverted_noop = False
            reverted_syntax = ""
            is_noop_edit = bool(
                has_explicit_content
                and existed_before
                and mode == "write"
                and ((added_lines == 0 and removed_lines == 0) or (prev_trimmed is not None and prev_trimmed == content_to_write.strip()))
            )
            if is_noop_edit and rcpt_id:
                try:
                    rollback_file_receipt(rcpt_id)
                    reverted_noop = True
                    rcpt_id = ""
                    added_lines = 0
                    removed_lines = 0
                except Exception:
                    pass
            elif has_explicit_content and existed_before and was_syntax_valid and rcpt_id:
                syntax_ok, syntax_err = _rt._check_file_syntax_valid(Path(edited["targetPath"]))
                if not syntax_ok and syntax_err:
                    try:
                        rollback_file_receipt(rcpt_id)
                        reverted_syntax = syntax_err
                        rcpt_id = ""
                        added_lines = 0
                        removed_lines = 0
                    except Exception:
                        pass
            if rcpt_id:
                receipts.append(rcpt_id)
            _rt.record_step_finish(step_id, status="completed", target_path=edited["targetPath"], receipt_id=rcpt_id, detail=edited)
            _rt.advance_turn(run_id, now_ms=now_ms)

            session_ctx["lastFile"] = edited["targetPath"]
            session_ctx["lastDirectory"] = str(Path(edited["targetPath"]).parent)
            _rt.save_session_context(session_ctx, now_ms=now_ms)

            target_name = Path(edited["targetPath"]).name
            popup_meta = edited.get("editorPopup") or {}
            line_cnt = int(popup_meta.get("lineCount") or 0)
            byte_sz = int(popup_meta.get("byteSize") or 0)
            ed_cmd = str(edited.get("editorCommand") or "xdg-open")

            if not has_explicit_content:
                if edited.get("editorMode") == "external":
                    msg = summary_part + (
                        f"Tệp `{target_name}` có kích thước lớn ({line_cnt} dòng, {byte_sz} bytes) nên đã được mở bằng trình Editor mặc định của máy (`{ed_cmd}`)."
                        if lang == "vi"
                        else f"File `{target_name}` is large ({line_cnt} lines, {byte_sz} bytes); opened in your system's default editor (`{ed_cmd}`)."
                    )
                else:
                    msg = summary_part + (
                        f"Đã mở `{target_name}` ({line_cnt} dòng, {byte_sz} bytes) trong Editor Popup (+50% kích thước)."
                        if lang == "vi"
                        else f"Opened `{target_name}` ({line_cnt} lines, {byte_sz} bytes) in the inline Editor Popup (+50% expanded view)."
                    )
            elif reverted_noop:
                msg = summary_part + (
                    f"Thay đổi trên `{target_name}` không tạo ra khác biệt thực tế (0 dòng thay đổi) nên đã tự động hoàn tác/dọn sạch để giữ mã nguồn gọn gàng."
                    if lang == "vi"
                    else f"Edit on `{target_name}` produced no effective diff (0 lines changed) and was automatically reverted/cleaned up."
                )
            elif reverted_syntax:
                msg = summary_part + (
                    f"Thay đổi trên `{target_name}` gây lỗi cú pháp (`{reverted_syntax}`) nên đã tự động hoàn tác/khôi phục bản gốc sạch sẽ."
                    if lang == "vi"
                    else f"Edit on `{target_name}` introduced a syntax error (`{reverted_syntax}`) and was automatically reverted to keep the file clean."
                )
            else:
                ext_note_vi = f" Đồng thời đã mở bằng trình Editor mặc định (`{ed_cmd}`) vì tệp lớn." if edited.get("editorMode") == "external" else ""
                ext_note_en = f" Also opened in the system default editor (`{ed_cmd}`) because the file is large." if edited.get("editorMode") == "external" else ""
                msg = summary_part + (
                    f"Đã cập nhật `{target_name}` và kiểm tra đọc lại thành công ({edited['summary']}).{ext_note_vi}"
                    if lang == "vi"
                    else f"Updated `{target_name}` and verified readback ({edited['summary']}).{ext_note_en}"
                )
            _rt.finish_run(run_id, status="completed", now_ms=now_ms)
            res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, receipts=receipts, session_ctx=session_ctx)
            u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
            return {
                "handled": True,
                "intent": kind,
                **res,
                "receiptId": rcpt_id,
                "addedLines": added_lines,
                "removedLines": removed_lines,
                "diffPreview": str(edited.get("diffPreview") or ""),
                "editorMode": edited.get("editorMode", ""),
                "isLargeFile": bool(edited.get("isLargeFile", False)),
                "openedExternalEditor": bool(edited.get("openedExternalEditor", False)),
                "editorCommand": ed_cmd if edited.get("editorMode") == "external" else "",
                "editorPopup": popup_meta,
                "userMessageId": u_id,
                "assistantMessageId": a_id,
                "historySaved": saved,
            }

        # Default file/directory inspect, search & full listing
        is_find_query = bool(
            re.search(
                r"\b(?:tim\s+file|tim\s+tep|tim\s+kiem|tim\s+giup|tim\s+cho|tim\s+thu\s+muc|kiem\s+file|kiem\s+tep|kiem\s+thu\s+muc|kiem\s+giup|nam\s+o\s+dau|o\s+dau|find\b|locate\b|where\s+is\b|search\s+for\b|search\s+file\b|look\s+for\b)\b",
                folded,
            )
        )
        raw_target_arg = str(target or "").strip()
        if not target:
            target = session_ctx.get("lastDirectory") or str(Path.home())
        resolved_target = str(resolve_candidate_path(target, last_dir=last_dir))
        search_matches: list[Path] = []
        search_step_id = None
        query_name = Path(raw_target_arg).name if raw_target_arg else ""
        if (is_find_query or not Path(resolved_target).exists()) and query_name and Path(resolved_target) != Path.home().resolve():
            search_step_id = (
                _rt.record_step_start(run_id, 1, "file_search", side_effect=False, target_path=query_name, now_ms=now_ms)
                if is_find_query
                else None
            )
            search_matches = search_files_in_home(query_name, last_dir=last_dir, max_results=25)
            if search_step_id is not None:
                _rt.record_step_finish(
                    search_step_id,
                    status="completed",
                    target_path=query_name,
                    detail={"count": len(search_matches), "matches": [str(m) for m in search_matches[:10]]},
                )
            if search_matches:
                resolved_target = str(search_matches[0])
            elif is_find_query and not Path(resolved_target).exists():
                _rt.advance_turn(run_id, now_ms=now_ms)
                _rt.finish_run(run_id, status="completed", now_ms=now_ms)
                msg = (
                    f"Không tìm thấy tệp hoặc thư mục nào khớp với `{query_name}` trong `{Path.home()}`."
                    if lang == "vi"
                    else f"Could not find any file or folder matching `{query_name}` in `{Path.home()}`."
                )
                res = _rt._format_reply(msg, expression="thinking", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
                u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
                return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}

        perm = _rt.check_permission("file_read", target_path=resolved_target, explicit_prompt_target=True, now_ms=now_ms)
        if not perm["allowed"]:
            if perm.get("requiresSudo"):
                return _rt._prompt_for_system_sudo(
                    "access",
                    resolved_target,
                    prompt,
                    lang,
                    run_id,
                    session_ctx,
                    now_ms,
                    persist_history=persist_history,
                )
            if perm.get("requiresConfirmation"):
                target_dir = resolved_target if Path(resolved_target).is_dir() else str(Path(resolved_target).parent)
                conf = create_pending_confirmation(
                    "grant_directory",
                    target_dir,
                    f"Read {resolved_target}",
                    {"levels": ["read", "write", "execute"], "originalPrompt": prompt},
                    now_ms=now_ms,
                )
                session_ctx["pendingConfirmId"] = str(conf.get("confirmId") or "")
                _rt.save_session_context(session_ctx, now_ms=now_ms)
                _rt.finish_run(run_id, status="awaiting_confirmation", now_ms=now_ms)
                msg = (
                    f"Thư mục `{target_dir}` đã bị thu hồi quyền. Bạn có đồng ý cấp lại quyền cho `{target_dir}` không? (Trả lời 'đồng ý' hoặc 'huỷ')"
                    if lang == "vi"
                    else f"Directory `{target_dir}` had access revoked. Do you grant permission for `{target_dir}`? (Reply 'yes' or 'cancel')"
                )
                res = _rt._format_reply(msg, expression="thinking", status="awaiting_confirmation", run_id=run_id, language=lang, requires_confirmation=True, confirm_id=conf["confirmId"], session_ctx=session_ctx)
                u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
                return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}
            raise AgentPermissionError(perm["reason"], f"Read access to '{resolved_target}' is not permitted ({perm['reason']}).")

        include_hidden = _rt._wants_all_or_hidden(prompt)
        step_id = _rt.record_step_start(run_id, 2 if search_step_id is not None else 1, "file_inspect", side_effect=False, target_path=resolved_target, now_ms=now_ms)
        resolved_p_cand = Path(resolved_target)
        if resolved_p_cand.is_file() and resolved_p_cand.suffix.lower() in (".pdf", ".docx", ".xlsx", ".pptx", ".odt", ".epub"):
            doc_info = code_tools.read_file(resolved_p_cand, max_chars=4800)
            extracted_doc = str(doc_info.get("text") or "")
            doc_lines = [ln for ln in extracted_doc.splitlines() if ln.strip()][:40]
            extra_summary = ""
            if resolved_p_cand.suffix.lower() == ".xlsx":
                sheet_cnt = len(doc_info.get("sheets") or [])
                form_cnt = len(doc_info.get("formulas") or [])
                err_cnt = len(doc_info.get("formulaErrors") or [])
                extra_summary = f", {sheet_cnt} sheet(s), {form_cnt} formula(s), {err_cnt} formula error(s)"
            inspected = {
                "targetPath": str(resolved_p_cand),
                "summary": f"Extracted structured Markdown from {resolved_p_cand.name} ({len(extracted_doc)} chars{extra_summary})",
                "lines": doc_lines or [f"(empty document: {resolved_p_cand.name})"],
                "tables": doc_info.get("tables") or [],
                "markdownTables": doc_info.get("markdownTables") or [],
                "sheets": doc_info.get("sheets") or [],
                "formulas": doc_info.get("formulas") or [],
                "formulaErrors": doc_info.get("formulaErrors") or [],
            }
        else:
            inspected = _rt.agent_file_op({
                "op": "access",
                "targetPath": resolved_target,
                "includeHidden": include_hidden,
                "lastDirectory": last_dir,
                "pageSize": 500,
                "nowMs": now_ms,
            })
        _rt.record_step_finish(step_id, status="completed", target_path=inspected["targetPath"], detail=inspected)
        _rt.advance_turn(run_id, now_ms=now_ms)

        resolved_p = Path(inspected["targetPath"])
        if resolved_p.is_dir():
            session_ctx["lastDirectory"] = str(resolved_p)
            files_in_dir = [
                str(p.resolve(strict=False)) for p in sorted(resolved_p.iterdir(), key=lambda x: x.name.lower())
                if p.is_file()
            ][:20]
            session_ctx["recentCandidates"] = [str(m) for m in search_matches[:20]] if search_matches else files_in_dir
            if len(files_in_dir) == 1:
                session_ctx["lastFile"] = files_in_dir[0]
        else:
            session_ctx["lastFile"] = str(resolved_p)
            session_ctx["lastDirectory"] = str(resolved_p.parent)
            session_ctx["recentCandidates"] = [str(m) for m in search_matches[:20]] if search_matches else [str(resolved_p)]
        _rt.save_session_context(session_ctx, now_ms=now_ms)

        # Complete listing: include ALL lines returned by tool_store (no [:10] slicing!)
        lines_to_show = inspected["lines"][:25] if (is_find_query and len(inspected["lines"]) > 25) else inspected["lines"]
        body_lines = "\n".join(f"- {ln}" for ln in lines_to_show)
        display_name = resolved_p.name or str(resolved_p)
        found_prefix = ""
        if is_find_query and search_matches:
            found_list = "\n".join(f"- `{m}`" for m in search_matches)
            found_prefix = (
                f"Đã tìm thấy **{len(search_matches)}** kết quả cho `{query_name or display_name}`:\n{found_list}\n\n"
                if lang == "vi"
                else f"Found **{len(search_matches)}** matching path(s) for `{query_name or display_name}`:\n{found_list}\n\n"
            )
        msg = found_prefix + (
            f"Đã đọc `{display_name}` (`{resolved_p}` — {inspected['summary']}):\n{body_lines}"
            if lang == "vi"
            else f"Inspected `{display_name}` (`{resolved_p}` — {inspected['summary']}):\n{body_lines}"
        )
        _rt.finish_run(run_id, status="completed", now_ms=now_ms)
        res = _rt._format_reply(msg, expression="happy", status="completed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}


    return None

def dispatch_turn(_rt, ctx: TurnContext) -> dict | None:
    """Dispatch an agent turn through pre-run fast paths and tracked domain handlers."""
    pre = handle_pre_run_turn(_rt, ctx)
    if pre is not None:
        return pre

    ctrl = handle_control_turn(_rt, ctx)
    if ctrl is not None:
        return ctrl

    options = ctx.options
    session_ctx = ctx.session_ctx
    now_ms = ctx.now_ms
    lang = ctx.lang
    kind = ctx.kind
    prompt = ctx.prompt
    persist_history = ctx.persist_history

    run_source = str(options.get("runSource") or "interactive")
    max_turns = int(session_ctx.get("customMaxTurns") or (10 if run_source == "rule" else 30))
    max_dur = int(session_ctx.get("customMaxDurationSec") or (180 if run_source == "rule" else 600))
    run = start_run(prompt, source=run_source, language=lang, max_turns=max_turns, max_duration_sec=max_dur, now_ms=now_ms)
    ctx.run_id = run["runId"]
    run_id = ctx.run_id

    try:
        for handler in (
            handle_governance_turn,
            handle_knowledge_turn,
            handle_desktop_turn,
            handle_workspace_turn,
        ):
            out = handler(_rt, ctx)
            if out is not None:
                return out
        return None
    except (
        ToolError,
        AgentPermissionError,
        ScreenContextError,
        CodeToolError,
        RuleStoreError,
        RunStoreError,
        McpError,
        RagStoreError,
        SkillError,
        DesktopControlError,
        ProfileError,
    ) as exc:
        err_code = getattr(exc, "code", "agent_error")
        err_msg = str(exc)
        advance_turn(run_id, error_signature=f"{err_code}:{err_msg}", now_ms=now_ms)
        finish_run(run_id, status="failed", now_ms=now_ms)
        msg = (
            f"Không thể thực hiện thao tác (`{err_code}`): {err_msg}"
            if lang == "vi"
            else f"Could not complete action (`{err_code}`): {err_msg}"
        )
        res = _rt._format_reply(msg, expression="sad", status="failed", run_id=run_id, language=lang, session_ctx=session_ctx)
        u_id, a_id, saved = _rt._persist_turn_to_history(prompt, res["text"]) if persist_history else (0, 0, False)
        return {"handled": True, "intent": kind, "errorCode": err_code, **res, "userMessageId": u_id, "assistantMessageId": a_id, "historySaved": saved}
