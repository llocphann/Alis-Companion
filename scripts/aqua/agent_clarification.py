"""Task clarification builders and reply envelope formatting for Alis-Companion."""
from __future__ import annotations

from pathlib import Path
import re
import sys
import time

from agent_intent import _fold_ascii


def _resolve_rt(rt_mod=None):
    if rt_mod is not None:
        return rt_mod
    return sys.modules.get("agent_runtime")


def _build_clarification_payload(
    question: str,
    options: list,
    original_prompt: str = "",
    language: str = "vi",
    kind: str = "general",
    custom_placeholder: str = "",
) -> dict:
    """Normalize a Codex / Antigravity / Claude Desktop style clarification prompt with 1-3 selectable ideas + custom input."""
    normalized: list[dict] = []
    has_recommended = False
    for idx, raw_opt in enumerate((options or [])[:3]):
        if isinstance(raw_opt, dict):
            label = str(raw_opt.get("label") or raw_opt.get("title") or raw_opt.get("value") or "").strip()
            desc = str(raw_opt.get("description") or raw_opt.get("subtitle") or "").strip()
            val = str(raw_opt.get("value") or label).strip()
            rec = bool(raw_opt.get("recommended", False))
            target_path = str(raw_opt.get("targetPath") or "")
        else:
            label = str(raw_opt or "").strip()
            desc = ""
            val = label
            rec = idx == 0
            target_path = ""
        if not label:
            continue
        if rec:
            has_recommended = True
        entry = {
            "id": f"opt_{len(normalized) + 1}",
            "index": len(normalized),
            "number": len(normalized) + 1,
            "label": label[:140],
            "description": desc[:200],
            "value": val[:240],
            "recommended": rec,
        }
        if target_path:
            entry["targetPath"] = target_path
        normalized.append(entry)
    if normalized and not has_recommended:
        normalized[0]["recommended"] = True
    placeholder = str(custom_placeholder or "").strip() or (
        "Nhập ý tưởng hoặc hướng xử lý khác của bạn..."
        if language == "vi"
        else "Type your own idea or custom instructions..."
    )
    return {
        "kind": str(kind or "general"),
        "question": str(question or "").strip()[:320],
        "originalPrompt": str(original_prompt or "").strip()[:600],
        "options": normalized[:3],
        "customPlaceholder": placeholder[:140],
        "allowCustom": True,
    }


