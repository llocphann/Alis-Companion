"""Intent classification, attachment resolution, path extraction, and dual-model routing for Alis-Companion."""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys

import alis_local_bridge
import desktop_control
import domain_rag
from permission_store import (
    inspect_permissions,
    is_forbidden_path,
    is_sensitive_path,
    is_symlink_raw,
)
import pocket as pocket_store
import rag_store
import skill_store
import thinking_router
from tool_store import ToolError, resolve_candidate_path
import viet_text
import web_tools


def _tctx():
    rt = sys.modules.get("agent_runtime")
    if rt is not None and hasattr(rt, "_tctx"):
        return rt._tctx()
    from types import SimpleNamespace
    return SimpleNamespace(current_turn_live_snapshot={})


def _extract_plan_search_query(goal_text: str, lang: str = "vi") -> str:
    q = web_tools.clean_search_query(goal_text, for_plan=True)
    # Strip leading filler and time markers that weaken search relevance in Vietnamese
    q = re.sub(r"^(?:cho\s+|về\s+|ve\s+|for\s+|about\s+)+", "", q, flags=re.IGNORECASE)
    q = re.sub(
        r"\b(?:vào\s+ngày\s+mai|ngày\s+mai|tối\s+mai|sáng\s+mai|chiều\s+mai|trưa\s+mai|tomorrow(?:\s+(?:morning|afternoon|evening|night))?|vào\s+lúc\s+\d+\s*(?:h|giờ|:)\s*\d*(?:\s*(?:sáng|trưa|chiều|tối))?|lúc\s+\d+\s*(?:h|giờ|:)\s*\d*(?:\s*(?:sáng|trưa|chiều|tối))?|at\s+\d+\s*(?:am|pm|:\d+)?)\b",
        " ",
        q,
        flags=re.IGNORECASE,
    )
    q = re.sub(r"\b(?:1\s+|một\s+|mot\s+)?(?:buổi|chuyến)\s+(?=dã\s+ngoại|da\s+ngoai|picnic|du\s+lịch|du\s+lich)", " ", q, flags=re.IGNORECASE)
    q = re.sub(r"^(?:1|một|mot|a|an)\s+(?=buổi\s+tiệc|buoi\s+tiec|tiệc|tiec|bữa\s+tiệc|bua\s+tiec|party)", "", q, flags=re.IGNORECASE)
    q = re.sub(r"[,;]+", " ", q)
    q = re.sub(r"\s+", " ", q).strip()
    if lang == "vi" and re.search(r"\b(?:dã ngoại|da ngoai|picnic|du lịch|du lich)\b", q, flags=re.IGNORECASE):
        if not re.search(r"\b(?:địa điểm|dia diem|kinh nghiệm|kinh nghiem)\b", q, flags=re.IGNORECASE):
            q = "địa điểm " + q
    return q[:120] or str(goal_text or "").strip()[:120]


_GENERIC_LIST_TARGETS = frozenset((
    "files", "file", "folders", "folder", "directories", "directory", "dir", "dirs",
    "all", "all files", "all folders", "all items", "everything", "items", "contents",
    "tat ca", "het", "tat ca file", "tat ca tep", "tat ca thu muc", "het tat ca",
    "cac file", "cac tep", "cac thu muc", "danh sach", "thu muc", "tep",
    "thu muc nay", "thu muc do", "this folder", "this directory", "here", "o day",
    "-a", "-la", "-l",
))


def _fold_ascii(text: str) -> str:
    return viet_text.fold_ascii(text)


_DETECT_VI_MARKER_RE = re.compile(
    r"\b(?:giup toi|man hinh|thu muc|tep|cua so|du an|kiem tra"
    r"|xoa|sua|doc\s+(?:tep|file|ghi chu|trang|du lieu|noi dung)|nho rang|quen|quy tac|quyen|tiep tuc"
    r"|dung lai|huy|lam tiep|vua mo|liet ke|tat ca"
    r"|chup anh|chup man hinh|mo ta|thay gi|ban thay|thoi tiet"
    r"|hom nay|ngay mai|bay gio|cho toi|giup minh|noi cho"
    r"|nhin xem|dang mo|nhu the nao|the nao|tai sao|tom tat"
    r"|giai thich)\b"
)


def detect_language(prompt: str) -> str:
    text = str(prompt or "").strip()
    if viet_text.has_vietnamese_diacritics(text):
        return "vi"
    folded = _fold_ascii(text)
    if _DETECT_VI_MARKER_RE.search(folded):
        return "vi"
    return "en"


def is_hypothetical_or_negated(prompt: str) -> bool:
    raw = str(prompt or "").strip()
    if not raw:
        return False
    folded = _fold_ascii(raw)

    if re.match(r"^(?:giai thich|explain|what does|y nghia cua|dich cau|translate|phan tich cau)\b", folded):
        has_quoted = bool(re.search(r"""['"`].+['"`]""", raw))
        has_action_or_path_cue = bool(
            re.search(
                r"""(?:\b(?:rm|delete|xoa|wipe|format|chmod|chown|sudo|kill|pkill|systemctl|mv|cp|dd|mkfs)\b|~/|\./|\.\./|/(?:home|etc|var|usr|tmp|root)/)""",
                folded,
            )
        )
        if has_quoted or has_action_or_path_cue:
            return True
    if re.search(r"""(?:giai thich|explain|phrase|command|lenh|cau)\s+['"`].+['"`]""", folded):
        return True

    if re.match(
        r"^(?:xin\s+|vui long\s+|please\s+)?(?:dung|khong|chua|tuyet doi khong|do not|don't|dont|never|must not|should not)\s+"
        r"(?:xoa|sua|chay|doc|mo|ghi|sao chep|di chuyen|gui|thuc hien|delete|remove|edit|write|run|execute|open|read|modify|touch|clear|forget)\b",
        folded,
    ):
        return True

    if re.match(
        r"^(?:neu|gia su|what if|what would happen if|suppose|assuming|if i|if you)\b",
        folded,
    ) and ("?" in raw or "thi sao" in folded or "happen" in folded or "would" in folded):
        return True

    return False


def is_stop_or_cancel(prompt: str) -> bool:
    folded = _fold_ascii(prompt)
    return bool(re.match(
        r"^(?:hay\s+|vui long\s+|please\s+)?(?:dung|dung lai|dung ngay|ngung|thoi|huy|huy bo|huy tac vu|stop|cancel|abort|halt|pause)(?:\s+(?:lai|ngay|di|tac vu|cong viec|run|task|it|now))?[.!]*$",
        folded,
    ))


def is_resume_command(prompt: str) -> bool:
    folded = _fold_ascii(prompt)
    return bool(re.match(
        r"^(?:hay\s+|vui long\s+|please\s+)?(?:lam tiep|lam tiep phan con lai|tiep tuc|tiep tuc di|tiep tuc tu checkpoint|continue|continue the rest|resume|keep going)(?:\s+.*)?$",
        folded,
    ))


def classify_confirmation_response(prompt: str) -> str | None:
    folded = _fold_ascii(prompt)
    if re.match(
        r"^(?:ok|okay|yes|y|confirm|confirmed|allow|grant|approve|agree|dong y|xac nhan|chap nhan|cap quyen|duoc|uh|vang|lam di|xoa di|tiep tuc xoa)(?:\s+.*)?$",
        folded,
    ):
        return "confirm"
    if re.match(
        r"^(?:no|n|cancel|deny|reject|khong|huy|tu choi|dung|thoi)(?:\s+.*)?$",
        folded,
    ):
        return "deny"
    return None


def _wants_all_or_hidden(prompt: str) -> bool:
    folded = _fold_ascii(prompt)
    return bool(re.search(
        r"\b(?:all|everything|hidden|dotfiles|tat ca|het|toan bo|file an|thu muc an|-a|-la)\b",
        folded,
    ))


