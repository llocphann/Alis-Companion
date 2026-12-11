#!/usr/bin/env python3
"""Crash-safe local persistence for Aqua chat threads, projects, and transcripts.

Transcript persistence is deliberately separate from inference context. SQLite
stores projects, threads, and messages incrementally under XDG_STATE_HOME;
callers choose a bounded recent window for model input and page older rows only
for the UI. Legacy single-table databases (`messages` without `thread_id`) are
migrated idempotently in place to `chat_default` without losing any history.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
from typing import Any

MAX_ROWS = 2000
MAX_CONTENT = 6000
MAX_SPOKEN_TEXT = 2400
MAX_SURFACE_BYTES = 6144
HYDRATE_SURFACE_LIMIT = 20
MAX_THREADS = 200
MAX_PROJECTS = 64
DEFAULT_THREAD_ID = "chat_default"
DEFAULT_THREAD_TITLE = "New Chat"


class HistoryError(Exception):
    def __init__(self, code: str, message: str = ""):
        self.code = str(code)
        super().__init__(message or str(code))


def path() -> Path:
    override = os.environ.get("ALIS_AQUA_HISTORY_DB")
    if override:
        return Path(override).expanduser()
    base = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local/state")))
    return base / "alis/aqua/chat.sqlite3"


def _clean_title(text: str, default: str = DEFAULT_THREAD_TITLE, limit: int = 64) -> str:
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", str(text or "")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return default
    return cleaned[:limit]


def _derive_title_from_prompt(prompt: str) -> str:
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", str(prompt or "")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return DEFAULT_THREAD_TITLE
    if len(cleaned) > 46:
        return cleaned[:45].rstrip() + "…"
    return cleaned


def _gen_id(prefix: str) -> str:
    seed = f"{prefix}:{time.time_ns()}:{os.getpid()}:{os.urandom(8).hex()}"
    return f"{prefix}_{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:12]}"


def _maybe_repair_missed_sep_rows(db: sqlite3.Connection) -> None:
    max_msg_row = db.execute("SELECT COALESCE(MAX(id), 0) FROM messages").fetchone()
    max_msg_id = int(max_msg_row[0] or 0) if max_msg_row else 0
    if max_msg_id <= 0:
        return

    stub_wm_row = db.execute("SELECT value FROM state_kv WHERE key='stub_repair_max_id'").fetchone()
    try:
        stub_wm_id = int(stub_wm_row[0]) if (stub_wm_row and stub_wm_row[0] is not None) else 0
    except (TypeError, ValueError):
        stub_wm_id = 0
    if max_msg_id > stub_wm_id:
        broken_stubs = db.execute(
            "SELECT id, content FROM messages WHERE id > ? AND role='assistant' AND content LIKE '**🖥%' AND instr(content, char(10)) = 0",
            (stub_wm_id,),
        ).fetchall()
        for stub_id, stub_content in broken_stubs:
            raw_stub = str(stub_content or "").strip()
            if raw_stub.startswith("**🖥") and not raw_stub[3:].endswith("**") and "**" not in raw_stub[3:]:
                prev_user = db.execute(
                    """SELECT m.content FROM messages m
                       LEFT JOIN thread_messages tm ON tm.message_id = m.id
                       WHERE m.id < ? AND m.role='user'
                         AND COALESCE(tm.thread_id, ?) = COALESCE(
                             (SELECT thread_id FROM thread_messages WHERE message_id = ?),
                             ?
                         )
                       ORDER BY m.id DESC LIMIT 1""",
                    (stub_id, DEFAULT_THREAD_ID, stub_id, DEFAULT_THREAD_ID),
                ).fetchone()
                prev_text = str(prev_user[0] if prev_user and prev_user[0] else "").strip()
                repaired_text = ""
                m_fname = re.search(r"\b([A-Za-z0-9_.\-]+\.[A-Za-z0-9]{1,10})\b", prev_text)
                if m_fname:
                    target_fname = m_fname.group(1)
                    try:
                        from tool_store import search_files_in_home
                        matches = search_files_in_home(target_fname, max_results=10, timeout_sec=1.5)
                        if matches:
                            lines_md = "\n".join(f"- `{p}`" for p in matches)
                            repaired_text = f"Found **{len(matches)}** matching path(s) for `{target_fname}`:\n{lines_md}"
                    except Exception:
                        repaired_text = ""
                if not repaired_text:
                    repaired_text = (
                        f"Could not complete the previous reply for: `{prev_text[:80]}`. Please resend if needed."
                        if prev_text
                        else "*(Previous reply was interrupted.)*"
                    )
                db.execute("UPDATE messages SET content=? WHERE id=?", (repaired_text, stub_id))
        db.execute(
            "INSERT OR REPLACE INTO state_kv(key,value) VALUES('stub_repair_max_id',?)",
            (str(max_msg_id),),
        )
        db.commit()

    sep_wm_row = db.execute("SELECT value FROM state_kv WHERE key='sep_repair_max_id'").fetchone()
    try:
        sep_wm_id = int(sep_wm_row[0]) if (sep_wm_row and sep_wm_row[0] is not None) else 0
    except (TypeError, ValueError):
        sep_wm_id = 0
    if max_msg_id > sep_wm_id:
        sep_missed_rows = db.execute(
            "SELECT id, content FROM messages WHERE id > ? AND role='assistant' AND (content LIKE 'Could not find any file or folder matching `%` in `%' OR content LIKE 'Không tìm thấy tệp hoặc thư mục nào khớp với `%` trong `%')",
            (sep_wm_id,),
        ).fetchall()
        for miss_id, miss_content in sep_missed_rows:
            m_miss = re.search(r"`([^`]+)`", str(miss_content or ""))
            if m_miss:
                miss_q = m_miss.group(1).strip()
                if miss_q and re.search(r"[._\-\s]+", miss_q):
                    try:
                        from tool_store import search_files_in_home
                        matches = search_files_in_home(miss_q, max_results=10, timeout_sec=1.5)
                        if matches:
                            lines_md = "\n".join(f"- `{p}`" for p in matches)
                            is_vi = str(miss_content or "").startswith("Không tìm thấy")
                            repaired_miss = (
                                f"Tìm thấy **{len(matches)}** đường dẫn khớp với `{miss_q}`:\n{lines_md}"
                                if is_vi
                                else f"Found **{len(matches)}** matching path(s) for `{miss_q}`:\n{lines_md}"
                            )
                            db.execute("UPDATE messages SET content=? WHERE id=?", (repaired_miss, miss_id))
                    except Exception:
                        pass
        db.execute(
            "INSERT OR REPLACE INTO state_kv(key,value) VALUES('sep_repair_max_id',?)",
            (str(max_msg_id),),
        )
        db.commit()


def _migrate_to_v2(db: sqlite3.Connection) -> None:
    db.execute(
        """CREATE TABLE IF NOT EXISTS messages(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL CHECK(role IN ('user','assistant')),
            content TEXT NOT NULL,
            created_ms INTEGER NOT NULL,
            model TEXT NOT NULL DEFAULT ''
        )"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS thread_messages(
            message_id INTEGER PRIMARY KEY,
            thread_id TEXT NOT NULL
        )"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS message_meta(
            message_id INTEGER PRIMARY KEY,
            interrupted INTEGER NOT NULL DEFAULT 0,
            stop_reason TEXT NOT NULL DEFAULT '',
            reasoning TEXT NOT NULL DEFAULT ''
        )"""
    )
    cols = [row[1] for row in db.execute("PRAGMA table_info(messages)").fetchall()]
    if any(c in cols for c in ("thread_id", "interrupted", "stop_reason", "reasoning")):
        if "thread_id" in cols:
            db.execute(
                "INSERT OR IGNORE INTO thread_messages(message_id, thread_id) SELECT id, COALESCE(NULLIF(thread_id,''),'chat_default') FROM messages"
            )
        if any(c in cols for c in ("interrupted", "stop_reason", "reasoning")):
            sel_int = "COALESCE(interrupted, 0)" if "interrupted" in cols else "0"
            sel_stop = "COALESCE(stop_reason, '')" if "stop_reason" in cols else "''"
            sel_reason = "COALESCE(reasoning, '')" if "reasoning" in cols else "''"
            db.execute(
                f"INSERT OR REPLACE INTO message_meta(message_id, interrupted, stop_reason, reasoning) "
                f"SELECT id, {sel_int}, {sel_stop}, {sel_reason} FROM messages "
                f"WHERE ({sel_int}) != 0 OR ({sel_stop}) != '' OR ({sel_reason}) != ''"
            )
        db.execute(
            """CREATE TABLE messages_v1_clean(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL CHECK(role IN ('user','assistant')),
                content TEXT NOT NULL,
                created_ms INTEGER NOT NULL,
                model TEXT NOT NULL DEFAULT ''
            )"""
        )
        db.execute(
            "INSERT INTO messages_v1_clean(id,role,content,created_ms,model) SELECT id,role,content,created_ms,model FROM messages"
        )
        db.execute("DROP TABLE messages")
        db.execute("ALTER TABLE messages_v1_clean RENAME TO messages")
    db.execute("CREATE INDEX IF NOT EXISTS messages_recent ON messages(id DESC)")
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_thread_messages_tid ON thread_messages(thread_id, message_id DESC)"
    )
    db.execute(
        "INSERT OR IGNORE INTO thread_messages(message_id, thread_id) SELECT id, ? FROM messages",
        (DEFAULT_THREAD_ID,),
    )

    db.execute(
        """CREATE TABLE IF NOT EXISTS projects(
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            workspace_path TEXT NOT NULL DEFAULT '',
            instructions TEXT NOT NULL DEFAULT '',
            pinned INTEGER NOT NULL DEFAULT 0,
            collapsed INTEGER NOT NULL DEFAULT 0,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_ms INTEGER NOT NULL,
            updated_ms INTEGER NOT NULL
        )"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS threads(
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            project_id TEXT NOT NULL DEFAULT '',
            pinned INTEGER NOT NULL DEFAULT 0,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_ms INTEGER NOT NULL,
            updated_ms INTEGER NOT NULL
        )"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS state_kv(
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )"""
    )
    try:
        db.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(message_id UNINDEXED, thread_id UNINDEXED, content_folded, tokenize='unicode61')"
        )
        db.execute(
            """CREATE TRIGGER IF NOT EXISTS trg_messages_after_delete_fts
               AFTER DELETE ON messages
               BEGIN
                   DELETE FROM messages_fts WHERE message_id = OLD.id;
               END"""
        )
        orphan_row = db.execute(
            "SELECT 1 FROM messages_fts WHERE CAST(message_id AS INTEGER) NOT IN (SELECT id FROM messages) LIMIT 1"
        ).fetchone()
        if orphan_row is not None:
            db.execute(
                "DELETE FROM messages_fts WHERE CAST(message_id AS INTEGER) NOT IN (SELECT id FROM messages)"
            )
            db.execute("DELETE FROM state_kv WHERE key='fts_sync_sig'")
    except sqlite3.Error:
        pass

    now = int(time.time() * 1000)
    thread_count = db.execute("SELECT COUNT(*) FROM threads").fetchone()[0]
    if thread_count == 0:
        first_user = db.execute(
            "SELECT content, MIN(created_ms), MAX(created_ms) FROM messages WHERE role='user'"
        ).fetchone()
        any_msg = db.execute(
            "SELECT MIN(created_ms), MAX(created_ms) FROM messages"
        ).fetchone()
        initial_title = (
            _derive_title_from_prompt(first_user[0])
            if (first_user and first_user[0])
            else DEFAULT_THREAD_TITLE
        )
        c_ms = int((any_msg[0] if any_msg and any_msg[0] else now) or now)
        u_ms = int((any_msg[1] if any_msg and any_msg[1] else now) or now)
        db.execute(
            """INSERT OR IGNORE INTO threads(id,title,project_id,pinned,sort_order,created_ms,updated_ms)
               VALUES(?,?,?,?,?,?,?)""",
            (DEFAULT_THREAD_ID, initial_title, "", 0, 0, c_ms, u_ms),
        )
        db.execute(
            "INSERT OR REPLACE INTO state_kv(key,value) VALUES('active_thread_id',?)",
            (DEFAULT_THREAD_ID,),
        )
    else:
        orphan_threads = db.execute(
            """SELECT DISTINCT tm.thread_id FROM thread_messages tm
               LEFT JOIN threads t ON t.id = tm.thread_id
               WHERE t.id IS NULL"""
        ).fetchall()
        for (orphan_id,) in orphan_threads:
            oid = str(orphan_id or DEFAULT_THREAD_ID)
            first_u = db.execute(
                """SELECT m.content, MIN(m.created_ms), MAX(m.created_ms)
                   FROM messages m JOIN thread_messages tm ON tm.message_id = m.id
                   WHERE tm.thread_id=? AND m.role='user'""",
                (oid,),
            ).fetchone()
            title = _derive_title_from_prompt(first_u[0]) if (first_u and first_u[0]) else DEFAULT_THREAD_TITLE
            c_ms = int((first_u[1] if first_u and first_u[1] else now) or now)
            u_ms = int((first_u[2] if first_u and first_u[2] else now) or now)
            db.execute(
                """INSERT OR IGNORE INTO threads(id,title,project_id,pinned,sort_order,created_ms,updated_ms)
                   VALUES(?,?,?,?,?,?,?)""",
                (oid, title, "", 0, 0, c_ms, u_ms),
            )

    active_row = db.execute(
        "SELECT value FROM state_kv WHERE key='active_thread_id'"
    ).fetchone()
    active_id = str(active_row[0]) if active_row and active_row[0] else ""
    exists = (
        db.execute("SELECT 1 FROM threads WHERE id=?", (active_id,)).fetchone()
        if active_id
        else None
    )
    if not exists:
        fallback = db.execute(
            "SELECT id FROM threads ORDER BY pinned DESC, sort_order ASC, updated_ms DESC LIMIT 1"
        ).fetchone()
        chosen = str(fallback[0]) if fallback else DEFAULT_THREAD_ID
        db.execute(
            "INSERT OR REPLACE INTO state_kv(key,value) VALUES('active_thread_id',?)",
            (chosen,),
        )
    db.execute("PRAGMA user_version = 2")


def _migrate_to_v3(db: sqlite3.Connection) -> None:
    meta_cols = {row[1] for row in db.execute("PRAGMA table_info(message_meta)").fetchall()}
    if "spoken_text" not in meta_cols:
        db.execute("ALTER TABLE message_meta ADD COLUMN spoken_text TEXT NOT NULL DEFAULT ''")
    db.execute(
        """CREATE TABLE IF NOT EXISTS message_surfaces(
            message_id INTEGER PRIMARY KEY,
            surface_id TEXT NOT NULL,
            version TEXT NOT NULL DEFAULT '1.0',
            surface_json TEXT NOT NULL,
            updated_ms INTEGER NOT NULL
        )"""
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_message_surfaces_sid ON message_surfaces(surface_id)"
    )
    try:
        db.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(message_id UNINDEXED, thread_id UNINDEXED, content_folded, tokenize='unicode61')"
        )
        db.execute(
            """CREATE TRIGGER IF NOT EXISTS trg_messages_after_delete_fts
               AFTER DELETE ON messages
               BEGIN
                   DELETE FROM messages_fts WHERE message_id = OLD.id;
               END"""
        )
        orphan_row = db.execute(
            "SELECT 1 FROM messages_fts WHERE CAST(message_id AS INTEGER) NOT IN (SELECT id FROM messages) LIMIT 1"
        ).fetchone()
        if orphan_row is not None:
            db.execute(
                "DELETE FROM messages_fts WHERE CAST(message_id AS INTEGER) NOT IN (SELECT id FROM messages)"
            )
            db.execute("DELETE FROM state_kv WHERE key='fts_sync_sig'")
    except sqlite3.Error:
        pass
    db.execute("PRAGMA user_version = 3")


def _ensure_fts_purge_trigger(db: sqlite3.Connection) -> bool:
    """Idempotently install AFTER DELETE trigger on messages and purge legacy FTS orphans."""
    try:
        done_row = db.execute(
            "SELECT value FROM state_kv WHERE key='fts_purge_trigger_v1'"
        ).fetchone()
        if done_row and str(done_row[0] or "") == "1":
            return False
        db.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(message_id UNINDEXED, thread_id UNINDEXED, content_folded, tokenize='unicode61')"
        )
        db.execute(
            """CREATE TRIGGER IF NOT EXISTS trg_messages_after_delete_fts
               AFTER DELETE ON messages
               BEGIN
                   DELETE FROM messages_fts WHERE message_id = OLD.id;
               END"""
        )
        orphan_row = db.execute(
            "SELECT 1 FROM messages_fts WHERE CAST(message_id AS INTEGER) NOT IN (SELECT id FROM messages) LIMIT 1"
        ).fetchone()
        if orphan_row is not None:
            db.execute(
                "DELETE FROM messages_fts WHERE CAST(message_id AS INTEGER) NOT IN (SELECT id FROM messages)"
            )
            db.execute("DELETE FROM state_kv WHERE key='fts_sync_sig'")
        db.execute(
            "INSERT OR REPLACE INTO state_kv(key, value) VALUES('fts_purge_trigger_v1', '1')"
        )
        return True
    except sqlite3.Error:
        return False


def _ensure_schema_and_migrate(db: sqlite3.Connection) -> bool:
    uv_row = db.execute("PRAGMA user_version").fetchone()
    uv = int(uv_row[0] or 0) if uv_row else 0
    changed = False
    if uv < 2:
        _migrate_to_v2(db)
        changed = True
    if uv < 3:
        _migrate_to_v3(db)
        changed = True
    if _ensure_fts_purge_trigger(db):
        changed = True
    return changed


def _connect() -> sqlite3.Connection:
    target = path()
    db: sqlite3.Connection | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        parent = target.parent.stat()
        if parent.st_uid != os.getuid():
            raise HistoryError("history_owner_mismatch")
        os.chmod(target.parent, 0o700)
        if not target.exists():
            fd = os.open(target, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            os.close(fd)
        info = target.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise HistoryError("history_file_unsafe")
        os.chmod(target, 0o600)
        db = sqlite3.connect(target, timeout=5.0)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute("PRAGMA busy_timeout=5000")
        if _ensure_schema_and_migrate(db):
            db.commit()
        return db
    except HistoryError:
        if db is not None:
            try:
                db.close()
            except Exception:
                pass
        raise
    except (OSError, sqlite3.Error) as exc:
        if db is not None:
            try:
                db.close()
            except Exception:
                pass
        raise HistoryError("history_open_failed") from exc
    except BaseException:
        if db is not None:
            try:
                db.close()
            except Exception:
                pass
        raise


def _resolve_active_thread_id(db: sqlite3.Connection, requested: str | None = None) -> str:
    req = str(requested or "").strip()
    if req:
        exists = db.execute("SELECT 1 FROM threads WHERE id=?", (req,)).fetchone()
        if exists:
            return req
    row = db.execute("SELECT value FROM state_kv WHERE key='active_thread_id'").fetchone()
    if row and row[0]:
        active = str(row[0])
        if db.execute("SELECT 1 FROM threads WHERE id=?", (active,)).fetchone():
            return active
    first = db.execute(
        "SELECT id FROM threads ORDER BY pinned DESC, sort_order ASC, updated_ms DESC LIMIT 1"
    ).fetchone()
    return str(first[0]) if first else DEFAULT_THREAD_ID


def get_active_thread_id() -> str:
    db = _connect()
    try:
        return _resolve_active_thread_id(db)
    finally:
        db.close()


def get_active_project_context() -> dict:
    """Return active thread and its associated project (if any) for agent/chat context."""
    db = _connect()
    try:
        tid = _resolve_active_thread_id(db)
        t_row = db.execute(
            "SELECT id, title, project_id FROM threads WHERE id=?", (tid,)
        ).fetchone()
        if not t_row:
            return {
                "threadId": tid,
                "threadTitle": DEFAULT_THREAD_TITLE,
                "project": None,
                "projectName": "",
                "workspacePath": "",
                "instructions": "",
            }
        pid = str(t_row[2] or "")
        proj = None
        if pid:
            p_row = db.execute(
                "SELECT id, name, workspace_path, instructions FROM projects WHERE id=?",
                (pid,),
            ).fetchone()
            if p_row:
                proj = {
                    "id": str(p_row[0]),
                    "name": str(p_row[1]),
                    "workspacePath": str(p_row[2] or ""),
                    "instructions": str(p_row[3] or ""),
                }
        return {
            "threadId": str(t_row[0]),
            "threadTitle": str(t_row[1]),
            "project": proj,
            "projectName": proj["name"] if proj else "",
            "workspacePath": proj["workspacePath"] if proj else "",
            "instructions": proj["instructions"] if proj else "",
        }
    except sqlite3.Error:
        return {
            "threadId": DEFAULT_THREAD_ID,
            "threadTitle": DEFAULT_THREAD_TITLE,
            "project": None,
            "projectName": "",
            "workspacePath": "",
            "instructions": "",
        }
    finally:
        db.close()


def _query_threads(db: sqlite3.Connection) -> list[dict]:
    rows = db.execute(
        """SELECT t.id, t.title, t.project_id, t.pinned, t.sort_order, t.created_ms, t.updated_ms,
                  COUNT(tm.message_id) AS msg_count,
                  (SELECT m2.content FROM messages m2
                   JOIN thread_messages tm2 ON tm2.message_id = m2.id
                   WHERE tm2.thread_id = t.id ORDER BY m2.id DESC LIMIT 1) AS last_preview
           FROM threads t
           LEFT JOIN thread_messages tm ON tm.thread_id = t.id
           GROUP BY t.id
           ORDER BY t.pinned DESC, t.sort_order ASC, t.updated_ms DESC, t.created_ms DESC
           LIMIT ?""",
        (MAX_THREADS,),
    ).fetchall()
    return [
        {
            "id": str(r[0]),
            "title": str(r[1]),
            "projectId": str(r[2] or ""),
            "pinned": bool(r[3]),
            "sortOrder": int(r[4] or 0),
            "createdMs": int(r[5] or 0),
            "updatedMs": int(r[6] or 0),
            "messageCount": int(r[7] or 0),
            "preview": _clean_title(str(r[8] or ""), default="", limit=90),
        }
        for r in rows
    ]


def _query_projects(db: sqlite3.Connection) -> list[dict]:
    rows = db.execute(
        """SELECT p.id, p.name, p.workspace_path, p.instructions, p.pinned, p.collapsed,
                  p.sort_order, p.created_ms, p.updated_ms,
                  COUNT(t.id) AS thread_count
           FROM projects p
           LEFT JOIN threads t ON t.project_id = p.id
           GROUP BY p.id
           ORDER BY p.pinned DESC, p.sort_order ASC, p.updated_ms DESC, p.created_ms DESC
           LIMIT ?""",
        (MAX_PROJECTS,),
    ).fetchall()
    return [
        {
            "id": str(r[0]),
            "name": str(r[1]),
            "workspacePath": str(r[2] or ""),
            "instructions": str(r[3] or ""),
            "pinned": bool(r[4]),
            "collapsed": bool(r[5]),
            "sortOrder": int(r[6] or 0),
            "createdMs": int(r[7] or 0),
            "updatedMs": int(r[8] or 0),
            "threadCount": int(r[9] or 0),
        }
        for r in rows
    ]


def normalize_message_record(record: dict) -> dict:
    """Ensure legacy persisted message dicts without `interrupted` read cleanly."""
    if not isinstance(record, dict):
        return {}
    out = dict(record)
    is_int = bool(out.get("interrupted", False))
    out["interrupted"] = is_int
    if "stopReason" not in out or out.get("stopReason") is None:
        out["stopReason"] = "cancelled" if is_int else ""
    else:
        out["stopReason"] = str(out["stopReason"])
    if "reasoning" in out and out["reasoning"] is None:
        out["reasoning"] = ""
    if "spokenText" in out and out["spokenText"] is None:
        out["spokenText"] = ""
    return out


def _encode_validated_surface(ui_surface: Any) -> tuple[str, str, str] | None:
    if not isinstance(ui_surface, dict):
        return None
    try:
        import a2ui_validator

        raw_cs = ui_surface.get("createSurface") if isinstance(ui_surface.get("createSurface"), dict) else {}
        raw_meta = raw_cs.get("surfaceMeta") if isinstance(raw_cs.get("surfaceMeta"), dict) else {}
        is_gen = str(raw_meta.get("sourceKind") or raw_meta.get("kind") or "").strip().lower() == "generative"
        is_tainted = bool(raw_meta.get("tainted", False))

        clean, err = a2ui_validator.validate_and_sanitize_surface(
            ui_surface,
            max_bytes=MAX_SURFACE_BYTES,
            untrusted_generative=is_gen,
            tainted=is_tainted,
        )
        if err or not clean:
            return None
        cs = clean.get("createSurface") or {}
        sid = str(cs.get("surfaceId") or "").strip()
        ver = str(clean.get("version") or "1.0").strip()
        encoded = json.dumps(clean, ensure_ascii=False, separators=(",", ":"))
        if not sid or len(encoded.encode("utf-8")) > MAX_SURFACE_BYTES:
            return None
        return sid, ver, encoded
    except Exception:
        return None


def _query_messages(
    db: sqlite3.Connection, thread_id: str, limit: int = 60, before_id: int = 0
) -> list[dict]:
    limit = max(1, min(100, int(limit)))
    before = max(0, int(before_id or 0))
    if before:
        rows = db.execute(
            "SELECT m.id,m.role,m.content,m.created_ms,m.model,"
            "COALESCE(mm.interrupted,0),COALESCE(mm.stop_reason,''),"
            "COALESCE(mm.reasoning,''),COALESCE(mm.spoken_text,'') "
            "FROM messages m "
            "JOIN thread_messages tm ON tm.message_id = m.id "
            "LEFT JOIN message_meta mm ON mm.message_id = m.id "
            "WHERE tm.thread_id=? AND m.id<? ORDER BY m.id DESC LIMIT ?",
            (thread_id, before, limit),
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT m.id,m.role,m.content,m.created_ms,m.model,"
            "COALESCE(mm.interrupted,0),COALESCE(mm.stop_reason,''),"
            "COALESCE(mm.reasoning,''),COALESCE(mm.spoken_text,'') "
            "FROM messages m "
            "JOIN thread_messages tm ON tm.message_id = m.id "
            "LEFT JOIN message_meta mm ON mm.message_id = m.id "
            "WHERE tm.thread_id=? ORDER BY m.id DESC LIMIT ?",
            (thread_id, limit),
        ).fetchall()

    # Hydrate A2UI surfaces only for the latest HYDRATE_SURFACE_LIMIT (20) messages to keep payloads bounded.
    surface_map: dict[int, dict] = {}
    recent_ids = [int(r[0]) for r in rows[:HYDRATE_SURFACE_LIMIT] if r[1] == "assistant"]
    if recent_ids:
        placeholders = ",".join("?" for _ in recent_ids)
        surf_rows = db.execute(
            f"SELECT message_id, surface_json FROM message_surfaces WHERE message_id IN ({placeholders})",
            tuple(recent_ids),
        ).fetchall()
        for mid, sjson in surf_rows:
            if not sjson or len(str(sjson).encode("utf-8", errors="ignore")) > MAX_SURFACE_BYTES + 256:
                continue
            try:
                parsed_surf = json.loads(str(sjson))
                if isinstance(parsed_surf, dict) and isinstance(parsed_surf.get("createSurface"), dict):
                    surface_map[int(mid)] = parsed_surf
            except Exception:
                continue

    result: list[dict] = []
    for row in reversed(rows):
        is_int = bool(row[5])
        stop_r = str(row[6] or ("cancelled" if is_int else ""))
        item: dict[str, Any] = {
            "id": row[0],
            "role": row[1],
            "content": row[2],
            "createdMs": row[3],
            "model": row[4],
            "interrupted": is_int,
            "stopReason": stop_r,
        }
        if row[7]:
            item["reasoning"] = str(row[7])
        if row[8]:
            item["spokenText"] = str(row[8])
        if int(row[0]) in surface_map:
            item["uiSurface"] = surface_map[int(row[0])]
        result.append(item)
    return result


def _has_more_messages(db: sqlite3.Connection, thread_id: str, msgs: list[dict]) -> bool:
    if not msgs:
        return False
    oldest_id = int(msgs[0].get("id") or 0)
    if oldest_id <= 0:
        return False
    row = db.execute(
        """SELECT 1 FROM messages m
           JOIN thread_messages tm ON tm.message_id = m.id
           WHERE tm.thread_id=? AND m.id<? LIMIT 1""",
        (thread_id, oldest_id),
    ).fetchone()
    return row is not None


def load(limit: int = 60, before_id: int = 0, thread_id: str | None = None) -> list[dict]:
    db = _connect()
    try:
        _maybe_repair_missed_sep_rows(db)
        tid = _resolve_active_thread_id(db, thread_id)
        return _query_messages(db, tid, limit=limit, before_id=before_id)
    except sqlite3.Error as exc:
        raise HistoryError("history_read_failed") from exc
    finally:
        db.close()


def load_with_workspace(
    limit: int = 60, before_id: int = 0, thread_id: str | None = None
) -> dict:
    db = _connect()
    try:
        _maybe_repair_missed_sep_rows(db)
        tid = _resolve_active_thread_id(db, thread_id)
        msgs = _query_messages(db, tid, limit=limit, before_id=before_id)
        return {
            "messages": msgs,
            "hasMore": _has_more_messages(db, tid, msgs),
            "activeThreadId": tid,
            "threads": _query_threads(db),
            "projects": _query_projects(db),
        }
    except sqlite3.Error as exc:
        raise HistoryError("history_read_failed") from exc
    finally:
        db.close()


def _trim(db: sqlite3.Connection, thread_id: str) -> None:
    cutoff = db.execute(
        """SELECT m.id FROM messages m
           JOIN thread_messages tm ON tm.message_id = m.id
           WHERE tm.thread_id=? ORDER BY m.id DESC LIMIT 1 OFFSET ?""",
        (thread_id, MAX_ROWS - 1),
    ).fetchone()
    if cutoff:
        db.execute(
            """DELETE FROM message_surfaces WHERE message_id IN (
                   SELECT message_id FROM thread_messages WHERE thread_id=? AND message_id<?
               )""",
            (thread_id, cutoff[0]),
        )
        db.execute(
            """DELETE FROM message_meta WHERE message_id IN (
                   SELECT message_id FROM thread_messages WHERE thread_id=? AND message_id<?
               )""",
            (thread_id, cutoff[0]),
        )
        db.execute(
            """DELETE FROM messages WHERE id IN (
                   SELECT message_id FROM thread_messages WHERE thread_id=? AND message_id<?
               )""",
            (thread_id, cutoff[0]),
        )
        try:
            db.execute(
                """DELETE FROM messages_fts WHERE CAST(message_id AS INTEGER) IN (
                       SELECT message_id FROM thread_messages WHERE thread_id=? AND message_id<?
                   )""",
                (thread_id, cutoff[0]),
            )
            db.execute("DELETE FROM state_kv WHERE key='fts_sync_sig'")
        except sqlite3.Error:
            pass
        db.execute(
            "DELETE FROM thread_messages WHERE thread_id=? AND message_id<?",
            (thread_id, cutoff[0]),
        )


def _touch_thread_on_message(
    db: sqlite3.Connection, thread_id: str, user_text: str | None, now_ms: int
) -> None:
    row = db.execute(
        "SELECT title FROM threads WHERE id=?", (thread_id,)
    ).fetchone()
    if not row:
        title = _derive_title_from_prompt(user_text or "") if user_text else DEFAULT_THREAD_TITLE
        db.execute(
            """INSERT INTO threads(id,title,project_id,pinned,sort_order,created_ms,updated_ms)
               VALUES(?,?,?,?,?,?,?)""",
            (thread_id, title, "", 0, 0, now_ms, now_ms),
        )
        return
    current_title = str(row[0] or "")
    if user_text and current_title in (DEFAULT_THREAD_TITLE, "Cuộc trò chuyện mới", "Untitled", ""):
        msg_count = db.execute(
            """SELECT COUNT(*) FROM messages m
               JOIN thread_messages tm ON tm.message_id = m.id
               WHERE tm.thread_id=? AND m.role='user'""",
            (thread_id,),
        ).fetchone()[0]
        if msg_count <= 1:
            new_title = _derive_title_from_prompt(user_text)
            db.execute(
                "UPDATE threads SET title=?, updated_ms=? WHERE id=?",
                (new_title, now_ms, thread_id),
            )
            return
    db.execute("UPDATE threads SET updated_ms=? WHERE id=?", (now_ms, thread_id))


def append(
    role: str,
    content: str,
    model: str = "",
    thread_id: str | None = None,
    *,
    interrupted: bool = False,
    stop_reason: str = "",
    reasoning: str = "",
    spoken_text: str = "",
    ui_surface: dict | None = None,
) -> int:
    if role not in ("user", "assistant"):
        raise HistoryError("invalid_role")
    raw_content = str(content or "").strip()
    raw_reasoning = str(reasoning or "").strip()[:MAX_CONTENT]
    raw_spoken = str(spoken_text or "").strip()[:MAX_SPOKEN_TEXT]
    if not raw_content and interrupted and raw_reasoning:
        raw_content = "[Interrupted during reasoning]"
    if not raw_content:
        raise HistoryError("empty_content")
    value = raw_content[:MAX_CONTENT]
    model = str(model)[:160]
    int_flag = 1 if (interrupted and role == "assistant") else 0
    eff_stop = str(stop_reason or ("cancelled" if int_flag else ""))[:64]
    encoded_surface = _encode_validated_surface(ui_surface) if role == "assistant" else None
    db = _connect()
    try:
        tid = _resolve_active_thread_id(db, thread_id)
        now = int(time.time() * 1000)
        with db:
            cursor = db.execute(
                "INSERT INTO messages(role,content,created_ms,model) VALUES(?,?,?,?)",
                (role, value, now, model),
            )
            msg_id = int(cursor.lastrowid)
            if role == "assistant" and (int_flag or eff_stop or raw_reasoning or raw_spoken):
                db.execute(
                    "INSERT OR REPLACE INTO message_meta(message_id,interrupted,stop_reason,reasoning,spoken_text) VALUES(?,?,?,?,?)",
                    (msg_id, int_flag, eff_stop, raw_reasoning, raw_spoken),
                )
            if encoded_surface is not None:
                sid, sver, sjson = encoded_surface
                db.execute(
                    "INSERT OR REPLACE INTO message_surfaces(message_id,surface_id,version,surface_json,updated_ms) VALUES(?,?,?,?,?)",
                    (msg_id, sid, sver, sjson, now),
                )
            db.execute(
                "INSERT OR REPLACE INTO thread_messages(message_id,thread_id) VALUES(?,?)",
                (msg_id, tid),
            )
            _touch_thread_on_message(db, tid, value if role == "user" else None, now)
            _trim(db, tid)
        return msg_id
    except sqlite3.Error as exc:
        raise HistoryError("history_write_failed") from exc
    finally:
        db.close()


def append_exchange(
    user_text: str,
    assistant_text: str,
    model: str = "",
    thread_id: str | None = None,
    *,
    interrupted: bool = False,
    stop_reason: str = "",
    reasoning: str = "",
    spoken_text: str = "",
    ui_surface: dict | None = None,
) -> tuple[int, int]:
    user = str(user_text or "").strip()[:MAX_CONTENT]
    raw_reasoning = str(reasoning or "").strip()[:MAX_CONTENT]
    raw_spoken = str(spoken_text or "").strip()[:MAX_SPOKEN_TEXT]
    assistant = str(assistant_text or "").strip()[:MAX_CONTENT]
    if not assistant and interrupted and raw_reasoning:
        assistant = "[Interrupted during reasoning]"
    if not user or not assistant:
        raise HistoryError("empty_content")
    model = str(model)[:160]
    int_flag = 1 if interrupted else 0
    eff_stop = str(stop_reason or ("cancelled" if int_flag else ""))[:64]
    encoded_surface = _encode_validated_surface(ui_surface)
    db = _connect()
    try:
        tid = _resolve_active_thread_id(db, thread_id)
        now = int(time.time() * 1000)
        with db:
            user_cursor = db.execute(
                "INSERT INTO messages(role,content,created_ms,model) VALUES('user',?,?,?)",
                (user, now, model),
            )
            u_id = int(user_cursor.lastrowid)
            db.execute(
                "INSERT OR REPLACE INTO thread_messages(message_id,thread_id) VALUES(?,?)",
                (u_id, tid),
            )
            assistant_cursor = db.execute(
                "INSERT INTO messages(role,content,created_ms,model) VALUES('assistant',?,?,?)",
                (assistant, now + 1, model),
            )
            a_id = int(assistant_cursor.lastrowid)
            if int_flag or eff_stop or raw_reasoning or raw_spoken:
                db.execute(
                    "INSERT OR REPLACE INTO message_meta(message_id,interrupted,stop_reason,reasoning,spoken_text) VALUES(?,?,?,?,?)",
                    (a_id, int_flag, eff_stop, raw_reasoning, raw_spoken),
                )
            if encoded_surface is not None:
                sid, sver, sjson = encoded_surface
                db.execute(
                    "INSERT OR REPLACE INTO message_surfaces(message_id,surface_id,version,surface_json,updated_ms) VALUES(?,?,?,?,?)",
                    (a_id, sid, sver, sjson, now + 1),
                )
            db.execute(
                "INSERT OR REPLACE INTO thread_messages(message_id,thread_id) VALUES(?,?)",
                (a_id, tid),
            )
            _touch_thread_on_message(db, tid, user, now + 1)
            _trim(db, tid)
        return u_id, a_id
    except sqlite3.Error as exc:
        raise HistoryError("history_write_failed") from exc
    finally:
        db.close()


def update_message_artifacts(
    message_id: int,
    *,
    content: str | None = None,
    spoken_text: str | None = None,
    ui_surface: dict | None = None,
) -> bool:
    """Update an existing assistant turn's final text, spoken_text, and/or A2UI surface once after post-hooks."""
    mid = int(message_id or 0)
    if mid <= 0:
        return False
    encoded_surface = _encode_validated_surface(ui_surface) if ui_surface is not None else None
    clean_spoken = str(spoken_text).strip()[:MAX_SPOKEN_TEXT] if spoken_text is not None else None
    clean_content = str(content).strip()[:MAX_CONTENT] if content is not None else None
    if not clean_content and clean_spoken is None and encoded_surface is None:
        return False
    db = _connect()
    try:
        now = int(time.time() * 1000)
        with db:
            if clean_content:
                db.execute("UPDATE messages SET content=? WHERE id=?", (clean_content, mid))
                db.execute("DELETE FROM state_kv WHERE key='fts_sync_sig'")
            if clean_spoken is not None:
                row = db.execute(
                    "SELECT interrupted, stop_reason, reasoning FROM message_meta WHERE message_id=?",
                    (mid,),
                ).fetchone()
                if row:
                    db.execute(
                        "UPDATE message_meta SET spoken_text=? WHERE message_id=?",
                        (clean_spoken, mid),
                    )
                elif clean_spoken:
                    db.execute(
                        "INSERT OR REPLACE INTO message_meta(message_id,interrupted,stop_reason,reasoning,spoken_text) VALUES(?,0,'','',?)",
                        (mid, clean_spoken),
                    )
            if encoded_surface is not None:
                sid, sver, sjson = encoded_surface
                db.execute(
                    "INSERT OR REPLACE INTO message_surfaces(message_id,surface_id,version,surface_json,updated_ms) VALUES(?,?,?,?,?)",
                    (mid, sid, sver, sjson, now),
                )
        return True
    except sqlite3.Error:
        return False
    finally:
        db.close()