def _generate_task_clarification(prompt: str, lang: str, session_ctx: dict | None = None, *, rt_mod=None) -> tuple[str, dict]:
    _rt = _resolve_rt(rt_mod)
    """Generate a tailored clarification question + 1-3 concrete ideas + custom input for an underspecified or `/clarify` prompt."""
    ctx = session_ctx or {}
    clean_topic = re.sub(r"^/(?:clarify|grill-me|grill|ask|plan)\b\s*:?\s*", "", str(prompt or "").strip(), flags=re.IGNORECASE).strip()
    folded = _fold_ascii(clean_topic or prompt)
    workspace_name = Path(str(ctx.get("lastProject") or ctx.get("lastDirectory") or Path.home())).name or "workspace"

    if any(k in folded for k in ("toi uu", "optimize", "performance", "ram", "cpu", "nhanh", "speed", "he thong", "system")):
        question = (
            f"Để tối ưu hiệu quả nhất cho `{clean_topic or workspace_name}`, bạn muốn mình ưu tiên hướng nào trước?"
            if lang == "vi"
            else f"To best optimize `{clean_topic or workspace_name}`, which direction should I prioritize first?"
        )
        opts = (
            [
                {
                    "label": "Kiểm tra & tối ưu tài nguyên hệ thống (CPU/RAM/Processes)",
                    "description": "Phân tích tiến trình tốn tài nguyên nhất và đề xuất tinh chỉnh tức thì",
                    "value": "Phân tích CPU, RAM, tiến trình nặng và tối ưu tài nguyên hệ thống",
                    "recommended": True,
                },
                {
                    "label": f"Tối ưu hiệu năng mã nguồn & thời gian khởi chạy trong {workspace_name}",
                    "description": "Rà soát bottleneck, giảm I/O thừa và tối ưu vòng lặp xử lý",
                    "value": f"Rà soát bottleneck và tối ưu hiệu năng mã nguồn trong {workspace_name}",
                    "recommended": False,
                },
                {
                    "label": "Tối ưu tốc độ suy luận Local LLM & MTP",
                    "description": "Tinh chỉnh context window, Thinking Effort và MTP Auto-Optimize",
                    "value": "Tối ưu cấu hình suy luận Local LLM, Thinking Effort và MTP",
                    "recommended": False,
                },
            ]
            if lang == "vi"
            else [
                {
                    "label": "Audit & optimize system resources (CPU/RAM/Processes)",
                    "description": "Inspect top resource-heavy processes and recommend immediate tuning",
                    "value": "Inspect CPU, RAM, top processes, and optimize system resource usage",
                    "recommended": True,
                },
                {
                    "label": f"Optimize code performance & startup latency in {workspace_name}",
                    "description": "Profile hot paths, reduce redundant I/O, and streamline execution",
                    "value": f"Profile hot paths and optimize code performance in {workspace_name}",
                    "recommended": False,
                },
                {
                    "label": "Tune Local LLM inference & MTP throughput",
                    "description": "Optimize context window, Thinking Effort routing, and MTP settings",
                    "value": "Optimize Local LLM inference settings, Thinking Effort, and MTP",
                    "recommended": False,
                },
            ]
        )
    elif any(k in folded for k in ("giao dien", "ui", "ux", "layout", "css", "qml", "thiet ke", "design")):
        question = (
            f"Bạn muốn thiết kế hoặc cải thiện giao diện `{clean_topic or workspace_name}` theo phong cách nào?"
            if lang == "vi"
            else f"Which UI/UX direction would you like for `{clean_topic or workspace_name}`?"
        )
        opts = (
            [
                {
                    "label": "Bố cục Compact & Gọn gàng theo chuẩn Abyss/Quickshell",
                    "description": "Tối ưu khoảng cách, chống tràn chiều ngang và đồng bộ màu sắc",
                    "value": "Thiết kế bố cục compact, gọn gàng, chống tràn khung nhìn theo chuẩn Abyss/Quickshell",
                    "recommended": True,
                },
                {
                    "label": "Tương tác thông minh kiểu Desktop LLM (Cards, Pills & Shortcuts)",
                    "description": "Thêm thẻ hành động trực quan, gợi ý nhanh và phím tắt mượt mà",
                    "value": "Thiết kế thẻ tương tác thông minh, nút chọn nhanh và phím tắt kiểu Desktop LLM",
                    "recommended": False,
                },
                {
                    "label": "Kiểm tra & sửa lỗi hiển thị (Alignment, Clipping, Overflow)",
                    "description": "Rà soát các phần tử bị lệch hoặc tràn khung và căn chỉnh chính xác",
                    "value": "Rà soát và sửa lỗi căn chỉnh, tràn khung nhìn (overflow/clipping) trên giao diện",
                    "recommended": False,
                },
            ]
            if lang == "vi"
            else [
                {
                    "label": "Compact, responsive Abyss/Quickshell layout",
                    "description": "Tighten spacing, prevent horizontal overflow, and align theme tokens",
                    "value": "Design a compact, overflow-safe layout matching Abyss/Quickshell tokens",
                    "recommended": True,
                },
                {
                    "label": "Interactive Desktop LLM cards, pills & keyboard shortcuts",
                    "description": "Add structured action cards, quick-select pills, and smooth navigation",
                    "value": "Build interactive Desktop LLM cards, quick-select pills, and keyboard navigation",
                    "recommended": False,
                },
                {
                    "label": "Visual alignment & overflow audit",
                    "description": "Inspect and fix clipping, button alignment, and responsive width bounds",
                    "value": "Audit and fix UI alignment, clipping, and responsive width bounds",
                    "recommended": False,
                },
            ]
        )
    elif any(k in folded for k in ("sua loi", "fix", "bug", "error", "debug", "diagnostics", "kiem tra")):
        question = (
            f"Để gỡ lỗi nhanh và chính xác trong `{clean_topic or workspace_name}`, bạn muốn mình bắt đầu từ đâu?"
            if lang == "vi"
            else f"To debug `{clean_topic or workspace_name}` effectively, where should we start?"
        )
        opts = (
            [
                {
                    "label": f"Quét LSP Diagnostics & chạy bộ test tự động trong {workspace_name}",
                    "description": "Phát hiện ngay lỗi cú pháp, import hoặc test đang fail",
                    "value": f"Quét LSP diagnostics và chạy kiểm tra tự động trong {workspace_name}",
                    "recommended": True,
                },
                {
                    "label": "Phân tích nguyên nhân gốc rễ (Root Cause) & đề xuất bản vá an toàn",
                    "description": "Khoanh vùng tệp gây lỗi, giữ tương thích ngược và viết test chống hồi quy",
                    "value": f"Phân tích root cause và tạo bản vá an toàn cho {clean_topic or workspace_name}",
                    "recommended": False,
                },
                {
                    "label": "Kiểm tra log dịch vụ & trạng thái runtime hiện tại",
                    "description": "Đọc thông báo lỗi gần nhất từ tiến trình hoặc màn hình đang mở",
                    "value": "Kiểm tra log runtime và trạng thái tiến trình để tìm lỗi",
                    "recommended": False,
                },
            ]
            if lang == "vi"
            else [
                {
                    "label": f"Run LSP diagnostics & automated test suite in {workspace_name}",
                    "description": "Immediately surface syntax errors, broken imports, or failing tests",
                    "value": f"Run LSP diagnostics and automated tests in {workspace_name}",
                    "recommended": True,
                },
                {
                    "label": "Trace root cause & prepare a minimal, backward-compatible fix",
                    "description": "Isolate the faulty module, preserve existing contracts, and add regression tests",
                    "value": f"Trace root cause and craft a minimal fix for {clean_topic or workspace_name}",
                    "recommended": False,
                },
                {
                    "label": "Inspect live runtime logs & active window state",
                    "description": "Check recent process errors and on-screen diagnostic output",
                    "value": "Inspect live runtime logs and process status for errors",
                    "recommended": False,
                },
            ]
        )
    elif any(k in folded for k in ("sua code", "chinh sua", "edit", "refactor", "thay doi", "modify", "anh huong", "impact", "module khac", "component")):
        topic_label = clean_topic or workspace_name
        question = (
            f"Để đảm bảo chỉ chỉnh sửa đúng phạm vi được giao và không làm hỏng các thành phần liên quan trong `{topic_label}`, bạn muốn xử lý theo hướng nào?"
            if lang == "vi"
            else f"To keep changes strictly surgical and avoid unintended impact on other components in `{topic_label}`, how would you like to proceed?"
        )
        opts = (
            [
                {
                    "label": "Chỉ sửa đúng tệp/hàm được chỉ định & tự động hoàn tác nếu không hiệu quả",
                    "description": "Giới hạn thay đổi cục bộ, giữ nguyên API các phần khác và dọn sạch nếu không có tác dụng",
                    "value": f"Chỉ sửa đúng phạm vi được chỉ định cho {topic_label}, giữ nguyên các thành phần khác và hoàn tác nếu không hiệu quả",
                    "recommended": True,
                },
                {
                    "label": "Cập nhật đồng bộ các thành phần bị ảnh hưởng kèm kiểm thử hồi quy",
                    "description": "Điều chỉnh cả module gọi liên quan và chạy bộ test tự động để xác minh",
                    "value": f"Cập nhật đồng bộ các thành phần liên quan và chạy kiểm thử hồi quy cho {topic_label}",
                    "recommended": False,
                },
                {
                    "label": "Phân tích phạm vi ảnh hưởng & xem trước Diff trước khi sửa",
                    "description": "Liệt kê các tệp bị tác động để bạn duyệt trước khi chạm vào mã nguồn",
                    "value": f"Phân tích phạm vi ảnh hưởng và hiển thị diff preview trước khi sửa {topic_label}",
                    "recommended": False,
                },
            ]
            if lang == "vi"
            else [
                {
                    "label": "Strictly surgical edit on assigned target & auto-revert if ineffective",
                    "description": "Modify only the assigned scope, preserve external contracts, and clean up no-op edits",
                    "value": f"Apply strictly surgical edits to the assigned target for {topic_label} and revert if ineffective",
                    "recommended": True,
                },
                {
                    "label": "Coordinate updates across affected components with regression tests",
                    "description": "Update dependent callers in lockstep and verify with automated tests",
                    "value": f"Update affected components in lockstep and run regression tests for {topic_label}",
                    "recommended": False,
                },
                {
                    "label": "Inspect cross-component impact & preview diff before editing",
                    "description": "List all impacted files and contracts for your review before modifying code",
                    "value": f"Analyze cross-component impact and preview diff before editing {topic_label}",
                    "recommended": False,
                },
            ]
        )
    else:
        topic_label = clean_topic or workspace_name
        question = (
            f"Để mình xử lý yêu cầu `{topic_label}` sát ý bạn nhất, bạn muốn chọn hướng tiếp cận nào dưới đây?"
            if lang == "vi"
            else f"To tailor `{topic_label}` to your exact needs, which approach would you like to take?"
        )
        opts = (
            [
                {
                    "label": f"Lập kế hoạch từng bước & triển khai đúng phạm vi cho {topic_label}",
                    "description": "Chỉ sửa đúng phần được giao, hỏi nếu ảnh hưởng module khác và dọn sạch nếu không hiệu quả",
                    "value": f"Lập kế hoạch chi tiết và triển khai đầy đủ cho {topic_label}",
                    "recommended": True,
                },
                {
                    "label": "Tạo bản mẫu nhanh (Quick Prototype / Script gọn nhẹ)",
                    "description": "Giải pháp tối giản, chạy được ngay với ít thay đổi nhất",
                    "value": f"Viết giải pháp hoặc script mẫu gọn nhẹ, chạy ngay cho {topic_label}",
                    "recommended": False,
                },
                {
                    "label": "Phân tích kiến trúc, ưu/nhược điểm & các trường hợp biên",
                    "description": "Đánh giá kỹ trade-off trước khi chạm vào mã nguồn",
                    "value": f"Phân tích sâu kiến trúc, trade-off và edge cases cho {topic_label}",
                    "recommended": False,
                },
            ]
            if lang == "vi"
            else [
                {
                    "label": f"Step-by-step surgical implementation & verification for {topic_label}",
                    "description": "Modify only assigned targets, ask if other modules are affected, and revert ineffective edits",
                    "value": f"Create a step-by-step implementation plan and verification for {topic_label}",
                    "recommended": True,
                },
                {
                    "label": "Minimal, runnable prototype or script",
                    "description": "Fastest self-contained solution with minimal surface area",
                    "value": f"Build a minimal, runnable prototype or script for {topic_label}",
                    "recommended": False,
                },
                {
                    "label": "Deep architectural & trade-off analysis first",
                    "description": "Evaluate design trade-offs and edge cases before modifying files",
                    "value": f"Analyze architecture, trade-offs, and edge cases for {topic_label}",
                    "recommended": False,
                },
            ]
        )

    clar_payload = _build_clarification_payload(
        question=question,
        options=opts,
        original_prompt=clean_topic or prompt,
        language=lang,
        kind="task_clarification",
    )
    bullet_lines = []
    for item in clar_payload["options"]:
        rec_tag = (" (Khuyên dùng)" if lang == "vi" else " (Recommended)") if item.get("recommended") else ""
        desc_part = f" — {item['description']}" if item.get("description") else ""
        bullet_lines.append(f"{item['number']}. **{item['label']}{rec_tag}**{desc_part}")
    footer = (
        "Bạn có thể bấm chọn trực tiếp 1 trong 3 gợi ý bên dưới hoặc nhập ý tưởng riêng vào ô tùy chỉnh."
        if lang == "vi"
        else "Select one of the 1–3 ideas below or type your own direction into the custom input box."
    )
    msg = f"{clar_payload['question']}\n\n" + "\n".join(bullet_lines) + f"\n\n_{footer}_"
    return msg, clar_payload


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
    rt_mod=None,
) -> dict:
    _rt = _resolve_rt(rt_mod)
    clean = re.sub(r"\r\n?", "\n", re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(text or "")))
    clean = re.sub(r"[ \t]+\n", "\n", clean)
    clean = re.sub(r"\n+(?:1[.)][ \t]+[^\n]*\n+)?[ \t]*\d+[.)][ \t]*$", "", clean)
    clean = re.sub(r"\n{3,}", "\n\n", clean).strip()[:5800]
    if not clean:
        clean = "Đã hoàn thành." if language == "vi" else "Completed."
    clean_spoken = re.sub(r"\r\n?", "\n", re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(spoken_text or ""))).strip()[:2400]
    expr = expression if expression in ("idle", "happy", "excited", "thinking", "working", "surprised", "sleepy", "sad", "alert") else "idle"
    clean_images = [str(p).strip() for p in (images or []) if str(p or "").strip()][:4]
    if run_id and str(status) == "completed" and clean:
        try:
            _rt.finish_run(run_id, status="completed", final_reply=clean)
        except Exception:
            pass
    last_cursor_evt = (session_ctx or {}).pop("_lastCursorEvent", None) if isinstance(session_ctx, dict) else None
    out = {
        "contractVersion": _rt.AGENT_CONTRACT_VERSION,
        "runId": str(run_id or ""),
        "status": str(status),
        "language": str(language),
        "text": clean,
        "expression": expr,
        "requiresConfirmation": bool(requires_confirmation),
        "requiresSudoPassword": bool(requires_sudo_password),
        "confirmId": str(confirm_id or ""),
        "receipts": list(receipts or [])[:16],
        "observations": list(observations or [])[:16],
        "sessionContext": session_ctx or _rt.load_session_context(),
        "activitySteps": [s["label"] for s in _rt._tctx().active_run_steps[-12:]],
        "workedSeconds": max(1, round((int(time.time() * 1000) - (_rt._tctx().active_run_start_ms or int(time.time() * 1000))) / 1000.0)),
    }
    if clean_spoken:
        out["spokenText"] = clean_spoken
    if isinstance(last_cursor_evt, dict):
        out["cursorEvent"] = last_cursor_evt
    if clean_images:
        out["images"] = clean_images
    if isinstance(clarification, dict) and clarification.get("question") and isinstance(clarification.get("options"), list):
        out["clarification"] = clarification
    return out