def _extract_path_from_text(text: str, session_ctx: dict | None = None) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    raw = re.sub(
        r"^/(?:agent\s+)?(?:access|list|ls|dir|tree|open|cd|inspect|read|edit|write|append|create|copy|cp|cut|move|mv|delete|rm|run|exec|rag|mcp|skills?|learn|workflow|reflect|plan|git|system|processes|memory|permissions|rules|undo)\b\s*",
        "",
        raw,
        flags=re.IGNORECASE,
    ).strip()
    if not raw:
        return ""
    ctx = session_ctx or {}
    home = Path.home().resolve()
    last_dir_str = str(ctx.get("lastDirectory") or "").strip()
    last_dir = Path(last_dir_str) if last_dir_str else None

    # 1. Explicit ~ or $HOME
    if re.search(r"(?:^|\s)(?:~|\$HOME)(?:\s|$)", raw):
        return str(home)
    folded = _fold_ascii(raw)
    if re.search(r"\b(?:thu muc home|user home|home directory|home folder)\b", folded) or re.match(
        r"^(?:/agent\s+|/)?(?:access|list|ls|dir|open|cd|xem|doc|liet ke)\s+home\s*$",
        folded,
    ):
        return str(home)

    # 2. Explicit path starting with ~/ or / or ./ or ../
    m = re.search(r"""(['"`]?)((?:~/|/|\./|\.\./)[^\s'"`:,;!?()\[\]{}]+)\1""", raw)
    if m and not m.group(2).startswith("/agent"):
        return m.group(2).rstrip(".,;!?()[]{}")

    # 3. Direct command prefix: `access <arg>`, `list <arg>`, `ls <arg>`, `dir <arg>`, `open <arg>`, `cd <arg>`, `edit <arg>`
    m_cmd = re.match(
        r"^(?:/agent\s+|/)?(?:access|list|ls|dir|open|cd|inspect|read|edit|write|append|create)\s+(.+?)\s*$",
        raw,
        re.IGNORECASE,
    )
    if m_cmd:
        arg = m_cmd.group(1).split(":", 1)[0].strip().strip("'\"`").rstrip(".,;!?")
        arg_folded = _fold_ascii(arg)
        if arg_folded not in _GENERIC_LIST_TARGETS and not arg_folded.startswith("all ") and not arg_folded.startswith("files "):
            if arg in ("~", "$HOME") or arg_folded == "home":
                return str(home)
            try:
                cand = resolve_candidate_path(arg, last_dir=last_dir_str)
                if cand.exists() or cand.is_symlink() or "/" in arg or "." in arg:
                    return str(cand)
            except ToolError:
                pass

    raw_head = (
        raw.split(":", 1)[0].strip()
        if re.match(r"^[^:\n]*\b(?:sửa|sua|ghi|thêm|them|viết|viet|tạo|tao|edit|write|append|create)\b", raw, re.IGNORECASE)
        else raw
    )

    # 4a. Quoted filename or folder target in find / locate / named / "ở đâu" queries (preserves spaces inside quotes)
    m_quoted_target = re.search(
        r"""(?:\b(?:find|locate|search(?:\s+for)?|look\s+for|where\s+is|tìm(?:\s+kiếm)?|tim(?:\s+kiem)?|kiếm|kiem|file|tệp|tep|folder|thư\s+mục|thu\s+muc|directory|named|called|tên(?:\s+là)?|ten(?:\s+la)?)\b[^'"`\n]{0,48}['"`]([^'"`\n]{1,120})['"`]|['"`]([^'"`\n]{1,120})['"`]\s*(?:nằm\s+ở\s+đâu|nam\s+o\s+dau|ở\s+đâu|o\s+dau)\b)""",
        raw_head,
        re.IGNORECASE,
    )
    if m_quoted_target:
        q_cand = (m_quoted_target.group(1) or m_quoted_target.group(2) or "").strip().rstrip(".,;!?")
        if q_cand and not q_cand.startswith("/agent"):
            try:
                return str(resolve_candidate_path(q_cand, last_dir=last_dir_str))
            except ToolError:
                return q_cand

    # 4b. Well-known dotfiles (e.g. .bashrc, .zshrc, .gitignore, .env) or filename with extension
    m_dotfile = re.search(
        r"""(?:^|(?<=[\s'"`(]))(\.(?:bashrc|bash_profile|zshrc|zshenv|profile|gitignore|gitconfig|npmrc|vimrc|tmux\.conf|env(?:\.[A-Za-z0-9_.\-]+)?))(?=$|[\s'"`).,;!?])""",
        raw_head,
        re.IGNORECASE,
    )
    if m_dotfile:
        df_name = m_dotfile.group(1)
        try:
            return str(resolve_candidate_path(df_name, last_dir=last_dir_str))
        except ToolError:
            return df_name

    m_file = re.search(
        r"""\b([A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)*\.(?:txt|md|py|qml|js|cjs|mjs|ts|tsx|jsx|json|rs|toml|sh|bash|zsh|fish|yaml|yml|html|css|scss|vue|svelte|c|cpp|cc|h|hpp|go|java|kt|rb|php|lua|sql|xml|csv|tsv|env|nix|log|conf|cfg|ini|service|tar|gz|zip|pdf|docx|xlsx|pptx|odt|epub|jpg|jpeg|png|webp|svg|mp3|mp4|wav|flac|ogg|ttf|otf|woff|woff2|sqlite3|sqlite|db|lock|bak|patch|diff|AppImage))\b""",
        raw_head,
        re.IGNORECASE,
    )
    if m_file:
        fname = m_file.group(1)
        try:
            return str(resolve_candidate_path(fname, last_dir=last_dir_str))
        except ToolError:
            return fname

    # 4c. Explicit find / locate / named / "ở đâu" file or folder target (unquoted)
    _stop_targets = {
        "for", "me", "in", "on", "at", "the", "a", "an", "file", "files", "folder", "folders",
        "directory", "tep", "tệp", "thư", "thu", "mục", "muc", "cho", "tôi", "toi", "mình",
        "minh", "giúp", "giup", "có", "co", "tên", "ten", "là", "la", "nằm", "nam", "ở", "o",
        "đâu", "dau", "trong", "của", "cua", "này", "nay", "đó", "do", "xem", "coi",
    }
    m_named = re.search(
        r"""\b(?:(?:find|locate|search(?:\s+for)?|look\s+for|where\s+is|tìm(?:\s+kiếm)?|tim(?:\s+kiem)?|kiếm|kiem)(?:\s+(?:giúp|giup|cho|hộ|ho))?(?:\s+(?:tôi|toi|mình|minh|em|me))?(?:\s+(?:the|a|an))?(?:\s+(?:file|tệp|tep|folder|thư\s+mục|thu\s+muc|directory))(?:\s+(?:có\s+tên(?:\s+là)?|co\s+ten(?:\s+la)?|mang\s+tên|mang\s+ten|tên\s+là|ten\s+la|tên|ten|named|called))?|(?:file|tệp|tep|folder|thư\s+mục|thu\s+muc|directory)\s+(?:có\s+tên(?:\s+là)?|co\s+ten(?:\s+la)?|mang\s+tên|mang\s+ten|tên\s+là|ten\s+la|named|called)|(?:tìm(?:\s+kiếm)?|tim(?:\s+kiem)?|kiếm|kiem)\s+(?:giúp|giup|cho)\s+(?:tôi|toi|mình|minh)\s+(?:xem\s+)?|(?:where\s+is|locate)\s+(?:the\s+)?)\s*['"`]?([A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)*)['"`]?""",
        raw_head,
        re.IGNORECASE,
    )
    if not m_named:
        m_named = re.search(
            r"""\b(?:(?:file|tệp|tep|folder|thư\s+mục|thu\s+muc|directory)\s+)?['"`]?([A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)*)['"`]?\s+(?:nằm\s+ở\s+đâu|nam\s+o\s+dau|ở\s+đâu|o\s+dau)\b""",
            raw_head,
            re.IGNORECASE,
        )
    if m_named:
        cand_name = m_named.group(1).strip().rstrip(".,;!?")
        if cand_name and cand_name.lower() not in _stop_targets:
            try:
                return str(resolve_candidate_path(cand_name, last_dir=last_dir_str))
            except ToolError:
                return cand_name

    # 5. Match against actual child entries in lastDirectory and $HOME
    search_roots = []
    if last_dir and last_dir.is_dir():
        search_roots.append(last_dir)
    if home.is_dir() and home not in search_roots:
        search_roots.append(home)
    desktop = home / "Desktop"
    if desktop.is_dir() and desktop not in search_roots:
        search_roots.append(desktop)

    raw_lower = raw.lower()
    best_match = ""
    best_len = 0
    for root_dir in search_roots:
        try:
            for child in root_dir.iterdir():
                cname = child.name
                if len(cname) < 2 or cname in (".", ".."):
                    continue
                clower = cname.lower()
                if clower in ("chat", "test", "file", "files", "list", "read", "edit", "run"):
                    continue
                pattern = r"(?:^|[\s'\"`/])" + re.escape(clower) + r"(?:$|[\s'\"`.,;!?/])"
                if re.search(pattern, raw_lower):
                    if len(cname) > best_len:
                        best_match = str(child.resolve(strict=False))
                        best_len = len(cname)
        except OSError:
            continue
    if best_match:
        return best_match

    # 6. Well-known user directories even if not yet created
    m_folder = re.search(
        r"\b(Desktop|Documents|Downloads|Music|Pictures|Videos|Public|Templates|Shared_Documents|Projects)\b",
        raw,
        re.IGNORECASE,
    )
    if m_folder:
        return str(home / m_folder.group(1))
    return ""


def _resolve_conversational_target(prompt: str, session_ctx: dict, expect_dir: bool = False) -> tuple[str, list[str]]:
    """Resolve explicit path or conversational anaphora ('tệp đó', 'thư mục này', 'dự án vừa mở')."""
    explicit = _extract_path_from_text(prompt, session_ctx)
    if explicit:
        p = Path(explicit).expanduser()
        if not p.is_absolute():
            last_dir = session_ctx.get("lastDirectory") or str(Path.home())
            cand = Path(last_dir) / p
            if cand.exists() or cand.is_symlink():
                return str(cand.resolve(strict=False)), []
        return str(p), []

    folded = _fold_ascii(prompt)
    raw_last_file = str(session_ctx.get("lastFile") or "")
    if (".obsidian/" in raw_last_file or raw_last_file.endswith("01_Core.css")) and "01_core.css" not in folded and ".obsidian" not in folded:
        raw_last_file = ""
    raw_last_dir = str(session_ctx.get("lastDirectory") or "")
    if ".obsidian" in raw_last_dir and ".obsidian" not in folded and "01_core.css" not in folded:
        raw_last_dir = ""
    candidates = [
        str(c)
        for c in (session_ctx.get("recentCandidates") or [])
        if c and not ((".obsidian/" in str(c) or str(c).endswith("01_Core.css")) and "01_core.css" not in folded and ".obsidian" not in folded)
    ]

    if not expect_dir and candidates:
        if any(k in folded for k in ("dau tien", "so 1", "thu nhat", "first", "#1")):
            return candidates[0], []
        if len(candidates) >= 2 and any(k in folded for k in ("thu hai", "so 2", "second", "#2")):
            return candidates[1], []
        for cand in candidates:
            if Path(cand).name.lower() in folded:
                return cand, []

    if expect_dir or any(
        k in folded
        for k in (
            "thu muc nay", "thu muc do", "thu muc vua mo", "du an vua mo", "du an nay",
            "this folder", "that folder", "this directory", "that project", "current project",
            "list files", "list all", "list folders", "show files", "show all",
            "liet ke", "xem tat ca", "xem het",
        )
    ):
        target_dir = raw_last_dir or session_ctx.get("lastProject") or ""
        if target_dir:
            return target_dir, []
        return str(Path.home()), []

    is_search_like = bool(
        re.search(
            r"\b(?:find|locate|where\s+is|search\s+for|look\s+for|tim\s+file|tim\s+tep|tim\s+kiem|kiem\s+file|kiem\s+tep|nam\s+o\s+dau|o\s+dau)\b",
            folded,
        )
    )
    anaphora_keys = (
        ("tep do", "tep nay", "tep vua nhac", "tep vua doc", "tep vua mo", "file do", "file nay", "that file", "this file")
        if is_search_like
        else ("tep do", "tep nay", "tep vua nhac", "tep vua doc", "tep vua mo", "file do", "file nay", "that file", "this file", "the file")
    )
    if any(k in folded for k in anaphora_keys):
        if raw_last_file:
            return raw_last_file, []
        if len(candidates) > 1:
            return "", candidates
        if len(candidates) == 1:
            return candidates[0], []

    if len(candidates) > 1 and not raw_last_file and not expect_dir:
        return "", candidates

    if expect_dir:
        return raw_last_dir or str(Path.home()), []
    return raw_last_file or raw_last_dir or str(Path.home()), []


_ATTACHMENT_CACHE: dict[tuple, dict] = {}