def get_surface_by_id(surface_id: str) -> tuple[int, dict] | None:
    sid = str(surface_id or "").strip()
    if not sid:
        return None
    db = _connect()
    try:
        row = db.execute(
            "SELECT message_id, surface_json FROM message_surfaces WHERE surface_id=? ORDER BY updated_ms DESC LIMIT 1",
            (sid,),
        ).fetchone()
        if not row:
            return None
        parsed = json.loads(str(row[1] or ""))
        if isinstance(parsed, dict) and isinstance(parsed.get("createSurface"), dict):
            return int(row[0]), parsed
        return None
    except Exception:
        return None
    finally:
        db.close()


def patch_surface_by_id(
    surface_id: str,
    patches: list[tuple[str, Any]] | None = None,
    *,
    lock_resolution: str = "",
    outcome_summary: str = "",
) -> dict | None:
    """Apply A2UI v1.0 `updateDataModel` patches and optional confirm lock in SQLite."""
    sid = str(surface_id or "").strip()
    if not sid:
        return None
    import a2ui_validator

    db = _connect()
    try:
        row = db.execute(
            "SELECT message_id, surface_json FROM message_surfaces WHERE surface_id=? ORDER BY updated_ms DESC LIMIT 1",
            (sid,),
        ).fetchone()
        if not row:
            return None
        mid = int(row[0])
        surf = json.loads(str(row[1] or ""))
        if not isinstance(surf, dict) or not isinstance(surf.get("createSurface"), dict):
            return None
        for ptr, val in (patches or []):
            surf = a2ui_validator.apply_update_data_model(surf, str(ptr), val)
        if lock_resolution:
            surf = a2ui_validator.lock_confirmation_surface(
                surf,
                resolution=lock_resolution,
                outcome_summary=outcome_summary,
            )
        encoded = _encode_validated_surface(surf)
        if encoded is None:
            return None
        nsid, nver, njson = encoded
        now = int(time.time() * 1000)
        with db:
            db.execute(
                "INSERT OR REPLACE INTO message_surfaces(message_id,surface_id,version,surface_json,updated_ms) VALUES(?,?,?,?,?)",
                (mid, nsid, nver, njson, now),
            )
        return json.loads(njson)
    except Exception:
        return None
    finally:
        db.close()


