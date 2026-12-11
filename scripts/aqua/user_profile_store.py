"""Context-aware structured User Profile modeling for Alis-Companion.

Inspired by Hermes Agent dialectic user modeling:
- Distills candidate user traits (`tech_stack`, `workflow_style`, `communication`,
  `tools_and_os`, `projects_and_focus`, `constraints`) from turns, explicit
  memories, and read-only Nexus topic statistics.
- Enforces strict privacy & explicit confirmation gating: inferred traits ALWAYS
  enter as `pending` proposals and NEVER enter prompt context until explicitly
  confirmed by the user (`confirm_trait` / UI button / `/profile confirm`).
- Detects dialectic preference shifts (`conflictsWith`) without silently
  overwriting confirmed traits, and scrubs secrets/tokens aggressively.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

PROFILE_CATEGORIES = (
    "tech_stack",
    "workflow_style",
    "communication",
    "tools_and_os",
    "projects_and_focus",
    "constraints",
)

MAX_TRAITS = 64
MAX_VALUE_CHARS = 200
MAX_EVIDENCE = 5

_SECRET_OR_PII_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}"),
    re.compile(r"\bglpat-[A-Za-z0-9\-_]{16,}"),
    re.compile(r"\bAIza[A-Za-z0-9\-_]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(?:password|passwd|api[_-]?key|secret|token|bearer)\s*[:= ]\s*['\"]?[A-Za-z0-9_\-./+]{8,}"),
    re.compile(r"(?:^|[\s'\"])(?:~/.ssh/id_|/etc/shadow\b)"),
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
)

_SENSITIVE_NEXUS_TAGS = frozenset((
    "password", "passwords", "secret", "secrets", "credential", "credentials",
    "token", "private", "diary", "journal", "medical", "health", "therapy",
    "bank", "banking", "tax", "finance", "salary", "ssn", "pin",
))


class ProfileError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = str(code)
        self.message = str(message)


def _state_dir() -> Path:
    base = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    folder = (base / "alis-companion").resolve()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def _profile_file() -> Path:
    return _state_dir() / "user_profile.json"


def _atomic_write_json(path: Path, data: dict) -> None:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise ProfileError("profile_store_unavailable", f"Could not save {path.name}.") from exc


def _contains_secret(text: str) -> bool:
    s = str(text or "")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", s):
        return True
    return any(p.search(s) for p in _SECRET_OR_PII_PATTERNS)


def _scrub_value(text: str, *, max_len: int = MAX_VALUE_CHARS) -> str:
    clean = re.sub(r"[\x00-\x1f\x7f]+", " ", str(text or ""))
    clean = re.sub(r"\s+", " ", clean).strip()
    if not clean:
        return ""
    if _contains_secret(clean):
        return ""
    return clean[:max_len].strip()


def _normalize_category(category: str) -> str:
    cat = re.sub(r"[^a-z0-9_]+", "_", str(category or "").strip().lower()).strip("_")
    aliases = {
        "tech": "tech_stack",
        "stack": "tech_stack",
        "language": "tech_stack",
        "workflow": "workflow_style",
        "style": "workflow_style",
        "comms": "communication",
        "tone": "communication",
        "os": "tools_and_os",
        "tools": "tools_and_os",
        "environment": "tools_and_os",
        "project": "projects_and_focus",
        "projects": "projects_and_focus",
        "focus": "projects_and_focus",
        "rule": "constraints",
        "constraint": "constraints",
    }
    cat = aliases.get(cat, cat)
    if cat not in PROFILE_CATEGORIES:
        raise ProfileError(
            "invalid_profile_category",
            f"Unsupported profile category '{category}'. Allowed: {', '.join(PROFILE_CATEGORIES)}.",
        )
    return cat


def _normalize_key(key: str, value: str) -> str:
    raw = str(key or value or "trait").strip().lower()
    slug = re.sub(r"[^a-z0-9_]+", "_", raw).strip("_")
    return (slug[:48] or "trait")


def _trait_id(category: str, key: str, value: str) -> str:
    norm_val = re.sub(r"\s+", " ", value.strip().lower())
    digest = hashlib.sha1(f"{category}:{key}:{norm_val}".encode("utf-8")).hexdigest()[:12]
    return f"tr_{digest}"


def load_profile() -> dict:
    path = _profile_file()
    if not path.is_file():
        return {"version": 1, "updatedAtMs": 0, "traits": []}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {"version": 1, "updatedAtMs": 0, "traits": []}
        traits = [dict(t) for t in (raw.get("traits") or []) if isinstance(t, dict) and t.get("id") and t.get("value")]
        return {
            "version": int(raw.get("version") or 1),
            "updatedAtMs": int(raw.get("updatedAtMs") or 0),
            "traits": traits[:MAX_TRAITS],
        }
    except (OSError, ValueError):
        return {"version": 1, "updatedAtMs": 0, "traits": []}


def _save_profile(data: dict, *, now_ms: int | None = None) -> dict:
    ts = int(now_ms if now_ms is not None else time.time() * 1000)
    traits = [dict(t) for t in (data.get("traits") or []) if isinstance(t, dict) and t.get("id")]
    confirmed = [t for t in traits if t.get("status") == "confirmed"]
    pending = [t for t in traits if t.get("status") == "pending"]
    rejected = [t for t in traits if t.get("status") == "rejected"]
    # Keep confirmed traits first, then pending, then most recent rejected tombstones up to MAX_TRAITS
    merged = (confirmed[-32:] + pending[-20:] + rejected[-12:])[:MAX_TRAITS]
    doc = {"version": 1, "updatedAtMs": ts, "traits": merged}
    _atomic_write_json(_profile_file(), doc)
    return doc


def get_profile_summary() -> dict:
    doc = load_profile()
    traits = doc.get("traits") or []
    confirmed = [t for t in traits if t.get("status") == "confirmed"]
    pending = [t for t in traits if t.get("status") == "pending"]
    rejected_count = sum(1 for t in traits if t.get("status") == "rejected")
    confirmed.sort(key=lambda t: (-int(t.get("updatedAtMs") or 0), t.get("category", "")))
    pending.sort(key=lambda t: (-int(t.get("updatedAtMs") or 0), -float(t.get("confidence") or 0.0)))
    return {
        "confirmed": confirmed,
        "pending": pending,
        "rejectedCount": rejected_count,
        "updatedAtMs": int(doc.get("updatedAtMs") or 0),
        "storagePath": str(_profile_file()),
    }


def propose_trait(
    category: str,
    key: str,
    value: str,
    *,
    source: str = "conversation",
    evidence: str = "",
    confidence: float = 0.65,
    now_ms: int | None = None,
) -> dict | None:
    """Record an inferred candidate trait strictly as `pending` (or increment existing confirmation evidence)."""
    cat = _normalize_category(category)
    val = _scrub_value(value)
    if not val or len(val) < 3:
        return None
    norm_key = _normalize_key(key, val)
    ev = _scrub_value(evidence, max_len=140)
    ts = int(now_ms if now_ms is not None else time.time() * 1000)
    tid = _trait_id(cat, norm_key, val)

    doc = load_profile()
    traits = list(doc.get("traits") or [])

    existing = next((t for t in traits if t.get("id") == tid), None)
    if existing is not None:
        st = str(existing.get("status") or "pending")
        if st == "rejected":
            return None
        ev_list = list(existing.get("evidence") or [])
        if ev and ev not in ev_list:
            ev_list = (ev_list + [ev])[-MAX_EVIDENCE:]
        existing["evidence"] = ev_list
        existing["evidenceCount"] = int(existing.get("evidenceCount") or 1) + 1
        existing["confidence"] = round(min(0.96, max(float(existing.get("confidence") or confidence), confidence) + 0.05), 2)
        existing["updatedAtMs"] = ts
        _save_profile({**doc, "traits": traits}, now_ms=ts)
        return dict(existing)

    # Dialectic conflict check against an existing confirmed trait sharing (category, key)
    conflict = next(
        (
            t for t in traits
            if t.get("status") == "confirmed"
            and t.get("category") == cat
            and t.get("key") == norm_key
            and str(t.get("value") or "").strip().lower() != val.lower()
        ),
        None,
    )

    entry = {
        "id": tid,
        "category": cat,
        "key": norm_key,
        "value": val,
        "evidence": [ev] if ev else [],
        "evidenceCount": 1,
        "confidence": round(max(0.1, min(0.95, float(confidence))), 2),
        "status": "pending",
        "source": str(source or "conversation")[:32],
        "conflictsWith": str(conflict["id"]) if conflict else "",
        "previousValue": str(conflict["value"]) if conflict else "",
        "createdAtMs": ts,
        "updatedAtMs": ts,
    }
    traits.append(entry)
    _save_profile({**doc, "traits": traits}, now_ms=ts)
    return dict(entry)


def confirm_trait(trait_id: str, *, now_ms: int | None = None) -> dict:
    tid = str(trait_id or "").strip()
    if not tid:
        raise ProfileError("invalid_trait_id", "Specify a profile trait ID to confirm.")
    ts = int(now_ms if now_ms is not None else time.time() * 1000)
    doc = load_profile()
    traits = list(doc.get("traits") or [])
    target = next((t for t in traits if t.get("id") == tid), None)
    if target is None:
        raise ProfileError("trait_not_found", f"Profile trait '{tid}' was not found.")

    conflict_id = str(target.get("conflictsWith") or "").strip()
    filtered = [
        t for t in traits
        if t.get("id") == tid
        or (
            t.get("id") != conflict_id
            and not (
                t.get("status") == "confirmed"
                and t.get("category") == target.get("category")
                and t.get("key") == target.get("key")
            )
        )
    ]
    target["status"] = "confirmed"
    target["confidence"] = 1.0
    target["conflictsWith"] = ""
    target["previousValue"] = ""
    target["updatedAtMs"] = ts
    _save_profile({**doc, "traits": filtered}, now_ms=ts)
    return dict(target)


def reject_trait(trait_id: str, *, now_ms: int | None = None) -> dict:
    tid = str(trait_id or "").strip()
    if not tid:
        raise ProfileError("invalid_trait_id", "Specify a profile trait ID to reject.")
    ts = int(now_ms if now_ms is not None else time.time() * 1000)
    doc = load_profile()
    traits = list(doc.get("traits") or [])
    target = next((t for t in traits if t.get("id") == tid), None)
    if target is None:
        raise ProfileError("trait_not_found", f"Profile trait '{tid}' was not found.")
    target["status"] = "rejected"
    target["updatedAtMs"] = ts
    _save_profile({**doc, "traits": traits}, now_ms=ts)
    return dict(target)


def upsert_confirmed_trait(
    category: str,
    value: str,
    *,
    key: str = "",
    source: str = "manual",
    now_ms: int | None = None,
) -> dict:
    cat = _normalize_category(category)
    val = _scrub_value(value)
    if not val or len(val) < 3:
        raise ProfileError("invalid_profile_value", "Provide a concise profile preference (3-200 chars, no secrets).")
    norm_key = _normalize_key(key, val)
    tid = _trait_id(cat, norm_key, val)
    ts = int(now_ms if now_ms is not None else time.time() * 1000)

    doc = load_profile()
    traits = [
        t for t in (doc.get("traits") or [])
        if t.get("id") == tid or not (key and t.get("status") == "confirmed" and t.get("category") == cat and t.get("key") == norm_key)
    ]
    existing = next((t for t in traits if t.get("id") == tid), None)
    if existing is not None:
        existing["status"] = "confirmed"
        existing["value"] = val
        existing["confidence"] = 1.0
        existing["source"] = str(source or "manual")[:32]
        existing["conflictsWith"] = ""
        existing["previousValue"] = ""
        existing["updatedAtMs"] = ts
        _save_profile({**doc, "traits": traits}, now_ms=ts)
        return dict(existing)

    entry = {
        "id": tid,
        "category": cat,
        "key": norm_key,
        "value": val,
        "evidence": ["Saved explicitly by user"],
        "evidenceCount": 1,
        "confidence": 1.0,
        "status": "confirmed",
        "source": str(source or "manual")[:32],
        "conflictsWith": "",
        "previousValue": "",
        "createdAtMs": ts,
        "updatedAtMs": ts,
    }
    traits.append(entry)
    _save_profile({**doc, "traits": traits}, now_ms=ts)
    return dict(entry)


def delete_trait(trait_id: str, *, now_ms: int | None = None) -> bool:
    tid = str(trait_id or "").strip()
    if not tid:
        return False
    doc = load_profile()
    traits = list(doc.get("traits") or [])
    remaining = [t for t in traits if t.get("id") != tid]
    if len(remaining) == len(traits):
        return False
    _save_profile({**doc, "traits": remaining}, now_ms=now_ms)
    return True


def reset_profile(*, now_ms: int | None = None) -> dict:
    _save_profile({"version": 1, "traits": []}, now_ms=now_ms)
    return get_profile_summary()


def observe_turn_for_profile(
    prompt: str,
    *,
    steps: list[dict] | None = None,
    language: str = "en",
    memory_enabled: bool = False,
    now_ms: int | None = None,
) -> list[dict]:
    """Deterministically propose high-signal `pending` profile traits when memory is enabled."""
    if not memory_enabled:
        return []
    raw = str(prompt or "").strip()
    if not raw or len(raw) < 4 or _contains_secret(raw):
        return []
    low = raw.lower()
    ev = _scrub_value(raw, max_len=110)
    signals: list[tuple[str, str, str, float]] = []

    # 1. OS, compositor & local runtime
    if any(k in low for k in ("arch linux", "pacman", "paru", "yay", "makepkg", "pkgbuild", "mkinitcpio")):
        signals.append(("tools_and_os", "linux_distro", "Uses Arch Linux desktop environment", 0.80))
    if any(k in low for k in ("niri", "config.kdl")) or ("wayland" in low and "quickshell" in low):
        signals.append(("tools_and_os", "compositor_shell", "Runs Niri Wayland compositor + Quickshell", 0.78))
    if any(k in low for k in ("lm studio", "lmstudio", "rocm", "gguf", "vulkan")):
        signals.append(("tools_and_os", "local_llm_runtime", "Runs local LLMs via LM Studio / ROCm/Vulkan", 0.76))

    # 2. Tech stack
    if re.search(r"(?:\bpython\b|\.py\b|pytest|unittest)", low):
        signals.append(("tech_stack", "lang_python", "Works with Python codebases and tests", 0.70))
    if re.search(r"(?:\brust\b|\bcargo\b|\.rs\b)", low):
        signals.append(("tech_stack", "lang_rust", "Works with Rust / Cargo projects", 0.72))
    if re.search(r"(?:\bqml\b|\bqt6?\b|\.qml\b|quickshell)", low):
        signals.append(("tech_stack", "ui_qml", "Builds desktop UI in Qt/QML / Quickshell", 0.75))

    # 3. Communication preferences (notice same key enables dialectic conflict updates)
    if any(k in low for k in ("ngắn gọn", "súc tích", "concise", "brief answer", "tldr", "tl;dr", "short answer")):
        signals.append(("communication", "reply_style", "Prefers concise, direct answers", 0.78))
    elif any(k in low for k in ("giải thích chi tiết", "từng bước", "detailed explanation", "step by step", "step-by-step")):
        signals.append(("communication", "reply_style", "Prefers detailed step-by-step explanations", 0.75))

    if any(k in low for k in ("trả lời bằng tiếng việt", "dùng tiếng việt", "reply in vietnamese", "speak vietnamese")):
        signals.append(("communication", "reply_language", "Prefers Vietnamese responses", 0.85))
    elif any(k in low for k in ("reply in english", "answer in english", "trả lời bằng tiếng anh")):
        signals.append(("communication", "reply_language", "Prefers English responses", 0.85))

    # 4. Workflow & projects
    if any(k in low for k in ("local-first", "local only", "local-only", "offline", "không gửi cloud", "không dùng cloud")):
        signals.append(("workflow_style", "privacy_mode", "Prioritizes local-first, offline-capable workflows", 0.80))
    if any(k in low for k in ("validate.py", "cargo test", "pytest", "verify-docs")):
        signals.append(("workflow_style", "verification_habit", "Verifies changes with automated test suites", 0.72))
    if "alis-companion" in low or "alis_framework" in low:
        signals.append(("projects_and_focus", "alis_framework", "Actively develops Alis_Framework / Alis-Companion", 0.74))
    if "alis-files" in low:
        signals.append(("projects_and_focus", "alis_files", "Works with Alis-files desktop storage integration", 0.72))

    # Optional: infer verified-tool usage from completed steps
    if isinstance(steps, list) and any(str(s.get("toolName") or s.get("op") or "") == "cargo_test" for s in steps if isinstance(s, dict)):
        signals.append(("tech_stack", "lang_rust", "Works with Rust / Cargo projects", 0.72))

    created_or_updated: list[dict] = []
    seen_keys: set[tuple[str, str]] = set()
    for cat, k, v, conf in signals:
        if (cat, k) in seen_keys:
            continue
        seen_keys.add((cat, k))
        item = propose_trait(
            cat,
            k,
            v,
            source="conversation",
            evidence=ev,
            confidence=conf,
            now_ms=now_ms,
        )
        if item is not None:
            created_or_updated.append(item)
    return created_or_updated


def distill_from_memories_and_nexus(*, memory_enabled: bool = False, now_ms: int | None = None) -> dict:
    """Safely distill candidate `pending` traits from explicit memories and read-only Nexus metadata."""
    if not memory_enabled:
        raise ProfileError("memory_disabled", "Enable memory before scanning profile candidates.")

    ts = int(now_ms if now_ms is not None else time.time() * 1000)
    created: list[dict] = []

    try:
        import memory_store
        for m in memory_store.list_all()[:32]:
            txt = _scrub_value(str(m.get("text") or ""), max_len=160)
            if not txt or len(txt) < 4:
                continue
            item = propose_trait(
                "constraints",
                f"mem_{m.get('id') or 'note'}",
                txt,
                source="memory",
                evidence=f"Explicit memory #{m.get('id', '?')}",
                confidence=0.82,
                now_ms=ts,
            )
            if item is not None and item.get("status") == "pending":
                created.append(item)
    except Exception:
        pass

    try:
        import nexus_rag
        ov = nexus_rag.get_nexus_overview(topic="all")
        if isinstance(ov, dict) and ov.get("ok"):
            vname = _scrub_value(str(ov.get("vaultName") or ""), max_len=60)
            tags = [
                t for t in (ov.get("tags") or [])
                if isinstance(t, dict)
                and str(t.get("name") or "").strip().lower().lstrip("#") not in _SENSITIVE_NEXUS_TAGS
                and int(t.get("count") or 0) >= 2
            ]
            if tags:
                top_tags = ", ".join("#" + str(t.get("name") or "").lstrip("#") for t in tags[:5] if t.get("name"))
                if top_tags:
                    item = propose_trait(
                        "projects_and_focus",
                        "nexus_topics",
                        f"Recurring Nexus knowledge topics: {top_tags}",
                        source="nexus",
                        evidence=f"Nexus vault '{vname or 'local'}' tag frequency",
                        confidence=0.72,
                        now_ms=ts,
                    )
                    if item is not None and item.get("status") == "pending":
                        created.append(item)
    except Exception:
        pass

    return {"created": created, "profile": get_profile_summary()}


def render_prompt_profile(*, query: str = "", max_chars: int = 700, enabled: bool = True) -> str:
    """Render confirmed profile traits only (never injects pending or rejected traits)."""
    if not enabled:
        return ""
    doc = load_profile()
    confirmed = [t for t in (doc.get("traits") or []) if isinstance(t, dict) and t.get("status") == "confirmed" and t.get("value")]
    if not confirmed:
        return ""

    q_words = {w for w in re.findall(r"[a-zA-Z0-9_\u00C0-\u1EF9\-]{3,}", str(query or "").lower())}

    def _score(t: dict) -> tuple[int, int, int]:
        val_words = set(re.findall(r"[a-zA-Z0-9_\u00C0-\u1EF9\-]{3,}", f"{t.get('category', '')} {t.get('value', '')}".lower()))
        overlap = len(q_words & val_words)
        return (overlap, int(t.get("evidenceCount") or 1), int(t.get("updatedAtMs") or 0))

    ranked = sorted(confirmed, key=_score, reverse=True)
    lines: list[str] = ["Confirmed user profile preferences:"]
    total = len(lines[0])
    for t in ranked:
        line = f"- [{t.get('category', 'general')}] {t.get('value', '')}"
        if total + len(line) + 1 > max_chars:
            break
        lines.append(line)
        total += len(line) + 1
    return "\n".join(lines) if len(lines) > 1 else ""


def execute_profile_action(payload: dict) -> dict:
    opts = payload if isinstance(payload, dict) else {}
    op = str(opts.get("op") or opts.get("subaction") or "status").strip().lower()
    now_ms = opts.get("nowMs")
    if op == "status":
        return {"op": op, "profile": get_profile_summary()}
    if op == "refresh_candidates":
        res = distill_from_memories_and_nexus(
            memory_enabled=bool(opts.get("memoryEnabled", True)),
            now_ms=now_ms,
        )
        return {"op": op, **res}
    if op == "confirm":
        tid = str(opts.get("id") or opts.get("traitId") or "").strip()
        trait = confirm_trait(tid, now_ms=now_ms)
        return {"op": op, "trait": trait, "profile": get_profile_summary()}
    if op == "reject":
        tid = str(opts.get("id") or opts.get("traitId") or "").strip()
        trait = reject_trait(tid, now_ms=now_ms)
        return {"op": op, "trait": trait, "profile": get_profile_summary()}
    if op == "save":
        if opts.get("memoryEnabled") is False:
            raise ProfileError("memory_disabled", "Enable memory before saving user profile preferences.")
        trait = upsert_confirmed_trait(
            category=str(opts.get("category") or "workflow_style"),
            value=str(opts.get("value") or opts.get("text") or ""),
            key=str(opts.get("key") or ""),
            source=str(opts.get("source") or "manual"),
            now_ms=now_ms,
        )
        return {"op": op, "trait": trait, "profile": get_profile_summary()}
    if op == "delete":
        tid = str(opts.get("id") or opts.get("traitId") or "").strip()
        deleted = delete_trait(tid, now_ms=now_ms)
        return {"op": op, "deleted": deleted, "profile": get_profile_summary()}
    if op == "reset":
        prof = reset_profile(now_ms=now_ms)
        return {"op": op, "profile": prof}
    raise ProfileError("invalid_profile_op", f"Unsupported profile operation '{op}'.")