def resolve_file_attachments_and_mentions(
    prompt: str,
    attached_files: list | None = None,
    session_ctx: dict | None = None,
    companion_root: Path | None = None,
    max_chars_per_file: int = 8000,
) -> dict:
    """Resolve attached file paths and inline `@file` mentions into extracted Markdown context."""
    ctx = session_ctx or {}
    last_dir = str(ctx.get("lastDirectory") or ctx.get("lastProject") or Path.home())
    comp_root = Path(companion_root).resolve(strict=False) if companion_root else Path(__file__).resolve().parents[2]
    search_dirs: list[Path] = []
    for cand_dir in (last_dir, ctx.get("lastProject"), str(comp_root), str(Path.home())):
        if cand_dir:
            dp = Path(str(cand_dir)).expanduser().resolve(strict=False)
            if dp.is_dir() and dp not in search_dirs:
                search_dirs.append(dp)

    candidate_paths: list[Path] = []
    seen_str: set[str] = set()

    home_dir = Path.home().resolve(strict=False)

    def _safe_resolved_attachment(raw_p: Path, *, check_sensitive: bool = False) -> Path | None:
        resolved = raw_p.resolve(strict=False)
        if is_symlink_raw(raw_p, root_dir=home_dir):
            if not (resolved == home_dir or resolved.is_relative_to(home_dir)):
                return None
            if is_forbidden_path(resolved) or is_sensitive_path(resolved):
                return None
        if not resolved.is_file() or is_forbidden_path(resolved):
            return None
        if check_sensitive and (is_sensitive_path(raw_p) or is_sensitive_path(resolved)):
            return None
        return resolved

    for raw_f in (attached_files or []):
        f_str = str(raw_f or "").strip()
        if f_str.startswith("file://"):
            f_str = f_str[7:]
        if not f_str:
            continue
        raw_p = Path(f_str).expanduser()
        if not raw_p.is_absolute():
            raw_p = Path(last_dir) / raw_p
        p = _safe_resolved_attachment(raw_p)
        if p is not None and str(p) not in seen_str:
            seen_str.add(str(p))
            candidate_paths.append(p)

    # Extract inline @file and @context mentions (e.g. @selection, @clipboard, @clip, @screen, @pocket, @git-diff, @files, @README.md)
    raw_prompt = str(prompt or "")
    missing_mentions: list[str] = []
    special_mention_sections: list[str] = []
    seen_special: set[str] = set()
    for m in re.finditer(r"(?:^|(?<=\s))@((?:~/|/|\./|\.\./)?[A-Za-z0-9_.\-:]+(?:/[A-Za-z0-9_.\-]+)*)", raw_prompt):
        token = m.group(1).rstrip(".,;:!?)]}\"'`")
        if not token or len(token) < 2:
            continue
        tok_low = token.lower()
        if tok_low in ("selection", "clipboard", "screen", "pocket", "git-diff", "files", "selected", "split", "trash") or re.match(r"^clip(?::\d+)?$", tok_low):
            if tok_low in seen_special:
                continue
            seen_special.add(tok_low)
            try:
                import desktop_control
                import native_host_bridge
                if tok_low == "selection":
                    sel_info = desktop_control.primary_selection_get()
                    sel_txt = str(sel_info.get("text") or ctx.get("primarySelection") or "").strip()[:3200]
                    special_mention_sections.append(
                        f"### Highlighted Selection (`@selection`)\n```text\n{sel_txt or '(No active primary selection text)'}\n```"
                    )
                elif tok_low == "clipboard":
                    clip_info = desktop_control.clipboard_get()
                    clip_txt = str(clip_info.get("text") or "").strip()[:3200]
                    special_mention_sections.append(
                        f"### Clipboard (`@clipboard`)\n```text\n{clip_txt or '(Clipboard is empty)'}\n```"
                    )
                elif tok_low == "clip" or tok_low.startswith("clip:"):
                    c_hist = native_host_bridge.clipboard_history(limit=10)
                    if ":" in tok_low:
                        c_idx = max(1, int(tok_low.split(":", 1)[1])) - 1
                        if 0 <= c_idx < len(c_hist):
                            decoded = native_host_bridge.clipboard_decode(c_hist[c_idx]["id"]) or c_hist[c_idx]["preview"]
                            special_mention_sections.append(
                                f"### Clipboard Entry (`@{tok_low}`)\n```text\n{decoded[:3200]}\n```"
                            )
                        else:
                            special_mention_sections.append(f"### Clipboard Entry (`@{tok_low}`)\n(Entry index out of range; {len(c_hist)} stored)")
                    else:
                        c_lines = [f"- `@clip:{i}` (`{e['id']}`): {e['preview']}" for i, e in enumerate(c_hist, start=1)]
                        special_mention_sections.append(
                            "### Clipboard History (`@clip`)\n" + ("\n".join(c_lines) if c_lines else "(Clipboard history is empty)")
                        )
                elif tok_low == "screen":
                    win_info = desktop_control.manage_desktop("list_windows")
                    win_lines = win_info.get("lines") or [win_info.get("summary") or "(No active window info)"]
                    special_mention_sections.append(
                        "### Active Screen / Windows (`@screen`)\n```text\n"
                        + "\n".join(str(x) for x in win_lines[:12])
                        + "\n```"
                    )
                elif tok_low == "pocket":
                    p_items = pocket_store.dispatch({"version": 1, "consent": True, "action": "list"}).get("items", [])
                    p_lines = []
                    for item in p_items[:6]:
                        raw_ip = Path(str(item.get("path") or ""))
                        p_lines.append(f"- `{item.get('name')}` (`{raw_ip}`)")
                        ip = _safe_resolved_attachment(raw_ip, check_sensitive=True)
                        if ip is not None and str(ip) not in seen_str:
                            seen_str.add(str(ip))
                            candidate_paths.append(ip)
                    special_mention_sections.append(
                        "### Pocket Items (`@pocket`)\n" + ("\n".join(p_lines) if p_lines else "(Pocket is currently empty)")
                    )
                elif tok_low == "git-diff":
                    import subprocess
                    git_dir = str(ctx.get("lastDirectory") or ctx.get("lastProject") or comp_root)
                    st_res = subprocess.run(
                        ["git", "-C", git_dir, "status", "--short"],
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3.0, check=False, text=True
                    )
                    df_res = subprocess.run(
                        ["git", "-C", git_dir, "diff", "--stat", "HEAD"],
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3.0, check=False, text=True
                    )
                    git_out = ((st_res.stdout or "").strip() + "\n" + (df_res.stdout or "").strip()).strip()[:3200]
                    special_mention_sections.append(
                        f"### Workspace Git Diff (`@git-diff` in `{git_dir}`)\n```diff\n{git_out or '(Working tree clean)'}\n```"
                    )
                elif tok_low in ("files", "selected", "split", "trash"):
                    import alis_files_bridge
                    snap_files = ((_tctx().current_turn_live_snapshot or {}).get("files") or {})
                    if not snap_files:
                        snap_files = (alis_local_bridge.load_live_snapshot().get("files") or {})
                    cur_dir = str(snap_files.get("currentPath") or ctx.get("lastDirectory") or os.path.expanduser("~"))
                    sec_dir = str(snap_files.get("secondaryPath") or "")
                    sel_paths = list(snap_files.get("selectedPaths") or [])
                    if tok_low == "files":
                        lst = alis_files_bridge.dispatch("list", {"path": cur_dir})
                        names = [
                            f"{'[DIR] ' if e.get('is_dir') else ''}{e.get('name')} ({e.get('size_label') or ''})"
                            for e in (lst.get("entries") or [])[:16]
                        ]
                        special_mention_sections.append(
                            f"### Alis Files (`@files` in `{cur_dir}`)\n"
                            + ("\n".join(f"- {n}" for n in names) if names else "(Directory empty)")
                        )
                    elif tok_low == "selected":
                        sel_lines = []
                        for sp in sel_paths[:6]:
                            sel_lines.append(f"- `{sp}`")
                            rp = _safe_resolved_attachment(Path(str(sp)), check_sensitive=True)
                            if rp is not None and rp.is_file() and str(rp) not in seen_str:
                                seen_str.add(str(rp))
                                candidate_paths.append(rp)
                        special_mention_sections.append(
                            "### Alis Files Selection (`@selected`)\n"
                            + ("\n".join(sel_lines) if sel_lines else "(No files currently selected in Alis Files)")
                        )
                    elif tok_low == "split":
                        p1 = alis_files_bridge.dispatch("list", {"path": cur_dir})
                        split_on = bool(snap_files.get("splitOpen"))
                        lines_sp = [f"Primary: `{cur_dir}` ({len(p1.get('entries') or [])} items)"]
                        if split_on and sec_dir:
                            p2 = alis_files_bridge.dispatch("list", {"path": sec_dir})
                            lines_sp.append(f"Secondary: `{sec_dir}` ({len(p2.get('entries') or [])} items)")
                        else:
                            lines_sp.append("Secondary: (Split view closed)")
                        special_mention_sections.append("### Alis Files Split Panes (`@split`)\n" + "\n".join(f"- {x}" for x in lines_sp))
                    elif tok_low == "trash":
                        trash_dir = os.path.expanduser("~/.local/share/Trash/files")
                        tr = alis_files_bridge.dispatch("list", {"path": trash_dir}) if os.path.isdir(trash_dir) else {"entries": []}
                        tr_entries = tr.get("entries") or []
                        tr_lines = [f"- `{e.get('name')}` ({e.get('size_label') or ''})" for e in tr_entries[:12]]
                        special_mention_sections.append(
                            f"### Alis Files Trash (`@trash`, {len(tr_entries)} item(s))\n"
                            + ("\n".join(tr_lines) if tr_lines else "(Trash is empty)")
                        )
            except Exception:
                pass
            continue
        resolved_match: Path | None = None
        if token.startswith(("~/", "/", "./", "../")):
            raw_cand = Path(token).expanduser()
            if not raw_cand.is_absolute():
                raw_cand = Path(last_dir) / raw_cand
            resolved_match = _safe_resolved_attachment(raw_cand, check_sensitive=True)
        else:
            for sdir in search_dirs:
                raw_cand = sdir / token
                cand = _safe_resolved_attachment(raw_cand, check_sensitive=True)
                if cand is not None:
                    resolved_match = cand
                    break
        if resolved_match:
            if str(resolved_match) not in seen_str:
                seen_str.add(str(resolved_match))
                candidate_paths.append(resolved_match)
        elif (
            "/" in token
            or "." in token
            or token.lower() in {
                "makefile",
                "dockerfile",
                "pkgbuild",
                "readme",
                "license",
                "copying",
                "justfile",
                "cmakelists",
                "vagrantfile",
                "procfile",
                "gemfile",
                "rakefile",
                "caddyfile",
                "jenkinsfile",
            }
        ) and token not in missing_mentions:
            missing_mentions.append(token)

    cache_key = (
        tuple(
            (str(p), int(p.stat().st_mtime_ns) if p.exists() else 0)
            for p in candidate_paths[:8]
        ),
        tuple(missing_mentions[:8]),
        int(max_chars_per_file),
    )
    if not seen_special and cache_key in _ATTACHMENT_CACHE:
        cached = _ATTACHMENT_CACHE[cache_key]
        return {
            "files": [dict(f) for f in cached.get("files", [])],
            "missingMentions": list(cached.get("missingMentions", [])),
            "contextBlock": str(cached.get("contextBlock", "")),
            "contextMarkdown": str(cached.get("contextMarkdown", "")),
        }

    binary_doc_exts = {".pdf", ".docx", ".xlsx", ".pptx", ".odt", ".epub"}
    files_out: list[dict] = []
    context_sections: list[str] = list(special_mention_sections)
    for p in candidate_paths[:8]:
        ext_lower = p.suffix.lower()
        try:
            content = rag_store.extract_document_markdown(p, max_chars=max_chars_per_file)
        except Exception:
            content = ""
        if not content and ext_lower not in binary_doc_exts:
            try:
                raw_txt = p.read_text(encoding="utf-8", errors="replace")[:max_chars_per_file]
                if "\x00" not in raw_txt[:512]:
                    content = raw_txt
            except OSError:
                content = ""
        snippet = content.replace("\x00", "").strip()[:max_chars_per_file]
        if not snippet and ext_lower in binary_doc_exts:
            snippet = f"(No extractable text found in `{p.name}`)"
        files_out.append({
            "path": str(p),
            "name": p.name,
            "ext": ext_lower,
            "content": snippet,
            "charCount": len(snippet),
        })
        if snippet:
            context_sections.append(f"### Attached File: `{p.name}` (`{p}`)\n```markdown\n{snippet[:3200]}\n```")

    if missing_mentions:
        missing_str = ", ".join(f"`@{tok}`" for tok in missing_mentions[:8])
        context_sections.append(
            f"### Missing Mentioned File(s)\n"
            f"WARNING: The following `@file` mention(s) do NOT exist on disk in the active workspace or search directories: {missing_str}. "
            f"Do NOT fabricate, guess, or invent their contents; state clearly that the file was not found."
        )

    joined_block = "\n\n".join(context_sections)
    missing_out = list(missing_mentions[:8])
    if not seen_special:
        if len(_ATTACHMENT_CACHE) > 32:
            _ATTACHMENT_CACHE.clear()
        _ATTACHMENT_CACHE[cache_key] = {
            "files": [dict(f) for f in files_out],
            "missingMentions": list(missing_out),
            "contextBlock": joined_block,
            "contextMarkdown": joined_block,
        }
    return {
        "files": [dict(f) for f in files_out],
        "missingMentions": missing_out,
        "contextBlock": joined_block,
        "contextMarkdown": joined_block,
    }


def _match_screen_observe_intent(folded: str, lang: str) -> dict | None:
    """Detect screen/screenshot observation intent without colliding with 'screen time' telemetry."""
    scrubbed = re.sub(r"\b(?:screen\s*time|thoi gian su dung may|thoi gian dung may)\b", " ", str(folded or ""))
    m_main = re.search(
        r"\b(?:xem man hinh|doc man hinh|nhin man hinh|quet man hinh|kiem tra man hinh|chup man hinh|chup anh man hinh|chup lai man hinh|thay man hinh|thay gi tren man hinh|nhin thay man hinh|doc cua so|cua so hien tai|ung dung dang mo|man hinh dang co gi|tren man hinh|trong anh chup|trong buc anh|mat va tay|scan screen|scan window|what is on my screen|what is on the screen|what do you see|what can you see|what you can see|describe.*screen\s*shot|describe.*screen|can you see.*screen|can you see now|see my screen|see the screen|see things on.*screen|anything on.*screen|on my screen|on the screen|in the screen\s*shot|from the screen\s*shot|about the screen\s*shot|inside the screen\s*shot|read the screen|read current window|inspect active window|look at my screen|take(?:\s+a)?\s+screen\s*shot|capture screen|screen\s*shot|eyes and hands|use your eyes|set of mark|annotate som|danh so phan tu)\b",
        scrubbed,
    )
    m_head = re.match(r"^(?:/agent\s+|/)?(?:access\s+)?(?:screen|scan|window|app|desktop\s+app|eyes|screen\s*shot|som)\b", scrubbed)
    m = m_main or m_head
    if not m:
        return None
    wants_shot = bool(
        re.search(r"\b(?:chup man hinh|chup anh man hinh|chup lai man hinh|take(?:\s+a)?\s+screen\s*shot|capture screen|screen\s*shot|set of mark|annotate som|som)\b", scrubbed)
        or re.match(r"^(?:/agent\s+|/)?(?:screen\s*shot|som)\b", scrubbed)
    )
    wants_som = bool(re.search(r"\b(?:set of mark|annotate som|som|danh so phan tu)\b", scrubbed))
    return {"kind": "screen_observe", "captureScreenshot": wants_shot, "annotateSom": wants_som, "language": lang, "pos": m.start()}