def _lock_confirm_surfaces_in_db(
    db: sqlite3.Connection,
    confirm_id: str = "",
    resolution: str = "confirmed",
    outcome_summary: str = "",
) -> list[dict]:
    import a2ui_validator

    cid = str(confirm_id or "").strip()
    updated: list[dict] = []
    rows = db.execute(
        "SELECT message_id, surface_id, surface_json FROM message_surfaces ORDER BY updated_ms DESC LIMIT 30"
    ).fetchall()
    now = int(time.time() * 1000)
    for mid, _sid, sjson in rows:
        try:
            surf = json.loads(str(sjson or ""))
        except Exception:
            continue
        cs = surf.get("createSurface") if isinstance(surf, dict) else None
        if not isinstance(cs, dict):
            continue
        meta = cs.get("surfaceMeta") if isinstance(cs.get("surfaceMeta"), dict) else {}
        dm = cs.get("dataModel") if isinstance(cs.get("dataModel"), dict) else {}
        surf_cid = str(meta.get("confirmId") or dm.get("confirmId") or "").strip()
        if not surf_cid and meta.get("kind") != "confirmation":
            continue
        if cid and surf_cid != cid:
            continue
        if dm.get("resolved") is True:
            continue
        locked = a2ui_validator.lock_confirmation_surface(
            surf,
            resolution=resolution,
            outcome_summary=outcome_summary,
        )
        encoded = _encode_validated_surface(locked)
        if encoded is None:
            continue
        nsid, nver, njson = encoded
        db.execute(
            "UPDATE message_surfaces SET surface_id=?, version=?, surface_json=?, updated_ms=? WHERE message_id=?",
            (nsid, nver, njson, now, int(mid)),
        )
        updated.append(json.loads(njson))
    return updated