def classify_intent(prompt: str, session_ctx: dict | None = None) -> dict:
    """Classify a single-chatbox user prompt without requiring command prefixes."""
    ctx = session_ctx or {}
    raw = str(prompt or "").strip()
    lang = detect_language(raw)
    folded = _fold_ascii(raw)

    if not raw:
        return {"kind": "chat", "language": lang}

    if is_stop_or_cancel(raw):
        return {"kind": "stop", "language": lang}

    if is_hypothetical_or_negated(raw):
        return {"kind": "hypothetical_or_negated", "language": lang}

    # Check if awaiting sudo password for a system path operation (unless user starts a new slash command)
    if ctx.get("pendingSudoOp") and not raw.startswith("/"):
        return {"kind": "sudo_password_reply", "language": lang}

    # Check if there is a pending clarification in session_ctx (unless user starts a new slash command)
    if ctx.get("pendingClarification") and not raw.startswith("/"):
        p_clar = ctx.get("pendingClarification") or {}
        if str(p_clar.get("kind") or "") == "plan_followup":
            p_opts = p_clar.get("options") if isinstance(p_clar.get("options"), list) else []
            if re.match(r"^(?:#|option\s+|lua chon\s+|y\s+|idea\s+|chon\s+|phuong an\s+)?[1-3](?:\s*[.)])?$", folded) or any(
                isinstance(o, dict)
                and (
                    (o.get("label") and raw.lower() == str(o["label"]).strip().lower())
                    or (o.get("value") and raw.lower() == str(o["value"]).strip().lower())
                )
                for o in p_opts
            ):
                return {"kind": "clarification_reply", "language": lang}
        else:
            return {"kind": "clarification_reply", "language": lang}

    perm_state = inspect_permissions()
    if perm_state.get("latestPending") or ctx.get("pendingDeletePath") or ctx.get("pendingMemoryForget") or ctx.get("pendingClientAction") or ctx.get("pendingDesktopControl") or str(ctx.get("pendingConfirmId") or "").strip():
        latest = perm_state.get("latestPending")
        if latest and latest.get("actionKind") == "system_sudo_op" and not raw.startswith("/"):
            return {"kind": "sudo_password_reply", "language": lang}
        decision = classify_confirmation_response(raw)
        if decision:
            return {"kind": "confirmation_response", "decision": decision, "language": lang}

    if is_resume_command(raw):
        return {"kind": "resume", "language": lang}

    # Budget adjustment via prompt
    m_budget = re.search(r"(?:gioi han|toi da|max turns|limit|budget)\s*(?:la|to|:)?\s*(\d+)\s*(?:vong|luot|turns|steps|phut|minutes)", folded)
    if m_budget:
        val = int(m_budget.group(1))
        is_minutes = any(w in folded for w in ("phut", "minute", "minutes"))
        return {
            "kind": "adjust_budget",
            "value": val,
            "unit": "minutes" if is_minutes else "turns",
            "language": lang,
        }

    # Permission management via prompt or `/permissions`
    if re.match(r"^/permissions?\b", folded):
        if any(w in folded for w in ("revoke", "thu hoi", "xoa", "clear")):
            return {"kind": "permission_manage", "subkind": "revoke", "language": lang}
        if any(w in folded for w in ("grant", "allow", "cap")):
            return {"kind": "permission_manage", "subkind": "grant", "language": lang}
        return {"kind": "permission_manage", "subkind": "inspect", "language": lang}
    if any(k in folded for k in ("xem quyen", "quyen hien tai", "kiem tra quyen", "list permissions", "show permissions", "what permissions")):
        return {"kind": "permission_manage", "subkind": "inspect", "language": lang}
    if re.search(r"\b(?:thu hoi quyen|xoa quyen|tat quyen|revoke permission|revoke all permissions|clear permissions)\b", folded):
        return {"kind": "permission_manage", "subkind": "revoke", "language": lang}
    if re.search(r"\b(?:cap quyen|cho phep truy cap|grant permission|allow access to)\b", folded):
        return {"kind": "permission_manage", "subkind": "grant", "language": lang}

    # Rule management via prompt or `/rules` / `/rule`
    if re.match(r"^/rules?\b", folded):
        rest_rule = re.sub(r"^/rules?\b\s*", "", folded).strip()
        if not rest_rule or rest_rule in ("list", "show", "status", "xem", "danh sach"):
            return {"kind": "rule_manage", "subkind": "list", "language": lang}
        if rest_rule.startswith(("reset", "default", "khoi phuc", "mac dinh")):
            return {"kind": "rule_manage", "subkind": "reset", "language": lang}
        if any(w in rest_rule.split()[:2] for w in ("disable", "delete", "remove", "stop", "tat", "xoa", "huy")):
            return {"kind": "rule_manage", "subkind": "disable", "language": lang}
        return {"kind": "rule_manage", "subkind": "create", "language": lang}
    if any(k in folded for k in ("danh sach quy tac", "xem quy tac", "cac quy tac", "list rules", "show rules", "active rules")):
        return {"kind": "rule_manage", "subkind": "list", "language": lang}
    if re.search(r"\b(?:tat quy tac|xoa quy tac|huy quy tac|disable rule|delete rule|remove rule|stop all rules)\b", folded):
        return {"kind": "rule_manage", "subkind": "disable", "language": lang}
    if re.search(r"\b(?:tao quy tac|them quy tac|khi su kien|khi bat dau|sau khi ket thuc focus|moi ngay luc|create rule|when planner|when focus ends|every day at)\b", folded):
        return {"kind": "rule_manage", "subkind": "create", "language": lang}

    # Structured User Profile management via `/profile` or explicit natural-language cues
    if re.match(r"^/profiles?\b", folded) or re.search(
        r"\b(?:user profile preferences|my user profile|show my profile|refresh my profile|ho so nguoi dung|ho so ca nhan|xem ho so|lam moi ho so)\b",
        folded,
    ):
        return {"kind": "profile_manage", "language": lang}

    # Memory management via prompt or `/memory`
    if re.match(r"^/memor(?:y|ies)\b", folded):
        if any(w in folded for w in ("forget", "delete", "remove", "clear", "quen", "xoa")):
            return {"kind": "memory_manage", "subkind": "forget", "language": lang}
        if any(w in folded for w in ("save", "add", "remember", "luu", "nho", "ghi")):
            return {"kind": "memory_manage", "subkind": "save", "language": lang}
        return {"kind": "memory_manage", "subkind": "list", "language": lang}
    if re.search(r"^(?:hay\s+|vui long\s+|please\s+)?(?:nho rang|ghi nho|luu vao bo nho|remember that|save to memory|please remember)\b", folded):
        return {"kind": "memory_manage", "subkind": "save", "language": lang}
    if re.search(r"\b(?:xem bo nho|xem cac ghi nho|nhung gi ban nho|list memories|show memories|what do you remember)\b", folded):
        return {"kind": "memory_manage", "subkind": "list", "language": lang}
    if re.search(r"^(?:hay\s+|vui long\s+|please\s+)?(?:quen ghi nho|xoa ghi nho|forget memory|delete memory)\b", folded):
        return {"kind": "memory_manage", "subkind": "forget", "language": lang}

    # Pocket management via prompt or `/pocket`
    if re.match(r"^/pocket\b", folded) or re.search(r"\b(?:trong pocket|tep trong pocket|xem pocket|them .* vao pocket|bo .* khoi pocket|pocket files|in pocket|add .* to pocket|remove .* from pocket)\b", folded):
        return {"kind": "pocket_manage", "language": lang}

    # Local Offline Voice I/O (`/tts`, `/speak`, `/listen`, `/stt`)
    if re.match(r"^/(?:tts|speak|listen|stt)\b", folded) or re.search(
        r"\b(?:doc to|phat am|noi cau|doc bang giong noi|ghi am giong noi|nhan dien giong noi|chuyen giong noi thanh van ban|read aloud|speak aloud|text to speech|speech to text|voice input|transcribe audio)\b",
        folded,
    ):
        v_sub = "status"
        if re.match(r"^/(?:tts|speak)\b", folded) or re.search(r"\b(?:tts|speak|doc to|phat am|noi cau|doc bang giong noi|read aloud|speak aloud|text to speech)\b", folded):
            v_sub = "tts"
        elif re.match(r"^/(?:stt|listen)\b", folded) or re.search(r"\b(?:stt|listen|ghi am|nhan dien giong noi|chuyen giong noi|speech to text|voice input|transcribe)\b", folded):
            v_sub = "stt"
        return {"kind": "voice_task", "subkind": v_sub, "language": lang}

    # Hermes Self-Learning, Workflow Adaptation & Agent Skills (`SKILL.md`)
    if (
        re.match(r"^(?:/skills?|skills?|/learn|/workflow|/reflect|/graphify|/ponytail|/docx|/pdf|/xlsx)\b", folded)
        or re.search(
            r"\b(?:danh sach skill|danh sach ky nang|xem skill|xem ky nang|cac skill|cac ky nang|chay skill|dung skill|dung ky nang|tao skill|tao ky nang|xoa skill|bat skill|tat skill|cap nhat skill|dieu chinh skill|chinh sua skill|bo sung skill|tu hoc|hoc quy trinh|luu quy trinh|dieu chinh quy trinh|rut kinh nghiem|list skills|show skills|run skill|use skill|create skill|delete skill|enable skill|disable skill|patch skill|update skill|learn skill|learn workflow|adapt workflow|self-learn|workflow reflections|system-diagnostics|code-assistant|rag-researcher|focus-planner|screen-copilot|desktop-organizer|window-workspace-layout|git-daily-brief|system-tuner|clipboard-transformer|niri-wm|quickshell-qml|arch-linux|graphify|ponytail)\b",
            folded,
        )
    ):
        if re.match(r"^/graphify\b", folded):
            return {"kind": "skill_manage", "directSkill": "graphify", "language": lang}
        if re.match(r"^/ponytail\b", folded):
            return {"kind": "skill_manage", "directSkill": "ponytail", "language": lang}
        if re.match(r"^/docx\b", folded):
            return {"kind": "skill_manage", "directSkill": "docx", "language": lang}
        if re.match(r"^/pdf\b", folded):
            return {"kind": "skill_manage", "directSkill": "pdf", "language": lang}
        if re.match(r"^/xlsx\b", folded):
            return {"kind": "skill_manage", "directSkill": "xlsx", "language": lang}
        return {"kind": "skill_manage", "language": lang}

    # Direct `/<skill-name>` slash invocation for any installed/learned skill
    if raw.startswith("/") and len(raw) > 1:
        first_cmd = raw[1:].split()[0].strip().lower()
        if first_cmd:
            try:
                for sk in skill_store.list_skills():
                    if sk.get("enabled", True) and sk["name"].lower() == first_cmd:
                        return {"kind": "skill_manage", "directSkill": sk["name"], "language": lang}
            except Exception:
                pass

    # GUI action (Set-of-Mark `/som click <id>`, `@eN` semantic AT-SPI ref click/fill/focus & window focus) before `screen_observe`
    if (
        re.match(r"^(?:/agent\s+|/)?som\s+(?:click|bam|nhan|fill|type|set_text|focus|focus_element|atspi_action)\b", folded)
        or re.search(r"\b(?:chuyen sang cua so|focus window|focus cua so|kiem tra cua so|som click|click mark|bam vao mark|click button|bam nut|fill element|focus element|atspi_action)\b", folded)
        or re.search(r"\b(?:click|bam|nhan|fill|set_text|type|nhap|dien|focus|focus_element|atspi_action)\s+(?:vao\s+|into\s+|on\s+)?(?:\[\d+\]|@e\d+\b)", folded)
    ):
        is_fill_sub = bool(
            re.match(r"^(?:/agent\s+|/)?som\s+(?:fill|type|set_text)\b", folded)
            or re.search(r"\b(?:fill|set_text|type|nhap|dien)\s+(?:vao\s+|into\s+)?(?:\[\d+\]|@e\d+\b)", folded)
            or re.search(r"\bfill\s+element\b", folded)
        )
        is_focus_sub = bool(
            re.match(r"^(?:/agent\s+|/)?som\s+focus(?:_element)?\b", folded)
            or re.search(r"\bfocus(?:_element)?\s+(?:vao\s+|on\s+)?(?:\[\d+\]|@e\d+\b)", folded)
            or re.search(r"\bfocus\s+element\b", folded)
        )
        is_atspi_sub = bool(
            re.match(r"^(?:/agent\s+|/)?som\s+atspi_action\b", folded)
            or re.search(r"\batspi_action\b", folded)
        )
        is_som_sub = bool(
            is_atspi_sub
            or re.match(r"^(?:/agent\s+|/)?som\s+(?:click|bam|nhan)\b", folded)
            or re.search(r"\b(?:som click|click mark|bam vao mark|click button|bam nut)\b", folded)
            or re.search(r"\b(?:click|bam|nhan)\s+(?:vao\s+|on\s+)?(?:\[\d+\]|@e\d+\b)", folded)
        )
        subkind = (
            "fill"
            if is_fill_sub
            else (
                "focus_element"
                if is_focus_sub
                else ("atspi_action" if is_atspi_sub else ("som_click" if is_som_sub else "window"))
            )
        )
        return {"kind": "gui_action", "subkind": subkind, "language": lang}

    if domain_rag.is_config_check_query(raw):
        return {"kind": "rag_query", "subkind": "check_config", "language": lang}
    if domain_rag.is_domain_concept_or_command_query(raw):
        return {"kind": "rag_query", "subkind": "domain_concepts", "language": lang}
    if domain_rag.is_domain_capability_query(raw):
        return {"kind": "rag_query", "subkind": "domain_capability", "language": lang}

    # Live Alis service telemetry, smart service controls & Nexus Vault knowledge + Compound Multi-Intent Orchestration
    if not raw.startswith("/"):
        local_subs = alis_local_bridge.detect_all_alis_local_intents(raw)
        screen_sub = _match_screen_observe_intent(folded, lang)
        combined: list[dict] = []
        seen_keys: set[tuple[str, str]] = set()
        candidates = list(local_subs) + ([screen_sub] if screen_sub else [])
        for cand in sorted(candidates, key=lambda item: int(item.get("pos") or 0)):
            sk = str(cand.get("kind") or "")
            skey = (sk, str(cand.get("topic") or cand.get("action") or cand.get("subkind") or ""))
            if not sk or skey in seen_keys:
                continue
            seen_keys.add(skey)
            clean_sub = {k: v for k, v in cand.items() if k != "pos"}
            clean_sub.setdefault("language", lang)
            combined.append(clean_sub)
            if len(combined) >= 4:
                break
        if len(combined) >= 2:
            return {"kind": "compound_task", "subtasks": combined, "language": lang}

    alis_intent = alis_local_bridge.detect_alis_local_intent(raw)
    if isinstance(alis_intent, dict) and alis_intent.get("kind"):
        alis_intent.setdefault("language", lang)
        return alis_intent

    # Screen / window observation (including Set-of-Mark `/som` screenshot)
    screen_only = _match_screen_observe_intent(folded, lang)
    if screen_only:
        screen_only.pop("pos", None)
        return screen_only

    # Standalone Companion /swarm subagent orchestration (Board / Members / Graph)
    if re.match(r"^/swarm\b", folded):
        return {"kind": "swarm_task", "language": lang}

    # Coding / LSP / repo map / test execution / structured planning (`/plan`)
    if re.match(r"^/(?:clarify|grill-me|grill|ask)\b", folded):
        return {"kind": "clarify_task", "language": lang}
    if re.match(r"^/plan\s*$", folded):
        return {"kind": "clarify_task", "subkind": "plan", "language": lang}
    if (
        re.match(r"^/plan\b", folded)
        or re.search(r"\b(?:lap ke hoach|len ke hoach|thiet ke ke hoach|implementation plan|create a plan|make a plan|build a plan|help me plan)\b", folded)
        or re.search(r"(?:^|\b(?:please|can you|could you|help me|i want to|i need to|we need to|lets|let's|and)\s+)plan\s+(?:a|an|my|the|our|for)\b", folded)
    ):
        return {"kind": "code_task", "subkind": "plan", "language": lang}
    if re.match(r"^/tests?\b", folded) or re.search(r"\b(?:chay kiem tra|chay test|run tests|run project tests|test du an)\b", folded):
        return {"kind": "code_task", "subkind": "run_tests", "language": lang}
    if re.match(r"^/diagnostics?\b", folded) or re.search(r"\b(?:kiem tra loi|diagnostics|lsp|sua loi trong du an|fix error in project|check errors in)\b", folded):
        return {"kind": "code_task", "subkind": "diagnostics_or_fix", "language": lang}
    if re.search(r"\b(?:tim symbol|tim ham|tim dinh nghia|tim tham chieu|find symbol|find definition|find references|search code|cau truc du an|repo map)\b", folded):
        return {"kind": "code_task", "subkind": "symbol_or_search", "language": lang}

    # Knowledge / RAG search & source management
    if (
        re.match(r"^(?:/rag|rag)\b", folded)
        or re.search(
            r"\b(?:tim trong tai lieu|theo tai lieu|tai lieu companion|shader validation|portal travel|search docs|in the documentation|tra cuu rag|tim trong rag|nguon rag|them vao rag|xoa khoi rag|search rag|rag sources|add to rag|remove from rag|knowledge base)\b",
            folded,
        )
    ):
        return {"kind": "rag_query", "language": lang}

    # MCP (Model Context Protocol) server, tool & resource management
    if (
        re.match(r"^(?:/mcp|mcp)\b", folded)
        or re.search(
            r"\b(?:danh sach mcp|xem mcp|liet ke mcp|cong cu mcp|goi mcp|them mcp|xoa mcp|tai nguyen mcp|mcp server|mcp servers|mcp tool|mcp tools|mcp resource|mcp resources|list mcp|call mcp|add mcp|remove mcp)\b",
            folded,
        )
    ):
        return {"kind": "mcp_manage", "language": lang}

    # Web Search, URL Reader, DOM Snapshot & Browser Control (`web-search-mcp`, `fetch-mcp`, `playwright-mcp`)
    if re.match(r"^/dom\b", folded) or re.search(r"\b(?:dom snapshot|browser snapshot|quet dom)\b", folded):
        return {"kind": "web_task", "subkind": "dom_snapshot", "language": lang}
    if re.search(r"\b(?:click|bam|fill|type|select|chon|nhap)\s+(?:vao\s+|phan tu\s+|element\s+)?\[?e\d+\]?\b", folded):
        return {"kind": "web_task", "subkind": "dom_action", "language": lang}
    if re.match(r"^/(?:web|search|browser|fetch)\b", folded):
        if re.match(r"^/fetch\b", folded):
            return {"kind": "web_task", "subkind": "fetch_url", "language": lang}
        if re.match(r"^/browser\b", folded):
            return {"kind": "web_task", "subkind": "open_browser", "language": lang}
        return {"kind": "web_task", "subkind": "search", "language": lang}
    if re.search(
        r"\b(?:doc trang web|doc trang|doc link|doc url|tom tat trang|tom tat link|xem trang web|fetch url|read url|read webpage|summarize url|inspect url)\b",
        folded,
    ) or (
        re.search(r"https?://[^\s'\"`<>]+", raw)
        and re.search(r"\b(?:doc|xem|tom tat|kiem tra|read|fetch|summarize|inspect)\b", folded)
    ):
        return {"kind": "web_task", "subkind": "fetch_url", "language": lang}
    if (
        re.search(
            r"\b(?:mo trinh duyet|vao trinh duyet|bat trinh duyet|mo browser|mo the browser|mo trang web|mo web|mo internet|vao mang|vao internet|len mang|mo link|mo url|mo youtube|vao youtube|len youtube|tren youtube|on youtube|in youtube|via youtube|search youtube|youtube search|mo google|vao google|open browser|open the browser|open a browser|open default browser|open internet|open the internet|go online|open url|open website|open the website|open in browser|open youtube|go to youtube|visit youtube)\b",
            folded,
        )
        or re.search(
            r"\b(?:mo bai hat|mo bai nhac|mo bai|phat bai hat|phat bai nhac|phat bai|bat bai hat|bat bai nhac|bat bai|nghe bai hat|nghe bai|mo ca khuc|phat ca khuc|mo video|phat video|xem video|play song|play a song|play the song|play music|play video|play a video|play the video|play track|play a track|listen to the song|listen to a song)\s+\S+",
            folded,
        )
        or re.search(
            r"\b(?:play|listen to|watch|search|find|look up|look for|mo|phat|bat|nghe|xem|tim|tim kiem)\b.+\b(?:on|in|via|tren)\s+(?:youtube|yt)\b",
            folded,
        )
    ):
        return {"kind": "web_task", "subkind": "open_browser", "language": lang}
    if re.search(
        r"\b(?:tim tren web|tim kiem tren web|tim tren mang|tim kiem tren mang|tim tren internet|tim kiem tren internet|tra cuu tren web|tra cuu tren mang|tra cuu tren internet|tra cuu thong tin tren internet|su dung internet|dung internet|su dung mang|dung mang|su dung web|dung web|tham khao tren internet|tham khao internet|use the internet|use internet|use the web|tim google|search google|search web|web search|search the internet|search online|tim tren github|search github|tim tren wikipedia|search wikipedia|tra cuu wikipedia)\b",
        folded,
    ) or re.search(
        r"\b(?:tong hop thong tin|tra cuu thong tin|tim thong tin)\b.*\b(?:internet|web|mang|online)\b",
        folded,
    ):
        return {"kind": "web_task", "subkind": "search", "language": lang}

    # Preference update via prompt
    if re.search(r"\b(?:doi tinh cach|chinh tinh cach|set personality|change personality|doi giong dieu|set dialogue tone)\b", folded):
        return {"kind": "preference_manage", "language": lang}

    # Git repository inspection & tasks
    if (
        re.match(r"^(?:/git|git\s+(?:status|log|diff|branch))\b", folded)
        or re.search(
            r"\b(?:kiem tra git|trang thai git|git status|git log|git diff|git branch|nhanh git|lich su commit|recent commits)\b",
            folded,
        )
    ):
        return {"kind": "git_task", "language": lang}

    # System telemetry, process management, network & systemd service control
    if re.match(r"^/process(?:es)?\b", folded) or re.search(
        r"\b(?:danh sach tien trinh|cac tien trinh|tien trinh dang chay|top processes|running processes|list processes|tim tien trinh|find process|search process|dung tien trinh|tat tien trinh|kill process|kill pid)\b",
        folded,
    ):
        return {"kind": "system_control", "subkind": "process", "language": lang}
    if re.search(
        r"\b(?:kiem tra mang|trang thai mang|dia chi ip|network status|ip address|kiem tra service|trang thai service|systemd service|service status|restart service|khoi dong lai service)\b",
        folded,
    ):
        return {"kind": "system_control", "subkind": "network_or_service", "language": lang}
    if re.match(r"^/system\b", folded) or re.search(
        r"\b(?:kiem tra he thong|thong tin he thong|tinh trang he thong|suc khoe he thong|system status|system info|system health|system telemetry|dung luong ram|bo nho ram|su dung cpu|cpu usage|ram usage|dung luong o dia|disk space|disk usage|tinh trang pin|battery status|nhiet do may|nhiet do cpu|cpu temperature)\b",
        folded,
    ):
        return {"kind": "system_control", "subkind": "telemetry", "language": lang}

    # Desktop, window, Niri column/layout, workspace, app launch, audio, brightness, media, clipboard & notification control
    if re.search(
        r"\b(?:danh sach cua so|cac cua so dang mo|liet ke cua so|list windows|open windows|dong cua so|close window|chuyen workspace|switch workspace|go to workspace|(?:chuyen|dua)\s+cua\s+so(?:\s+#?\d+)?\s+sang\s+workspace|(?:move|send)\s+window(?:\s+#?\d+)?\s+to\s+workspace|consume or expel|gop hoac tach cua so|consume window|expel window|gop cua so vao cot|tach cua so khoi cot|do rong cot|column width|set column width|resize column|chieu cao cua so|window height|set window height|toan man hinh|fullscreen window|toggle fullscreen|cua so noi|float window|unfloat window|floating window|toggle floating|can giua cot|center column|maximize column|phong to cot|expand column|mo rong cot)\b",
        folded,
    ):
        return {"kind": "desktop_control", "subkind": "windows", "language": lang}
    if re.search(
        r"^(?:hay\s+|vui long\s+|please\s+)?(?:mo ung dung|chay ung dung|khoi dong ung dung|open app|launch app|start app)\s+.+$",
        folded,
    ):
        return {"kind": "desktop_control", "subkind": "launch", "language": lang}
    if re.search(
        r"\b(?:tang am luong|giam am luong|dat am luong|chinh am luong|am luong|tat tieng|bat tieng|volume up|volume down|set volume|mute audio|unmute audio)\b",
        folded,
    ):
        return {"kind": "desktop_control", "subkind": "volume", "language": lang}
    if re.search(
        r"\b(?:tang do sang|giam do sang|dat do sang|chinh do sang|do sang man hinh|brightness up|brightness down|set brightness|screen brightness)\b",
        folded,
    ):
        return {"kind": "desktop_control", "subkind": "brightness", "language": lang}
    if re.search(
        r"\b(?:tam dung nhac|tiep tuc nhac|phat nhac|bai tiep theo|bai truoc do|play media|pause media|toggle media|next track|previous track)\b",
        folded,
    ):
        return {"kind": "desktop_control", "subkind": "media", "language": lang}
    if re.search(
        r"\b(?:doc clipboard|xem clipboard|noi dung clipboard|read clipboard|get clipboard|copy vao clipboard|ghi vao clipboard|luu vao clipboard|set clipboard|copy to clipboard)\b",
        folded,
    ):
        return {"kind": "desktop_control", "subkind": "clipboard", "language": lang}
    if re.search(
        r"\b(?:gui thong bao|tao thong bao|send notification|desktop notification|notify me)\b",
        folded,
    ):
        return {"kind": "desktop_control", "subkind": "notify", "language": lang}
    if re.search(
        r"\b(?:bluetooth|tai nghe bluetooth|ket noi bluetooth|ngat ket noi bluetooth|bat bluetooth|tat bluetooth|trang thai bluetooth)\b",
        folded,
    ):
        return {"kind": "desktop_control", "subkind": "bluetooth", "language": lang}
    if re.search(
        r"\b(?:wi-?fi|mang khong day|bat wifi|tat wifi|danh sach wifi|ket noi wifi|trang thai wifi|wifi list|wifi status|turn on wifi|turn off wifi|connect wifi)\b",
        folded,
    ):
        return {"kind": "desktop_control", "subkind": "wifi", "language": lang}
    if re.search(
        r"\b(?:thiet bi am thanh|thiet bi dau ra|thiet bi dau vao|chuyen loa|doi loa|doi tai nghe|doi micro|chuyen mic|tat mic|bat mic|khoa mic|mo mic|mute mic|unmute mic|toggle mic|audio devices|output device|input device|switch speaker|set sink|set source)\b",
        folded,
    ):
        return {"kind": "desktop_control", "subkind": "audio_device", "language": lang}
    if re.search(
        r"\b(?:power profile|che do nguon|che do pin|power[- ]?saver|balanced profile|performance profile|(?:dat|chuyen|bat|xem|kiem tra|set|switch|get|status)\s+(?:che do\s+)?(?:hieu nang|tiet kiem pin|balanced|performance|power[- ]?saver))\b",
        folded,
    ):
        return {"kind": "desktop_control", "subkind": "power_profile", "language": lang}
    if re.search(
        r"\b(?:khoa man hinh|lock screen|lock session|nghi may|ngu dong|sleep pc|suspend system|suspend pc|suspend laptop|tam ngung may)\b",
        folded,
    ):
        return {"kind": "desktop_control", "subkind": "session_power", "language": lang}

    # Persistent Scheduler (reminders, recurring schedules, process exit watcher)
    if (
        re.match(r"^/(?:remind|schedule|jobs|watches)\b", folded)
        or re.search(
            r"\b(?:nhac toi|nhac nho|hen gio|dat lich nhac|danh sach nhac nho|xem lich hen|huy nhac nho|huy lich hen|theo doi tien trinh|bao khi tien trinh|remind me|set a reminder|schedule reminder|list reminders|scheduled jobs|cancel reminder|cancel schedule|watch process|notify when process)\b",
            folded,
        )
        or (
            re.search(r"\b(?:moi ngay|moi sang|moi toi|hang ngay|daily|weekly|every\s+\d+\s*(?:min|minute|minutes|phut))\b", folded)
            and re.search(r"\b(?:nhac|bao|thong bao|remind|notify|alert|run|kiem tra|check|\d{1,2}:\d{2})\b", folded)
        )
    ):
        return {"kind": "desktop_schedule", "language": lang}

    # Undo / rollback
    if re.match(r"^/(?:undo|rollback)\b", folded) or re.search(r"\b(?:hoan tac|undo|rollback|quay lai buoc truoc|khoi phuc lai|khoi phuc thao tac vua roi|bo thay doi vua roi|revert last change|undo last action)\b", folded):
        return {"kind": "file_task", "subkind": "rollback", "language": lang}

    # Multi-step or single-step file / folder operations in natural language or shorthand
    has_file_or_path_ref = bool(
        raw.lstrip().startswith("/")
        or _extract_path_from_text(raw)
        or re.search(
            r"\b(?:file|files|tep|folder|folders|thu muc|directory|directories|project|du an|code|line|dong|script|item|items|first|second|dau tien|thu hai)\b|#1|#2",
            folded,
        )
    )
    if (
        re.search(
            r"\b(?:chay lenh|chay script|chay file|thuc thi lenh|run command|run script|execute command|doc thu muc|liet ke|xem thu muc|mo thu muc|kiem tra thu muc|truy cap|xem tat ca|xem het|danh sach file|danh sach tep|danh sach thu muc|co nhung file nao|co gi trong thu muc|tim tep|tim file|tim kiem file|tim kiem tep|tim thu muc|kiem file|kiem tep|kiem thu muc|tim giup.*(?:file|tep|thu muc)|kiem giup.*(?:file|tep|thu muc)|(?:file|tep|thu muc).*(?:nam o dau|o dau)|doc tep|doc file|xem file|xem tep|kiem tra file|kiem tra tep|tom tat tep|tom tat file|phan tich tep|phan tich file|sua tep|sua file|chinh sua tep|chinh sua file|sua code|chinh sua code|mo trinh sua|de sua|ghi vao|viet vao|them vao|them dong|tao tep|tao file|sao chep|di chuyen|chuyen doi|cat file|cat tep|doi ten file|doi ten tep|xoa tep|xoa file|read folder|list directory|list files|list all|list folders|list everything|list items|show files|show all|show folders|show directory|what files|what is in (?:the |that |this )?(?:folder|directory|file)|find file|find the file|find a file|find folder|find the folder|locate file|locate the file|locate folder|where is.*(?:file|folder)|search for.*(?:file|folder)|search file|look for.*(?:file|folder)|read file|inspect file|check file|summarize (?:the |that |this )?(?:file|folder|directory|document|code)|summarize file|analyze file|edit file|edit code|edit this|edit that|open in editor|open editor|create file|copy file|move file|write file|write to file|convert file|cut file|rename file|delete file)\b",
            folded,
        )
        or re.match(
            r"^(?:/agent\s+|/)?(?:(?:hay|vui long|lam on|giup toi|giup minh|toi muon|minh muon|please|can you|could you|help me|i want to)\s+)*(?:access|list|ls|dir|tree|cd|edit|append|create|copy|cp|sao chep|cut|cat|move|mv|di chuyen|chuyen doi|chuyen|doi ten|rename|delete|rm|xoa|run|exec|execute|chay|thuc thi)\b",
            folded,
        )
        or (
            has_file_or_path_ref
            and re.match(
                r"^(?:/agent\s+|/)?(?:(?:hay|vui long|lam on|giup toi|giup minh|toi muon|minh muon|please|can you|could you|help me|i want to)\s+)*(?:open|find|locate|read|inspect|check|show|summarize|write|convert|what is in)\b",
                folded,
            )
        )
        or re.search(
            r"\b(?:chinh sua|sua|edit|mo|doc|xem|kiem tra|truy cap|tim|tim kiem|kiem|find|locate|search|look for|where is|read|open|inspect|check|show|tom tat|summarize|phan tich|analyze|tao|ghi|viet|them|sao chep|copy|di chuyen|move|chuyen doi|convert|cat|cut|doi ten|rename|xoa|delete|chay|run)\b.*(?:~/|/|\.\.?/|\.(?:bashrc|bash_profile|zshrc|zshenv|profile|gitignore|gitconfig|npmrc|vimrc|tmux\.conf|env)\b|\b(?:makefile|dockerfile|pkgbuild|readme|license|copying|justfile|cmakelists|vagrantfile|procfile|gemfile|rakefile|caddyfile|jenkinsfile)\b|\b[a-z0-9_.\-]+\.(?:txt|md|py|qml|js|cjs|mjs|ts|tsx|jsx|json|rs|toml|sh|bash|zsh|fish|yaml|yml|html|css|scss|vue|svelte|c|cpp|cc|h|hpp|go|java|kt|rb|php|lua|sql|xml|csv|tsv|env|nix|log|conf|cfg|ini|service|pdf|docx|xlsx|pptx|odt|epub|jpg|jpeg|png|webp|svg|mp3|mp4|wav|flac|ogg|ttf|otf|woff|woff2|sqlite3|sqlite|db|lock|bak|patch|diff|appimage)\b)",
            folded,
        )
        or re.search(
            r"(?:~/|/|\.\.?/|\.(?:bashrc|bash_profile|zshrc|zshenv|profile|gitignore|gitconfig|npmrc|vimrc|tmux\.conf|env)\b|\b(?:makefile|dockerfile|pkgbuild|readme|license|copying|justfile|cmakelists|vagrantfile|procfile|gemfile|rakefile|caddyfile|jenkinsfile)\b|\b[a-z0-9_.\-]+\.(?:txt|md|py|qml|js|cjs|mjs|ts|tsx|jsx|json|rs|toml|sh|bash|zsh|fish|yaml|yml|html|css|scss|vue|svelte|c|cpp|cc|h|hpp|go|java|kt|rb|php|lua|sql|xml|csv|tsv|env|nix|log|conf|cfg|ini|service|pdf|docx|xlsx|pptx|odt|epub|jpg|jpeg|png|webp|svg|mp3|mp4|wav|flac|ogg|ttf|otf|woff|woff2|sqlite3|sqlite|db|lock|bak|patch|diff|appimage)\b).*\b(?:nam o dau|o dau)\b",
            folded,
        )
    ):
        return {"kind": "file_task", "subkind": "general", "language": lang}

    if re.match(
        r"^(?:hay\s+|vui long\s+|please\s+|giup toi\s+|giup minh\s+|help me\s+)?(?:toi uu|toi uu hoa|viet script|viet code|sua loi|thiet ke|xay dung|cai thien|optimize|write a script|write code|fix bug|fix errors?|design|build|refactor)(?:\s+(?:giup toi|giup minh|for me|he thong|system|du an|project|app|ung dung|code|giao dien|ui))?\s*[.?!]*$",
        folded,
    ):
        return {"kind": "clarify_task", "language": lang}

    return {"kind": "chat", "language": lang}