def lock_confirm_surfaces(
    confirm_id: str = "",
    resolution: str = "confirmed",
    outcome_summary: str = "",
) -> list[dict]:
    """Lock persisted confirmation A2UI surfaces matching `confirm_id` (or all pending if empty)."""
    db = _connect()
    try:
        with db:
            return _lock_confirm_surfaces_in_db(
                db,
                confirm_id=confirm_id,
                resolution=resolution,
                outcome_summary=outcome_summary,
            )
    except Exception:
        return []
    finally:
        db.close()


def append_cancelled_prefix(
    user_text: str | None,
    partial_content: str = "",
    partial_reasoning: str = "",
    model: str = "",
    thread_id: str | None = None,
) -> dict:
    """Finalize an interrupted stream prefix into history only when non-empty output was delivered."""
    clean_content = str(partial_content or "").strip()
    clean_reasoning = str(partial_reasoning or "").strip()
    if not clean_content and not clean_reasoning:
        return {
            "saved": False,
            "interrupted": False,
            "stopReason": "cancelled",
            "reason": "empty_prefix",
            "userMessageId": 0,
            "assistantMessageId": 0,
        }
    eff_content = clean_content or "[Interrupted during reasoning]"
    clean_user = str(user_text or "").strip()
    if clean_user:
        u_id, a_id = append_exchange(
            clean_user,
            eff_content,
            model=model,
            thread_id=thread_id,
            interrupted=True,
            stop_reason="cancelled",
            reasoning=clean_reasoning,
        )
    else:
        u_id = 0
        a_id = append(
            "assistant",
            eff_content,
            model=model,
            thread_id=thread_id,
            interrupted=True,
            stop_reason="cancelled",
            reasoning=clean_reasoning,
        )
    return {
        "saved": True,
        "interrupted": True,
        "stopReason": "cancelled",
        "content": eff_content[:MAX_CONTENT],
        "reasoning": clean_reasoning[:MAX_CONTENT],
        "userMessageId": u_id,
        "assistantMessageId": a_id,
    }