def _is_plus_iq_model(model_id: str) -> bool:
    lowered = str(model_id or "").strip().lower()
    return any(
        token in lowered
        for token in (
            "plusiq",
            "davidau",
            "defiant-fable",
            "heretic",
            "neo-imatrix",
            "uncensored-heretic",
        )
    )


def _is_qwen35_hybrid_model(model_id: str) -> bool:
    lowered = str(model_id or "").strip().lower()
    return _is_plus_iq_model(lowered) or any(
        token in lowered for token in ("qwen3.5", "qwen3_5", "qwen35", "qwen3.6", "qwen3_6", "qwen36", "qwen3.7", "qwen3.8", "qwen3-vl", "qwen3:")
    )


def _model_supports_deep_thinking(model_id: str) -> bool:
    lowered = str(model_id or "").strip().lower()
    return _is_qwen35_hybrid_model(lowered) or any(
        token in lowered for token in ("thinking", "deepseek-r1", "qwq", "reason", "gpt-oss")
    )


def _is_mtp_model(model_id: str) -> bool:
    return bool(re.search(r"(?:^|[\s\-_.:/])mtp(?:$|[\s\-_.:/])", str(model_id or ""), re.IGNORECASE))


_CASUAL_OR_MIC_RE = re.compile(
    r"\b(?:can you hear me|do you hear me|hear me|are you listening|listening to me|mic test|test mic|testing mic|alo+|nghe ro khong|nghe thay khong|co nghe khong|ban nghe khong|how are you|how is your day|how's your day|how is it going|how's it going|what's up|whats up|what is your name|who are you|good morning|good afternoon|good evening|ban ten la gi|ban la ai|ban khoe khong|hom nay the nao)\b"
)
def resolve_auto_thinking_detail(
    prompt: str, options: dict | None = None, route_meta: dict | None = None
) -> dict:
    """Adaptively classify prompt complexity via local mmBERT ONNX router + weighted sigmoid fallback."""
    opts = options if isinstance(options, dict) else {}
    meta = route_meta if isinstance(route_meta, dict) else {}
    import thinking_router

    persist = bool(opts.get("persistRouterState")) and not bool(
        os.environ.get("AQUA_TEST_ENDPOINT")
        or os.environ.get("AI_FIXTURE_URL")
        or os.environ.get("ALIS_TEST_ISOLATED")
    )
    return thinking_router.route_thinking_effort(prompt, opts, meta, persist_state=persist)