def _cleanup_session_ephemera(thread_id: str) -> None:
    try:
        import spill_store
        spill_store.cleanup_session_spills(thread_id)
    except Exception:
        pass
    try:
        import context_policy
        context_policy.clear_context_updates(thread_id)
    except Exception:
        pass


def delete_last_turn(
    thread_id: str | None = None,
    include_user: bool = True,
    message_id: int | None = None,
) -> dict[str, Any]:
    """Delete the discarded assistant turn (and optionally its paired user prompt) from SQLite."""
    db = _connect()
    try:
        tid = _resolve_active_thread_id(db, thread_id)
        target_id: int | None = None
        if message_id is not None:
            try:
                mid = int(message_id)
            except (TypeError, ValueError):
                mid = 0
            if mid > 0:
                row = db.execute(
                    """SELECT m.id, m.role
                       FROM thread_messages tm
                       JOIN messages m ON m.id = tm.message_id
                       WHERE tm.thread_id = ? AND m.id = ?""",
                    (tid, mid),
                ).fetchone()
                if not row or row[1] != "assistant":
                    return {"deletedIds": [], "deletedCount": 0, "threadId": tid}
                target_id = int(row[0])
        if target_id is None:
            row = db.execute(
                """SELECT m.id
                   FROM thread_messages tm
                   JOIN messages m ON m.id = tm.message_id
                   WHERE tm.thread_id = ? AND m.role = 'assistant'
                   ORDER BY m.id DESC
                   LIMIT 1""",
                (tid,),
            ).fetchone()
            if not row:
                return {"deletedIds": [], "deletedCount": 0, "threadId": tid}
            target_id = int(row[0])

        ids_to_delete: list[int] = [target_id]
        if include_user:
            prev = db.execute(
                """SELECT m.id, m.role
                   FROM thread_messages tm
                   JOIN messages m ON m.id = tm.message_id
                   WHERE tm.thread_id = ? AND m.id < ?
                   ORDER BY m.id DESC
                   LIMIT 1""",
                (tid, target_id),
            ).fetchone()
            if prev and prev[1] == "user":
                ids_to_delete.append(int(prev[0]))

        placeholders = ",".join("?" for _ in ids_to_delete)
        now = int(time.time() * 1000)
        with db:
            for tbl, col in (
                ("message_surfaces", "message_id"),
                ("message_meta", "message_id"),
                ("thread_messages", "message_id"),
                ("messages", "id"),
            ):
                try:
                    db.execute(f"DELETE FROM {tbl} WHERE {col} IN ({placeholders})", ids_to_delete)
                except sqlite3.Error:
                    pass
            try:
                db.execute(f"DELETE FROM messages_fts WHERE message_id IN ({placeholders})", ids_to_delete)
            except sqlite3.Error:
                pass
            db.execute("UPDATE threads SET updated_ms=? WHERE id=?", (now, tid))
        return {"deletedIds": ids_to_delete, "deletedCount": len(ids_to_delete), "threadId": tid}
    except sqlite3.Error as exc:
        raise HistoryError("history_delete_failed") from exc
    finally:
        db.close()


def clear(thread_id: str | None = None) -> None:
    db = _connect()
    try:
        tid = _resolve_active_thread_id(db, thread_id)
        now = int(time.time() * 1000)
        with db:
            db.execute(
                "DELETE FROM message_surfaces WHERE message_id IN (SELECT message_id FROM thread_messages WHERE thread_id=?)",
                (tid,),
            )
            db.execute(
                "DELETE FROM message_meta WHERE message_id IN (SELECT message_id FROM thread_messages WHERE thread_id=?)",
                (tid,),
            )
            db.execute(
                "DELETE FROM messages WHERE id IN (SELECT message_id FROM thread_messages WHERE thread_id=?)",
                (tid,),
            )
            try:
                db.execute("DELETE FROM messages_fts WHERE thread_id=?", (tid,))
                db.execute("DELETE FROM state_kv WHERE key='fts_sync_sig'")
            except sqlite3.Error:
                pass
            db.execute("DELETE FROM thread_messages WHERE thread_id=?", (tid,))
            db.execute(
                "UPDATE threads SET title=?, updated_ms=? WHERE id=?",
                (DEFAULT_THREAD_TITLE, now, tid),
            )
            _sync_project_workspace_to_session(db, tid, force_reset_ephemeral=True)
        _cleanup_session_ephemera(tid)
    except sqlite3.Error as exc:
        raise HistoryError("history_clear_failed") from exc
    finally:
        db.close()


def _sync_project_workspace_to_session(
    db: sqlite3.Connection, thread_id: str, force_reset_ephemeral: bool = False
) -> None:
    """When switching to a thread, sync its Project workspace_path and clear stale thread-specific prompts."""
    try:
        row = db.execute(
            """SELECT p.workspace_path FROM threads t
               JOIN projects p ON p.id = t.project_id
               WHERE t.id = ?""",
            (thread_id,),
        ).fetchone()
        import run_store
        ctx = run_store.load_session_context()
        prev_tid = str(ctx.get("activeThreadId") or "")
        changed = False
        has_pending_confirm = bool(
            ctx.get("pendingDeletePath")
            or ctx.get("pendingMemoryForget")
            or ctx.get("pendingSudoOp")
            or ctx.get("pendingClientAction")
            or ctx.get("pendingConfirmId")
        )
        switching_thread = (prev_tid and prev_tid != thread_id) or (
            not prev_tid and thread_id != DEFAULT_THREAD_ID and has_pending_confirm
        )
        if force_reset_ephemeral or switching_thread:
            ctx["pendingClarification"] = None
            ctx["pendingDeletePath"] = ""
            ctx["pendingDeleteConfirmId"] = ""
            ctx["pendingMemoryForget"] = None
            ctx["pendingSudoOp"] = None
            ctx["pendingClientAction"] = None
            ctx["pendingConfirmId"] = ""
            changed = True
            try:
                import permission_store
                permission_store.resolve_pending_confirmation(decision="cancel", source="thread_switch")
            except Exception:
                pass
            try:
                _lock_confirm_surfaces_in_db(db, confirm_id="", resolution="cancelled")
            except Exception:
                pass
        if prev_tid != thread_id:
            ctx["activeThreadId"] = thread_id
            changed = True
        resolved_ws = ""
        if row and row[0]:
            wpath = str(row[0]).strip()
            p = Path(wpath).expanduser()
            if p.is_dir():
                resolved_ws = str(p.resolve())
        if resolved_ws:
            if ctx.get("lastProject") != resolved_ws or ctx.get("lastDirectory") != resolved_ws:
                ctx["lastProject"] = resolved_ws
                ctx["lastDirectory"] = resolved_ws
                changed = True
        else:
            if ctx.get("lastProject"):
                ctx["lastProject"] = ""
                changed = True
        if changed:
            run_store.save_session_context(ctx)
    except Exception:
        pass


def execute_thread_action(payload: dict) -> dict:
    op = str(payload.get("op") or payload.get("subaction") or "list").strip().lower()
    db = _connect()
    try:
        now = int(time.time() * 1000)
        with db:
            if op == "list":
                tid = _resolve_active_thread_id(db, payload.get("threadId"))
                msgs = _query_messages(db, tid, limit=int(payload.get("limit") or 60))
                return {
                    "op": "list",
                    "activeThreadId": tid,
                    "threads": _query_threads(db),
                    "projects": _query_projects(db),
                    "messages": msgs,
                    "hasMore": _has_more_messages(db, tid, msgs),
                }

            if op == "create_thread":
                title = _clean_title(payload.get("title", ""), default=DEFAULT_THREAD_TITLE)
                project_id = str(payload.get("projectId") or "").strip()
                if project_id:
                    if not db.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
                        project_id = ""
                new_id = _gen_id("chat")
                min_order_row = db.execute(
                    "SELECT COALESCE(MIN(sort_order), 0) FROM threads WHERE project_id=?",
                    (project_id,),
                ).fetchone()
                sort_order = int(min_order_row[0] or 0) - 1
                db.execute(
                    """INSERT INTO threads(id,title,project_id,pinned,sort_order,created_ms,updated_ms)
                       VALUES(?,?,?,?,?,?,?)""",
                    (new_id, title, project_id, 0, sort_order, now, now),
                )
                if payload.get("select", True) is not False:
                    db.execute(
                        "INSERT OR REPLACE INTO state_kv(key,value) VALUES('active_thread_id',?)",
                        (new_id,),
                    )
                    _sync_project_workspace_to_session(db, new_id, force_reset_ephemeral=True)
                active_id = _resolve_active_thread_id(db)
                msgs = _query_messages(db, active_id, limit=60)
                return {
                    "op": "create_thread",
                    "threadId": new_id,
                    "activeThreadId": active_id,
                    "threads": _query_threads(db),
                    "projects": _query_projects(db),
                    "messages": msgs,
                    "hasMore": _has_more_messages(db, active_id, msgs),
                }

            if op == "select_thread":
                target_id = str(payload.get("threadId") or "").strip()
                if not target_id or not db.execute("SELECT 1 FROM threads WHERE id=?", (target_id,)).fetchone():
                    raise HistoryError("thread_not_found", "Selected chat thread does not exist.")
                db.execute(
                    "INSERT OR REPLACE INTO state_kv(key,value) VALUES('active_thread_id',?)",
                    (target_id,),
                )
                _sync_project_workspace_to_session(db, target_id)
                msgs = _query_messages(db, target_id, limit=int(payload.get("limit") or 60))
                return {
                    "op": "select_thread",
                    "activeThreadId": target_id,
                    "threads": _query_threads(db),
                    "projects": _query_projects(db),
                    "messages": msgs,
                    "hasMore": _has_more_messages(db, target_id, msgs),
                }

            if op == "rename_thread":
                target_id = str(payload.get("threadId") or "").strip()
                title = _clean_title(payload.get("title", ""), default="")
                if not target_id or not title:
                    raise HistoryError("invalid_thread_rename", "Provide a thread ID and non-empty title.")
                db.execute(
                    "UPDATE threads SET title=?, updated_ms=? WHERE id=?",
                    (title, now, target_id),
                )
                active_id = _resolve_active_thread_id(db)
                return {
                    "op": "rename_thread",
                    "threadId": target_id,
                    "activeThreadId": active_id,
                    "threads": _query_threads(db),
                    "projects": _query_projects(db),
                }

            if op == "pin_thread":
                target_id = str(payload.get("threadId") or "").strip()
                row = db.execute("SELECT pinned FROM threads WHERE id=?", (target_id,)).fetchone()
                if not row:
                    raise HistoryError("thread_not_found", "Chat thread not found.")
                desired = payload.get("pinned")
                new_pin = (0 if row[0] else 1) if desired is None else (1 if desired else 0)
                db.execute(
                    "UPDATE threads SET pinned=?, updated_ms=? WHERE id=?",
                    (new_pin, now, target_id),
                )
                active_id = _resolve_active_thread_id(db)
                return {
                    "op": "pin_thread",
                    "threadId": target_id,
                    "pinned": bool(new_pin),
                    "activeThreadId": active_id,
                    "threads": _query_threads(db),
                    "projects": _query_projects(db),
                }

            if op == "move_thread":
                target_id = str(payload.get("threadId") or "").strip()
                row = db.execute(
                    "SELECT project_id, pinned FROM threads WHERE id=?", (target_id,)
                ).fetchone()
                if not row:
                    raise HistoryError("thread_not_found", "Chat thread not found.")
                new_project_id = (
                    str(payload.get("projectId")).strip()
                    if "projectId" in payload and payload.get("projectId") is not None
                    else str(row[0] or "")
                )
                if new_project_id and not db.execute(
                    "SELECT 1 FROM projects WHERE id=?", (new_project_id,)
                ).fetchone():
                    new_project_id = ""
                db.execute(
                    "UPDATE threads SET project_id=?, updated_ms=? WHERE id=?",
                    (new_project_id, now, target_id),
                )
                siblings = [
                    r[0]
                    for r in db.execute(
                        """SELECT id FROM threads
                           WHERE project_id=? AND id!=?
                           ORDER BY pinned DESC, sort_order ASC, updated_ms DESC""",
                        (new_project_id, target_id),
                    ).fetchall()
                ]
                target_index = payload.get("targetIndex")
                if isinstance(target_index, int) and 0 <= target_index <= len(siblings):
                    siblings.insert(target_index, target_id)
                else:
                    siblings.insert(0, target_id)
                for idx, tid_item in enumerate(siblings):
                    db.execute("UPDATE threads SET sort_order=? WHERE id=?", (idx, tid_item))
                active_id = _resolve_active_thread_id(db)
                if target_id == active_id:
                    _sync_project_workspace_to_session(db, active_id)
                return {
                    "op": "move_thread",
                    "threadId": target_id,
                    "projectId": new_project_id,
                    "activeThreadId": active_id,
                    "threads": _query_threads(db),
                    "projects": _query_projects(db),
                }

            if op == "delete_thread":
                target_id = str(payload.get("threadId") or "").strip()
                if not target_id:
                    raise HistoryError("thread_not_found", "Chat thread not found.")
                prev_active = _resolve_active_thread_id(db)
                db.execute(
                    "DELETE FROM message_surfaces WHERE message_id IN (SELECT message_id FROM thread_messages WHERE thread_id=?)",
                    (target_id,),
                )
                db.execute(
                    "DELETE FROM message_meta WHERE message_id IN (SELECT message_id FROM thread_messages WHERE thread_id=?)",
                    (target_id,),
                )
                db.execute(
                    "DELETE FROM messages WHERE id IN (SELECT message_id FROM thread_messages WHERE thread_id=?)",
                    (target_id,),
                )
                try:
                    db.execute("DELETE FROM messages_fts WHERE thread_id=?", (target_id,))
                    db.execute("DELETE FROM state_kv WHERE key='fts_sync_sig'")
                except sqlite3.Error:
                    pass
                db.execute("DELETE FROM thread_messages WHERE thread_id=?", (target_id,))
                db.execute("DELETE FROM threads WHERE id=?", (target_id,))
                _cleanup_session_ephemera(target_id)
                remaining = db.execute(
                    "SELECT id FROM threads ORDER BY pinned DESC, sort_order ASC, updated_ms DESC LIMIT 1"
                ).fetchone()
                if not remaining:
                    fresh_id = DEFAULT_THREAD_ID
                    db.execute(
                        """INSERT INTO threads(id,title,project_id,pinned,sort_order,created_ms,updated_ms)
                           VALUES(?,?,?,?,?,?,?)""",
                        (fresh_id, DEFAULT_THREAD_TITLE, "", 0, 0, now, now),
                    )
                    next_active = fresh_id
                else:
                    next_active = str(remaining[0])
                current_active = _resolve_active_thread_id(db)
                switched = False
                if current_active == target_id or not db.execute(
                    "SELECT 1 FROM threads WHERE id=?", (current_active,)
                ).fetchone():
                    current_active = next_active
                    switched = True
                    db.execute(
                        "INSERT OR REPLACE INTO state_kv(key,value) VALUES('active_thread_id',?)",
                        (current_active,),
                    )
                _sync_project_workspace_to_session(
                    db, current_active, force_reset_ephemeral=(switched or prev_active == target_id)
                )
                msgs = _query_messages(db, current_active, limit=60)
                return {
                    "op": "delete_thread",
                    "deletedThreadId": target_id,
                    "activeThreadId": current_active,
                    "threads": _query_threads(db),
                    "projects": _query_projects(db),
                    "messages": msgs,
                    "hasMore": _has_more_messages(db, current_active, msgs),
                }

            if op == "clear_thread":
                target_id = str(payload.get("threadId") or "").strip() or _resolve_active_thread_id(db)
                if not target_id or not db.execute("SELECT 1 FROM threads WHERE id=?", (target_id,)).fetchone():
                    raise HistoryError("thread_not_found", "Chat thread not found.")
                db.execute(
                    "DELETE FROM message_surfaces WHERE message_id IN (SELECT message_id FROM thread_messages WHERE thread_id=?)",
                    (target_id,),
                )
                db.execute(
                    "DELETE FROM message_meta WHERE message_id IN (SELECT message_id FROM thread_messages WHERE thread_id=?)",
                    (target_id,),
                )
                db.execute(
                    "DELETE FROM messages WHERE id IN (SELECT message_id FROM thread_messages WHERE thread_id=?)",
                    (target_id,),
                )
                try:
                    db.execute("DELETE FROM messages_fts WHERE thread_id=?", (target_id,))
                    db.execute("DELETE FROM state_kv WHERE key='fts_sync_sig'")
                except sqlite3.Error:
                    pass
                db.execute("DELETE FROM thread_messages WHERE thread_id=?", (target_id,))
                db.execute("UPDATE threads SET updated_ms=? WHERE id=?", (now, target_id))
                _cleanup_session_ephemera(target_id)
                active_id = _resolve_active_thread_id(db)
                if target_id == active_id:
                    _sync_project_workspace_to_session(db, active_id, force_reset_ephemeral=True)
                msgs = _query_messages(db, active_id, limit=60)
                return {
                    "op": "clear_thread",
                    "threadId": target_id,
                    "activeThreadId": active_id,
                    "threads": _query_threads(db),
                    "projects": _query_projects(db),
                    "messages": msgs,
                    "hasMore": _has_more_messages(db, active_id, msgs),
                }

            if op == "duplicate_thread":
                target_id = str(payload.get("threadId") or "").strip() or _resolve_active_thread_id(db)
                row = db.execute(
                    "SELECT title, project_id, pinned FROM threads WHERE id=?", (target_id,)
                ).fetchone()
                if not row:
                    raise HistoryError("thread_not_found", "Chat thread not found.")
                orig_title = str(row[0] or DEFAULT_THREAD_TITLE)
                dup_title = _clean_title(
                    payload.get("title") or f"{orig_title} (Copy)",
                    default=f"{orig_title} (Copy)",
                )
                proj_id = str(row[1] or "")
                new_id = _gen_id("chat")
                min_order_row = db.execute(
                    "SELECT COALESCE(MIN(sort_order), 0) FROM threads WHERE project_id=?",
                    (proj_id,),
                ).fetchone()
                sort_order = int(min_order_row[0] or 0) - 1
                db.execute(
                    """INSERT INTO threads(id,title,project_id,pinned,sort_order,created_ms,updated_ms)
                       VALUES(?,?,?,?,?,?,?)""",
                    (new_id, dup_title, proj_id, 0, sort_order, now, now),
                )
                src_msgs = db.execute(
                    """SELECT m.id, m.role, m.content, m.created_ms, m.model,
                              COALESCE(mm.interrupted, 0), COALESCE(mm.stop_reason, ''),
                              COALESCE(mm.reasoning, ''), COALESCE(mm.spoken_text, ''),
                              ms.surface_json
                       FROM messages m
                       JOIN thread_messages tm ON tm.message_id = m.id
                       LEFT JOIN message_meta mm ON mm.message_id = m.id
                       LEFT JOIN message_surfaces ms ON ms.message_id = m.id
                       WHERE tm.thread_id=?
                       ORDER BY m.id DESC
                       LIMIT ?""",
                    (target_id, MAX_ROWS),
                ).fetchall()
                src_msgs.reverse()
                for _orig_id, m_role, m_content, m_created, m_model, m_int, m_stop, m_reason, m_spoken, m_surf_json in src_msgs:
                    cur = db.execute(
                        "INSERT INTO messages(role,content,created_ms,model) VALUES(?,?,?,?)",
                        (
                            str(m_role),
                            str(m_content),
                            int(m_created or now),
                            str(m_model or ""),
                        ),
                    )
                    dup_msg_id = int(cur.lastrowid)
                    if m_int or m_stop or m_reason or m_spoken:
                        db.execute(
                            "INSERT OR REPLACE INTO message_meta(message_id,interrupted,stop_reason,reasoning,spoken_text) VALUES(?,?,?,?,?)",
                            (dup_msg_id, 1 if m_int else 0, str(m_stop or ""), str(m_reason or ""), str(m_spoken or "")[:MAX_SPOKEN_TEXT]),
                        )
                    if m_surf_json:
                        try:
                            import a2ui_validator

                            parsed_s = json.loads(str(m_surf_json))
                            locked_s = a2ui_validator.lock_confirmation_surface(
                                parsed_s,
                                resolution="locked",
                                new_surface_id=_gen_id("surf"),
                            )
                            enc = _encode_validated_surface(locked_s)
                            if enc is not None:
                                nsid, nver, njson = enc
                                db.execute(
                                    "INSERT OR REPLACE INTO message_surfaces(message_id,surface_id,version,surface_json,updated_ms) VALUES(?,?,?,?,?)",
                                    (dup_msg_id, nsid, nver, njson, now),
                                )
                        except Exception:
                            pass
                    db.execute(
                        "INSERT OR REPLACE INTO thread_messages(message_id,thread_id) VALUES(?,?)",
                        (dup_msg_id, new_id),
                    )
                if payload.get("select", True) is not False:
                    db.execute(
                        "INSERT OR REPLACE INTO state_kv(key,value) VALUES('active_thread_id',?)",
                        (new_id,),
                    )
                    _sync_project_workspace_to_session(db, new_id, force_reset_ephemeral=True)
                active_id = _resolve_active_thread_id(db)
                msgs = _query_messages(db, active_id, limit=60)
                return {
                    "op": "duplicate_thread",
                    "threadId": new_id,
                    "sourceThreadId": target_id,
                    "activeThreadId": active_id,
                    "threads": _query_threads(db),
                    "projects": _query_projects(db),
                    "messages": msgs,
                    "hasMore": _has_more_messages(db, active_id, msgs),
                }

            if op == "search_threads":
                import knowledge_index

                query = str(payload.get("query") or "").strip()
                active_id = _resolve_active_thread_id(db)
                all_threads = _query_threads(db)
                if not query:
                    enriched_all = [
                        {
                            **t,
                            "matchedTurnIndex": -1,
                            "matchedSnippet": str(t.get("preview") or t.get("title") or "")[:120],
                            "matchedRole": "",
                        }
                        for t in all_threads
                    ]
                    return {
                        "op": "search_threads",
                        "query": "",
                        "matchedThreadIds": [t["id"] for t in all_threads],
                        "matchedThreads": enriched_all,
                        "activeThreadId": active_id,
                        "threads": all_threads,
                        "projects": _query_projects(db),
                    }
                # Incrementally backfill/sync messages_fts with diacritic-folded content for fast VI/EN search
                try:
                    db.execute(
                        "CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(message_id UNINDEXED, thread_id UNINDEXED, content_folded, tokenize='unicode61')"
                    )
                    max_row = db.execute("SELECT COALESCE(MAX(id), 0), COUNT(*) FROM messages").fetchone()
                    max_mid = int(max_row[0] or 0) if max_row else 0
                    total_msgs = int(max_row[1] or 0) if max_row else 0
                    wm_row = db.execute("SELECT value FROM state_kv WHERE key='fts_sync_sig'").fetchone()
                    cur_sig = f"{max_mid}:{total_msgs}"
                    if not wm_row or str(wm_row[0] or "") != cur_sig:
                        db.execute(
                            "DELETE FROM messages_fts WHERE CAST(message_id AS INTEGER) NOT IN (SELECT id FROM messages)"
                        )
                        existing_fts_ids = {
                            int(r[0])
                            for r in db.execute("SELECT CAST(message_id AS INTEGER) FROM messages_fts").fetchall()
                        }
                        all_m_rows = db.execute(
                            """SELECT m.id, COALESCE(tm.thread_id, ?), m.content
                               FROM messages m
                               LEFT JOIN thread_messages tm ON tm.message_id = m.id""",
                            (DEFAULT_THREAD_ID,),
                        ).fetchall()
                        missing_rows = [
                            (
                                int(mid),
                                str(mtid or DEFAULT_THREAD_ID),
                                knowledge_index.fold_text(str(mc or ""), include_cjk_bigrams=True),
                            )
                            for mid, mtid, mc in all_m_rows
                            if int(mid) not in existing_fts_ids
                        ]
                        if missing_rows:
                            db.executemany(
                                "INSERT INTO messages_fts(message_id, thread_id, content_folded) VALUES (?, ?, ?)",
                                missing_rows,
                            )
                        db.execute(
                            "INSERT OR REPLACE INTO state_kv(key, value) VALUES ('fts_sync_sig', ?)",
                            (cur_sig,),
                        )
                        db.commit()
                except sqlite3.Error:
                    pass

                q_folded = knowledge_index.fold_text(query)
                fts_terms = knowledge_index.fts5_query_terms(query, limit=8)
                matched_set: set[str] = set()
                matched_ids: list[str] = []

                def _add_match(tid_val: str) -> None:
                    s_tid = str(tid_val or "").strip()
                    if s_tid and s_tid not in matched_set:
                        matched_set.add(s_tid)
                        matched_ids.append(s_tid)

                # 1. Diacritic-insensitive title match
                for t in all_threads:
                    if q_folded and q_folded in knowledge_index.fold_text(str(t.get("title") or "")):
                        _add_match(str(t.get("id") or ""))

                # 2. FTS5 diacritic-insensitive message match
                if fts_terms:
                    try:
                        fts_expr = knowledge_index.build_fts5_match(fts_terms, operator="AND")
                        for (ft_tid,) in db.execute(
                            "SELECT DISTINCT thread_id FROM messages_fts WHERE messages_fts MATCH ? LIMIT 100",
                            (fts_expr,),
                        ).fetchall():
                            _add_match(ft_tid)
                    except sqlite3.Error:
                        pass

                # 3. Exact substring LIKE fallback (e.g., punctuation/paths/short tokens)
                escaped_q = (
                    query.replace("\\", "\\\\")
                    .replace("%", "\\%")
                    .replace("_", "\\_")
                )
                like_pat = f"%{escaped_q}%"
                for (lt_tid,) in db.execute(
                    """SELECT DISTINCT t.id
                       FROM threads t
                       LEFT JOIN thread_messages tm ON tm.thread_id = t.id
                       LEFT JOIN messages m ON m.id = tm.message_id
                       WHERE t.title LIKE ? ESCAPE '\\' COLLATE NOCASE
                          OR m.content LIKE ? ESCAPE '\\' COLLATE NOCASE""",
                    (like_pat, like_pat),
                ).fetchall():
                    _add_match(lt_tid)

                q_lower = query.lower()
                matched_threads: list[dict] = []
                for t in all_threads:
                    tid = str(t.get("id") or "")
                    if tid not in matched_set:
                        continue
                    msg_rows = db.execute(
                        """SELECT m.role, m.content
                           FROM thread_messages tm
                           JOIN messages m ON m.id = tm.message_id
                           WHERE tm.thread_id = ?
                           ORDER BY m.id ASC""",
                        (tid,),
                    ).fetchall()
                    turn_idx = -1
                    snippet = ""
                    matched_role = ""
                    def _find_folded_orig_pos(raw_text: str, needles: list[str]) -> int:
                        if not raw_text or not needles:
                            return -1
                        f_parts: list[str] = []
                        orig_map: list[int] = []
                        for o_idx, ch in enumerate(raw_text):
                            cf = knowledge_index.fold_text(ch)
                            if cf:
                                f_parts.append(cf)
                                orig_map.extend([o_idx] * len(cf))
                        folded_joined = "".join(f_parts)
                        for nd in needles:
                            if not nd:
                                continue
                            fp = folded_joined.find(nd)
                            if fp != -1 and fp < len(orig_map):
                                return orig_map[fp]
                        return -1

                    for idx, (m_role, m_content) in enumerate(msg_rows):
                        c_str = str(m_content or "")
                        pos = c_str.lower().find(q_lower)
                        if pos == -1 and q_folded:
                            needles = [q_folded] + list(fts_terms or [])
                            pos = _find_folded_orig_pos(c_str, needles)
                        if pos != -1:
                            turn_idx = idx
                            matched_role = str(m_role or "user")
                            start = max(0, pos - 40)
                            end = min(len(c_str), start + 114)
                            raw_snip = (
                                ("..." if start > 0 else "")
                                + c_str[start:end].replace("\n", " ").strip()
                                + ("..." if end < len(c_str) else "")
                            )
                            snippet = raw_snip[:120]
                            break
                    if turn_idx == -1:
                        snippet = str(t.get("title") or "")[:120]
                    t["matchedTurnIndex"] = turn_idx
                    t["matchedSnippet"] = snippet
                    t["matchedRole"] = matched_role
                    matched_threads.append(dict(t))
                return {
                    "op": "search_threads",
                    "query": query,
                    "matchedThreadIds": matched_ids,
                    "matchedThreads": matched_threads,
                    "activeThreadId": active_id,
                    "threads": all_threads,
                    "projects": _query_projects(db),
                }

            if op == "create_project":
                name = _clean_title(payload.get("name", ""), default="New Project", limit=60)
                workspace_path = str(payload.get("workspacePath") or "").strip()[:1024]
                if workspace_path:
                    workspace_path = str(Path(workspace_path).expanduser())
                instructions = str(payload.get("instructions") or "").strip()[:1200]
                proj_id = _gen_id("proj")
                min_order_row = db.execute(
                    "SELECT COALESCE(MIN(sort_order), 0) FROM projects"
                ).fetchone()
                sort_order = int(min_order_row[0] or 0) - 1
                db.execute(
                    """INSERT INTO projects(id,name,workspace_path,instructions,pinned,collapsed,sort_order,created_ms,updated_ms)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                    (proj_id, name, workspace_path, instructions, 0, 0, sort_order, now, now),
                )
                create_initial_chat = payload.get("createThread", False) is True
                active_id = _resolve_active_thread_id(db)
                if create_initial_chat:
                    chat_id = _gen_id("chat")
                    db.execute(
                        """INSERT INTO threads(id,title,project_id,pinned,sort_order,created_ms,updated_ms)
                           VALUES(?,?,?,?,?,?,?)""",
                        (chat_id, DEFAULT_THREAD_TITLE, proj_id, 0, 0, now, now),
                    )
                    db.execute(
                        "INSERT OR REPLACE INTO state_kv(key,value) VALUES('active_thread_id',?)",
                        (chat_id,),
                    )
                    active_id = chat_id
                    _sync_project_workspace_to_session(db, chat_id, force_reset_ephemeral=True)
                return {
                    "op": "create_project",
                    "projectId": proj_id,
                    "activeThreadId": active_id,
                    "threads": _query_threads(db),
                    "projects": _query_projects(db),
                }

            if op == "rename_project":
                proj_id = str(payload.get("projectId") or "").strip()
                row = db.execute(
                    "SELECT name, workspace_path, instructions FROM projects WHERE id=?",
                    (proj_id,),
                ).fetchone()
                if not row:
                    raise HistoryError("project_not_found", "Project not found.")
                new_name = _clean_title(payload.get("name") or row[0], default=str(row[0]), limit=60)
                new_ws = (
                    str(Path(str(payload.get("workspacePath")).strip()).expanduser())
                    if payload.get("workspacePath")
                    else ("" if payload.get("workspacePath") == "" else str(row[1] or ""))
                )
                new_inst = (
                    str(payload.get("instructions"))[:1200]
                    if payload.get("instructions") is not None
                    else str(row[2] or "")
                )
                db.execute(
                    "UPDATE projects SET name=?, workspace_path=?, instructions=?, updated_ms=? WHERE id=?",
                    (new_name, new_ws, new_inst, now, proj_id),
                )
                active_id = _resolve_active_thread_id(db)
                _sync_project_workspace_to_session(db, active_id)
                return {
                    "op": "rename_project",
                    "projectId": proj_id,
                    "activeThreadId": active_id,
                    "threads": _query_threads(db),
                    "projects": _query_projects(db),
                }

            if op == "pin_project":
                proj_id = str(payload.get("projectId") or "").strip()
                row = db.execute("SELECT pinned FROM projects WHERE id=?", (proj_id,)).fetchone()
                if not row:
                    raise HistoryError("project_not_found", "Project not found.")
                desired = payload.get("pinned")
                new_pin = (0 if row[0] else 1) if desired is None else (1 if desired else 0)
                db.execute(
                    "UPDATE projects SET pinned=?, updated_ms=? WHERE id=?",
                    (new_pin, now, proj_id),
                )
                active_id = _resolve_active_thread_id(db)
                return {
                    "op": "pin_project",
                    "projectId": proj_id,
                    "pinned": bool(new_pin),
                    "activeThreadId": active_id,
                    "threads": _query_threads(db),
                    "projects": _query_projects(db),
                }

            if op == "toggle_project_collapsed":
                proj_id = str(payload.get("projectId") or "").strip()
                row = db.execute("SELECT collapsed FROM projects WHERE id=?", (proj_id,)).fetchone()
                if not row:
                    raise HistoryError("project_not_found", "Project not found.")
                desired = payload.get("collapsed")
                new_col = (0 if row[0] else 1) if desired is None else (1 if desired else 0)
                db.execute(
                    "UPDATE projects SET collapsed=? WHERE id=?",
                    (new_col, proj_id),
                )
                active_id = _resolve_active_thread_id(db)
                return {
                    "op": "toggle_project_collapsed",
                    "projectId": proj_id,
                    "collapsed": bool(new_col),
                    "activeThreadId": active_id,
                    "threads": _query_threads(db),
                    "projects": _query_projects(db),
                }

            if op == "move_project":
                proj_id = str(payload.get("projectId") or "").strip()
                if not db.execute("SELECT 1 FROM projects WHERE id=?", (proj_id,)).fetchone():
                    raise HistoryError("project_not_found", "Project not found.")
                others = [
                    r[0]
                    for r in db.execute(
                        "SELECT id FROM projects WHERE id!=? ORDER BY pinned DESC, sort_order ASC, updated_ms DESC",
                        (proj_id,),
                    ).fetchall()
                ]
                target_index = payload.get("targetIndex")
                if isinstance(target_index, int) and 0 <= target_index <= len(others):
                    others.insert(target_index, proj_id)
                else:
                    others.insert(0, proj_id)
                for idx, pid_item in enumerate(others):
                    db.execute("UPDATE projects SET sort_order=? WHERE id=?", (idx, pid_item))
                active_id = _resolve_active_thread_id(db)
                return {
                    "op": "move_project",
                    "projectId": proj_id,
                    "activeThreadId": active_id,
                    "threads": _query_threads(db),
                    "projects": _query_projects(db),
                }

            if op == "delete_project":
                proj_id = str(payload.get("projectId") or "").strip()
                if not proj_id:
                    raise HistoryError("project_not_found", "Project not found.")
                prev_active = _resolve_active_thread_id(db)
                delete_threads = payload.get("deleteThreads") is True
                if delete_threads:
                    t_ids = [
                        r[0]
                        for r in db.execute(
                            "SELECT id FROM threads WHERE project_id=?", (proj_id,)
                        ).fetchall()
                    ]
                    for tid_item in t_ids:
                        db.execute(
                            "DELETE FROM message_surfaces WHERE message_id IN (SELECT message_id FROM thread_messages WHERE thread_id=?)",
                            (tid_item,),
                        )
                        db.execute(
                            "DELETE FROM message_meta WHERE message_id IN (SELECT message_id FROM thread_messages WHERE thread_id=?)",
                            (tid_item,),
                        )
                        db.execute(
                            "DELETE FROM messages WHERE id IN (SELECT message_id FROM thread_messages WHERE thread_id=?)",
                            (tid_item,),
                        )
                        try:
                            db.execute("DELETE FROM messages_fts WHERE thread_id=?", (tid_item,))
                            db.execute("DELETE FROM state_kv WHERE key='fts_sync_sig'")
                        except sqlite3.Error:
                            pass
                        db.execute("DELETE FROM thread_messages WHERE thread_id=?", (tid_item,))
                    db.execute("DELETE FROM threads WHERE project_id=?", (proj_id,))
                else:
                    db.execute(
                        "UPDATE threads SET project_id='', updated_ms=? WHERE project_id=?",
                        (now, proj_id),
                    )
                db.execute("DELETE FROM projects WHERE id=?", (proj_id,))
                if db.execute("SELECT COUNT(*) FROM threads").fetchone()[0] == 0:
                    db.execute(
                        """INSERT INTO threads(id,title,project_id,pinned,sort_order,created_ms,updated_ms)
                           VALUES(?,?,?,?,?,?,?)""",
                        (DEFAULT_THREAD_ID, DEFAULT_THREAD_TITLE, "", 0, 0, now, now),
                    )
                active_id = _resolve_active_thread_id(db)
                db.execute(
                    "INSERT OR REPLACE INTO state_kv(key,value) VALUES('active_thread_id',?)",
                    (active_id,),
                )
                _sync_project_workspace_to_session(
                    db, active_id, force_reset_ephemeral=(active_id != prev_active)
                )
                msgs = _query_messages(db, active_id, limit=60)
                return {
                    "op": "delete_project",
                    "deletedProjectId": proj_id,
                    "activeThreadId": active_id,
                    "threads": _query_threads(db),
                    "projects": _query_projects(db),
                    "messages": msgs,
                    "hasMore": _has_more_messages(db, active_id, msgs),
                }

        raise HistoryError("invalid_thread_op", f"Unsupported thread operation: {op}")
    except HistoryError:
        raise
    except sqlite3.Error as exc:
        raise HistoryError("history_write_failed") from exc
    finally:
        db.close()


def search_threads(query: str, limit: int = 50, character: str = "aqua") -> list[dict]:
    """Search chat threads and return matched thread summaries with matchedTurnIndex, matchedSnippet, and matchedRole."""
    res = execute_thread_action({"op": "search_threads", "query": query, "character": character})
    matched = res.get("matchedThreads") or []
    return list(matched)[: max(1, int(limit or 50))]