def resolve_auto_thinking_effort(
    prompt: str, options: dict | None = None, route_meta: dict | None = None
) -> str:
    """Adaptively choose thinking effort ('off', 'low', 'medium', 'high', 'max') by prompt complexity & efficiency."""
    res = resolve_auto_thinking_detail(prompt, options, route_meta)
    return str(res.get("effort") or "off")


def classify_prompt_model_role(prompt: str, options: dict | None = None) -> dict:
    """Classify a prompt into 'action' (Desktop UI & Fast Action) vs 'thinking' (Deep Thinking / Domain RAG).

    Supports both Dual-Model routing (switching between actionModel and thinkingModel)
    and Single-Model multi-mode routing (e.g., DavidAU/Qwen3.5 plusIQ {REASON:...}
    in-chat tags and Qwen3.5 enable_thinking toggle).
    """
    opts_raw = options if isinstance(options, dict) else {}
    nested_opts = opts_raw.get("options")
    opts = {**opts_raw, **nested_opts} if isinstance(nested_opts, dict) else opts_raw
    raw = str(prompt or "").strip()
    lang = detect_language(raw)
    folded = _fold_ascii(raw)

    role = "action"
    role_label = "Fast Chat"
    category = "fast_chat"
    reason = (
        "Trò chuyện phản hồi nhanh"
        if lang == "vi"
        else "Fast conversational response"
    )
    deep_thinking_match = None
    strong_deep_cue = None
    domain_rag_domains = domain_rag.detect_domains(raw)
    is_domain_cap = domain_rag.is_domain_capability_query(raw)
    is_domain_concept = domain_rag.is_domain_concept_or_command_query(raw)
    is_config_check = domain_rag.is_config_check_query(raw)

    # 1. Explicit slash commands
    if re.match(r"^/(?:swarm|plan|diagnostics|learn|workflow|reflect)\b", folded):
        role = "thinking"
        role_label = "Deep Thinking"
        category = "slash_thinking"
        reason = (
            "Lệnh chuyên sâu (/swarm, /plan, /diagnostics, /learn, /workflow, /reflect) cần suy luận sâu"
            if lang == "vi"
            else "Deep command (/swarm, /plan, /diagnostics, /learn, /workflow, /reflect) requires deep reasoning"
        )
    elif re.match(r"^/rag\b", folded) and not re.match(r"^/rag(?:\s*$|\s+(?:list|add|remove|del|rm|clear)\b)", folded):
        role = "thinking"
        role_label = "Domain RAG"
        category = "rag_synthesis"
        reason = (
            "Tổng hợp tài liệu RAG đa nguồn cần model suy luận sâu"
            if lang == "vi"
            else "Multi-document RAG synthesis requires deep reasoning"
        )
    elif re.match(
        r"^/(?:scan|access|list|ls|dir|tree|open|cd|edit|write|append|create|copy|cp|cut|move|mv|delete|rm|run|exec|mcp|git|system|processes|undo|rollback|permissions|rules|memory|profiles?|skills?|ponytail|docx|pdf|xlsx|rag)\b",
        folded,
    ):
        role = "action"
        role_label = "UI Action"
        category = "slash_action"
        reason = (
            "Thao tác trực tiếp trên Desktop / MCP / Tệp ưu tiên tốc độ phản hồi"
            if lang == "vi"
            else "Direct Desktop / MCP / File command routed to fast UI Action model"
        )
    else:
        # 2. Check explicit deep reasoning / analysis / architecture / algorithm / debugging cues
        deep_thinking_match = re.search(
            r"\b(?:suy luan|suy nghi sau|phan tich sau|phan tich ky|phan tich nguyen nhan|giai thich chi tiet|giai thich sau|so sanh uu nhuoc|kien truc|thuat toan|toi uu hoa|debug sau|go loi|tim nguyen nhan|root cause|deadlock|race condition|lock-free|concurrency|de quy|quy hoach dong|dynamic programming|len ke hoach|lap ke hoach|ke hoach chi tiet|create a plan|make a plan|build a plan|help me plan|step by step|tung buoc|chung minh|danh gia kien truc|thiet ke he thong|system design|architecture|algorithm|complexity|big-o|trade-off|tradeoff|deep dive|deep thinking|reason about|analyze deeply|explain why|under the hood|multi-step plan|refactor strategy|triet hoc|philosophy|philosophical|sang tao sau|out of the box|lateral thinking)\b",
            folded,
        ) or re.search(
            r"(?:^(?:tai sao|vi sao|why does|why is|how should we architect|phan tich|analyze|design a|hay phan tich|hay giai thich sau|hay lap ke hoach)|(?:^|\b(?:please|can you|could you|help me|i want to|i need to|we need to|lets|let's|and)\s+)plan\s+(?:a|an|my|the|our|for))\b",
            folded,
        )
        ui_action_match = re.search(
            r"\b(?:click|nhap chuot|bam|keo tha|scroll|cuon trang|go phim|type text|focus window|dong cua so|close window|chuyen workspace|switch workspace|mo ung dung|launch app|open app|am luong|volume|mute|unmute|do sang|brightness|clipboard|chup man hinh|screen\s*shot|ocr|tren man hinh|xem man hinh|nhin man hinh|thay man hinh|trong anh chup|trong buc anh|mo ta anh chup|mo ta buc anh|on screen|on my screen|on the screen|see my screen|see the screen|what do you see|what can you see|what you can see|describe\s+(?:my\s+|the\s+)?screen(?:\s*shot)?|cua so dang mo|active window|computer-use|playwright|devtools|desktop-commander)\b",
            folded,
        )
        strong_deep_cue = re.search(
            r"\b(?:explain why|why does|why is|tai sao|vi sao|phan tich sau|phan tich nguyen nhan|kien truc|thuat toan|algorithm|architecture|complexity|big-o|root cause|tim nguyen nhan|go loi|debug sau|deadlock|race condition|lock-free|step by step|tung buoc|system design|thiet ke he thong|triet hoc|philosophy|sang tao sau|out of the box|lateral thinking)\b",
            folded,
        )
        local_screen_or_svc = bool(
            _match_screen_observe_intent(folded, lang)
            or alis_local_bridge.detect_all_alis_local_intents(raw)
        )
        has_local_or_screen_ui = bool(ui_action_match or local_screen_or_svc)
        hybrid_ui_thinking = bool(has_local_or_screen_ui and (deep_thinking_match or strong_deep_cue))

        if hybrid_ui_thinking:
            role = "thinking"
            role_label = "UI + Deep Thinking"
            category = "hybrid_ui_thinking"
            reason = (
                "Kết hợp hai pha: thu thập/thao tác UI-Desktop (Pha 1) và suy luận Deep Thinking (Pha 2)"
                if lang == "vi"
                else "Two-stage pipeline: Desktop/UI execution (Stage 1) followed by Deep Thinking synthesis (Stage 2)"
            )
        elif deep_thinking_match and (not ui_action_match or strong_deep_cue):
            role = "thinking"
            role_label = "Domain RAG" if domain_rag_domains else "Deep Thinking"
            category = "deep_reasoning"
            reason = (
                "Yêu cầu phân tích sâu, thuật toán, kiến trúc hoặc lập kế hoạch"
                if lang == "vi"
                else "Prompt requests deep analysis, architecture, algorithm design, or planning"
            )
        elif (is_domain_cap or is_domain_concept or is_config_check or domain_rag_domains) and not ui_action_match:
            role = "thinking"
            role_label = "Domain RAG"
            category = "domain_rag"
            reason = (
                "Tra cứu Hệ thống Domain RAG 3 tầng (Niri / Quickshell / Arch Linux)"
                if lang == "vi"
                else "3-Stage Domain RAG lookup (Niri / Quickshell / Arch Linux)"
            )
        elif ui_action_match and not deep_thinking_match:
            role = "action"
            role_label = "UI Action"
            category = "desktop_ui_action"
            reason = (
                "Điều khiển giao diện Desktop, màn hình hoặc công cụ MCP"
                if lang == "vi"
                else "Desktop UI control, screen vision, or MCP tool execution"
            )
        else:
            intent_info = classify_intent(raw)
            kind = intent_info.get("kind", "chat")
            user_effort_hint = str(opts.get("thinkingEffort") or "off").strip().lower()
            if kind == "rag_query" and intent_info.get("subkind") in ("domain_capability", "domain_concepts", "check_config"):
                role = "thinking"
                role_label = "Domain RAG"
                category = "domain_rag"
                reason = (
                    "Tra cứu Hệ thống Domain RAG 3 tầng (Niri / Quickshell / Arch Linux)"
                    if lang == "vi"
                    else "3-Stage Domain RAG lookup (Niri / Quickshell / Arch Linux)"
                )
            elif kind in ("plan_and_code", "self_learn") or (
                kind == "rag_manage" and intent_info.get("subkind") == "query"
            ):
                role = "thinking"
                role_label = "Deep Thinking"
                category = kind
                reason = (
                    "Tác vụ lập kế hoạch mã nguồn, tự học hoặc truy vấn RAG chuyên sâu"
                    if lang == "vi"
                    else "Code planning, self-learning, or RAG synthesis task"
                )
            elif kind in (
                "screen_observe",
                "screen_inspect",
                "gui_action",
                "desktop_control",
                "system_control",
                "file_task",
                "shell_task",
                "git_task",
                "mcp_manage",
                "web_task",
                "voice_task",
                "permission_manage",
                "rule_manage",
                "memory_manage",
                "profile_manage",
                "pocket_manage",
                "skill_manage",
                "confirmation_response",
                "stop",
                "resume",
                "alis_local_info",
                "alis_service_control",
            ):
                role = "action"
                role_label = "UI Action"
                category = kind
                reason = (
                    "Thao tác hệ thống / tệp / giao diện trực tiếp cần phản hồi tức thì"
                    if lang == "vi"
                    else "Direct desktop, file, or system action routed for instant execution"
                )
            elif kind == "nexus_knowledge":
                role = "thinking"
                role_label = "Domain RAG"
                category = "nexus_knowledge"
                reason = (
                    "Tra cứu và tổng hợp tri thức từ Nexus Vault"
                    if lang == "vi"
                    else "Query and synthesize knowledge from Nexus Vault"
                )
            elif (
                not _CASUAL_OR_MIC_RE.search(folded)
                and (
                    len(raw) >= 140
                    or (not ui_action_match and user_effort_hint in ("high", "xhigh", "max"))
                )
                and (
                    "?" in raw
                    or any(
                        k in folded
                        for k in (
                            "explain",
                            "giai thich",
                            "how",
                            "lam sao",
                            "nhu the nao",
                            "compare",
                            "so sanh",
                            "fix bug",
                            "sua loi",
                            "debug",
                            "go loi",
                        )
                    )
                )
            ):
                role = "thinking"
                role_label = "Deep Thinking"
                category = "complex_analysis"
                reason = (
                    "Câu hỏi phân tích hoặc gỡ lỗi chuyên sâu cần suy luận chi tiết"
                    if lang == "vi"
                    else "Analytical or debugging question routed to Deep Thinking model"
                )
            elif (
                re.search(
                    r"\b(?:what is|what are|how does|how do|how to|can you explain|explain|difference between|compare|do you know|do you have|la gi|nhu the nao|lam sao|giai thich|so sanh|co biet|kien thuc)\b",
                    folded,
                )
                and not _CASUAL_OR_MIC_RE.search(folded)
            ):
                role = "thinking"
                role_label = "Deep Thinking"
                category = "knowledge_qa"
                reason = (
                    "Câu hỏi kiến thức & giải thích kỹ thuật"
                    if lang == "vi"
                    else "Knowledge & technical explanation query"
                )

    auto_enabled = opts.get("autoModelRoutingEnabled", True) is not False
    base_model = str(opts.get("model") or "").strip()
    configured_action = str(opts.get("actionModel") or "").strip()
    configured_thinking = str(opts.get("thinkingModel") or "").strip()
    avail = opts.get("availableModels")
    avail_list = avail if isinstance(avail, list) else []

    def _entry_supports_thinking(entry: dict) -> bool:
        m_id = str(entry.get("name") or entry.get("model") or "").strip()
        caps = entry.get("capabilities") if isinstance(entry.get("capabilities"), dict) else {}
        if caps.get("reasoning") == "supported" or entry.get("thinking") is True:
            return True
        return _model_supports_deep_thinking(m_id)

    action_model = configured_action
    if not action_model and auto_enabled and len(avail_list) > 1 and (not base_model or configured_thinking or not _is_plus_iq_model(base_model)):
        for item in avail_list:
            if isinstance(item, dict) and not _entry_supports_thinking(item):
                action_model = str(item.get("name") or item.get("model") or "").strip()
                if action_model:
                    break
    if not action_model:
        action_model = base_model

    thinking_model = configured_thinking
    if not thinking_model and auto_enabled and len(avail_list) > 0:
        if base_model and _model_supports_deep_thinking(base_model):
            thinking_model = base_model
        else:
            for item in avail_list:
                if isinstance(item, dict) and _entry_supports_thinking(item):
                    thinking_model = str(item.get("name") or item.get("model") or "").strip()
                    if thinking_model:
                        break
    if not thinking_model:
        thinking_model = base_model

    base_endpoint = str(opts.get("endpoint") or "").strip()
    action_endpoint = str(opts.get("actionEndpoint") or "").strip() or base_endpoint
    thinking_endpoint = str(opts.get("thinkingEndpoint") or "").strip() or base_endpoint
    user_effort = str(opts.get("thinkingEffort") or "off").strip().lower()
    if user_effort not in ("auto", "off", "instant", "low", "medium", "high", "xhigh", "max"):
        user_effort = "off"

    dual_model_active = bool(auto_enabled and action_model and thinking_model and action_model != thinking_model)
    hybrid_ui_thinking = (category == "hybrid_ui_thinking")
    is_light_knowledge = bool(
        category in ("domain_rag", "knowledge_qa")
        and not strong_deep_cue
        and not deep_thinking_match
    )

    auto_router_detail: dict | None = None
    if user_effort == "auto":
        auto_router_detail = resolve_auto_thinking_detail(
            raw,
            opts,
            {
                "role": role,
                "category": category,
                "is_domain_cap": bool(is_domain_cap or is_domain_concept or is_config_check),
            },
        )
        auto_effort = str(auto_router_detail.get("effort") or "off")
        if not auto_enabled:
            selected_model = base_model
            selected_endpoint = base_endpoint
            recommended_effort = auto_effort
        elif role == "thinking":
            selected_model = thinking_model
            selected_endpoint = thinking_endpoint
            recommended_effort = auto_effort
        else:
            selected_model = action_model
            selected_endpoint = action_endpoint
            recommended_effort = "off" if (dual_model_active or auto_effort == "off") else auto_effort
    elif not auto_enabled:
        selected_model = base_model
        selected_endpoint = base_endpoint
        recommended_effort = user_effort
    elif role == "thinking":
        selected_model = thinking_model
        selected_endpoint = thinking_endpoint
        if is_domain_cap or is_domain_concept or is_config_check:
            recommended_effort = "off"
        elif is_light_knowledge:
            recommended_effort = "low" if user_effort in ("medium", "high", "xhigh", "max") else (user_effort if user_effort != "off" else "low")
        else:
            recommended_effort = user_effort if user_effort in ("medium", "high", "xhigh", "max") else "high"
    else:
        selected_model = action_model
        selected_endpoint = action_endpoint
        recommended_effort = "off"

    is_plus_iq = _is_plus_iq_model(selected_model)
    is_qwen35 = _is_qwen35_hybrid_model(selected_model)
    is_mtp = _is_mtp_model(selected_model)
    mtp_optimize_enabled = opts.get("mtpOptimizeEnabled", True) is not False
    mtp_active = bool(is_mtp and mtp_optimize_enabled)
    explicit_reason = re.search(r"\{REASON:([a-zA-Z0-9_+-]+)\}", raw, re.IGNORECASE)
    if explicit_reason:
        in_chat_directive = explicit_reason.group(0)
    elif is_plus_iq and auto_enabled:
        tags = thinking_router.PLUSIQ_REASON_TAGS
        if user_effort == "auto":
            if any(
                k in folded
                for k in (
                    "spoon",
                    "no spoon",
                    "triet hoc",
                    "philosophy",
                    "philosophical",
                    "sang tao sau",
                    "out of the box",
                    "lateral thinking",
                )
            ) and recommended_effort in ("high", "max"):
                in_chat_directive = tags["spoon"]
            elif recommended_effort == "max":
                in_chat_directive = tags["max"]
            elif recommended_effort == "high":
                in_chat_directive = tags["thinking_high"]
            elif recommended_effort == "medium":
                in_chat_directive = tags["thinking_medium"]
            elif recommended_effort == "low":
                in_chat_directive = tags["thinking_low"]
            else:
                in_chat_directive = tags["medium"]
        elif role == "action" or is_light_knowledge:
            in_chat_directive = tags["xhigh"] if (role == "action" and user_effort in ("xhigh", "max")) else tags["medium"]
        else:
            if any(
                k in folded
                for k in (
                    "spoon",
                    "no spoon",
                    "triet hoc",
                    "philosophy",
                    "philosophical",
                    "sang tao sau",
                    "out of the box",
                    "lateral thinking",
                )
            ):
                in_chat_directive = tags["spoon"]
            elif user_effort == "max" or any(
                k in folded for k in ("einstein", "cuc sau", "deepest", "exhaustive", "toan dien")
            ):
                in_chat_directive = tags["max"]
            else:
                in_chat_directive = tags["thinking_high"]
    else:
        in_chat_directive = ""

    enable_thinking = (
        (recommended_effort not in ("off", "instant"))
        if user_effort == "auto"
        else (
            (role == "thinking" and not is_light_knowledge)
            if auto_enabled
            else (recommended_effort not in ("off", "instant"))
        )
    )
    if not auto_enabled:
        routing_mode = "manual"
    elif dual_model_active:
        routing_mode = "dual-model"
    elif is_plus_iq:
        routing_mode = "single-model-plusiq"
    elif is_qwen35 or _model_supports_deep_thinking(selected_model):
        routing_mode = "single-model-hybrid"
    else:
        routing_mode = "single-model"

    return {
        "role": role,
        "roleLabel": role_label,
        "category": category,
        "reason": reason,
        "language": lang,
        "autoRouted": bool(auto_enabled),
        "dualModelActive": dual_model_active,
        "routingMode": routing_mode,
        "selectedModel": selected_model,
        "selectedEndpoint": selected_endpoint,
        "actionModel": action_model,
        "thinkingModel": thinking_model,
        "recommendedEffort": recommended_effort,
        "enableThinking": bool(enable_thinking),
        "isPlusIq": bool(is_plus_iq),
        "isQwen35": bool(is_qwen35),
        "isMtp": bool(is_mtp),
        "mtpOptimizeEnabled": bool(mtp_optimize_enabled),
        "mtpActive": bool(mtp_active),
        "temperature": (
            round(max(0.0, min(2.0, float(opts["temperature"]))), 2)
            if isinstance(opts.get("temperature"), (int, float)) and opts.get("hasTemperatureOverride") is True
            else (0.7 if mtp_active else None)
        ),
        "repetitionPenalty": 1.0 if mtp_active else None,
        "recommendedTemperature": 0.7 if mtp_active else 0.65,
        "recommendedRepetitionPenalty": 1.0 if mtp_active else None,
        "inChatDirective": in_chat_directive,
        "autoRouterSource": str(auto_router_detail.get("source") or "") if auto_router_detail else "",
        "autoRouterScore": float(auto_router_detail.get("score") or 0.0) if auto_router_detail else 0.0,
        "autoRouterTask": str(auto_router_detail.get("task") or "") if auto_router_detail else "",
        "autoRouterConfidence": float(auto_router_detail.get("confidence") or 0.0) if auto_router_detail else 0.0,
        "hybridUiThinking": bool(hybrid_ui_thinking),
        "hybridStages": (
            {
                "uiModel": action_model,
                "uiEndpoint": action_endpoint,
                "uiEffort": "off",
                "thinkingModel": thinking_model,
                "thinkingEndpoint": thinking_endpoint,
                "thinkingEffort": recommended_effort if recommended_effort not in ("off", "instant") else "medium",
            }
            if hybrid_ui_thinking
            else None
        ),
    }


classify_task_type = classify_prompt_model_role
