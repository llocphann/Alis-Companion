"""Bounded explicit-user Companion memory, independent from chat history.

Stores *explicitly confirmed* short text only, scoped to Aqua/Octo/shared.
There is no automatic extraction, Obsidian access, prompt injection routing
or background inference. Deletion is logical; backups/external copies remain.
"""
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
import unicodedata

MAX_ITEMS = 128
MAX_TEXT = 320
SCOPES = ("shared", "aqua", "octo")
DB_VERSION = 1


class MemoryError(Exception):
    pass


def path():
    override = os.environ.get("ALIS_AQUA_MEMORY_DB")
    if override:
        return Path(override).expanduser()
    root = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local/state")))
    return root / "alis/aqua/memory.sqlite3"


def connect(create=True):
    target = path()
    if not create and not target.exists() and not target.is_symlink():
        return None
    db = None
    try:
        parent = target.parent
        parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        pst = parent.lstat()
        if not stat.S_ISDIR(pst.st_mode) or pst.st_uid != os.getuid():
            raise MemoryError("unsafe_parent")
        os.chmod(parent, 0o700)
        if not target.exists():
            fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            os.close(fd)
        st = target.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1:
            raise MemoryError("unsafe_database_file")
        os.chmod(target, 0o600)
        db = sqlite3.connect(target, timeout=1.5)
        db.execute("PRAGMA busy_timeout=1500")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, DB_VERSION):
            raise MemoryError("unknown_schema_version")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables - {"memories"}:
            raise MemoryError("unknown_schema_version")
        if "memories" in tables and [r[1] for r in db.execute("PRAGMA table_info(memories)")] != [
                "id", "scope", "text", "source", "created_ms", "expires_ms"]:
            raise MemoryError("unknown_schema_version")
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(target)+suffix)
            if sidecar.exists() or sidecar.is_symlink():
                info = sidecar.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
                    raise MemoryError("unsafe_database_file")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("""CREATE TABLE IF NOT EXISTS memories(
            id INTEGER PRIMARY KEY,
            scope TEXT NOT NULL CHECK(scope IN ('shared','aqua','octo')),
            text TEXT NOT NULL CHECK(length(text) BETWEEN 1 AND 320),
            source TEXT NOT NULL CHECK(source='explicit_user'),
            created_ms INTEGER NOT NULL,
            expires_ms INTEGER NOT NULL DEFAULT 0
        )""")
        if version == 0:
            db.execute("PRAGMA user_version=1")
        db.commit()
        return db
    except MemoryError:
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
        raise MemoryError("memory_open_failed") from exc
    except BaseException:
        if db is not None:
            try:
                db.close()
            except Exception:
                pass
        raise


def validated(text, scope, consent, expires_ms, now_ms):
    if consent is not True:
        raise MemoryError("explicit_consent_required")
    if scope not in SCOPES or not isinstance(text, str):
        raise MemoryError("invalid_memory_entry")
    value = text.strip()
    if not value or len(value) > MAX_TEXT or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise MemoryError("invalid_memory_text")
    now = int(time.time()*1000) if now_ms is None else now_ms
    if type(now) is not int or not 0 <= now <= 9007199254740991:
        raise MemoryError("invalid_clock")
    if type(expires_ms) is not int or expires_ms < 0 or (expires_ms and expires_ms <= now):
        raise MemoryError("invalid_expiry")
    if expires_ms > 9007199254740991:
        raise MemoryError("invalid_expiry")
    return value, now


def remember_confirmed(text, scope, consent=False, expires_ms=0, now_ms=None):
    value, now = validated(text, scope, consent, expires_ms, now_ms)
    db = connect()
    try:
        with db:
            # Reclaim expired records only during an explicit user mutation.
            db.execute("DELETE FROM memories WHERE expires_ms>0 AND expires_ms<=?", (now,))
            count = db.execute("SELECT count(*) FROM memories").fetchone()[0]
            if count >= MAX_ITEMS:
                raise MemoryError("memory_capacity_reached")
            cur = db.execute(
                "INSERT INTO memories(scope,text,source,created_ms,expires_ms) VALUES(?,?,?,?,?)",
                (scope, value, "explicit_user", now, expires_ms))
        return int(cur.lastrowid)
    except sqlite3.Error as exc:
        raise MemoryError("memory_write_failed") from exc
    finally:
        db.close()


def list_visible(character, now_ms=None, limit=12):
    if character not in ("aqua","octo") or type(limit) is not int or not 1<=limit<=32:
        raise MemoryError("invalid_memory_scope")
    now = int(time.time()*1000) if now_ms is None else int(now_ms)
    db = connect(create=False)
    if db is None:
        return []
    try:
        rows = db.execute(
            "SELECT id,scope,text,source,created_ms,expires_ms FROM memories "
            "WHERE scope IN ('shared',?) AND (expires_ms=0 OR expires_ms>?) "
            "ORDER BY id DESC LIMIT ?", (character, now, limit)).fetchall()
        return [dict(id=x[0],scope=x[1],text=x[2],source=x[3],
                     created_ms=x[4],expires_ms=x[5]) for x in rows]
    except sqlite3.Error as exc:
        raise MemoryError("memory_read_failed") from exc
    finally:
        db.close()


def list_all():
    """Explicit management view includes expired records until reclaimed."""
    db = connect(create=False)
    if db is None:
        return []
    try:
        rows = db.execute("SELECT id,scope,text,source,created_ms,expires_ms FROM memories ORDER BY id DESC LIMIT ?",
                          (MAX_ITEMS,)).fetchall()
        return [dict(id=r[0],scope=r[1],text=r[2],source=r[3],created_ms=r[4],expires_ms=r[5]) for r in rows]
    except sqlite3.Error as exc:
        raise MemoryError("memory_read_failed") from exc
    finally:
        db.close()


def edit_confirmed(memory_id, text, scope, consent=False, expires_ms=0, now_ms=None):
    value, _now = validated(text, scope, consent, expires_ms, now_ms)
    if type(memory_id) is not int or memory_id < 1:
        raise MemoryError("invalid_memory_id")
    db = connect(create=False)
    if db is None:
        return False
    try:
        with db:
            changed = db.execute("UPDATE memories SET text=?,scope=?,expires_ms=? WHERE id=?",
                                 (value, scope, expires_ms, memory_id)).rowcount
        return changed == 1
    except sqlite3.Error as exc:
        raise MemoryError("memory_write_failed") from exc
    finally:
        db.close()


def forget_one(memory_id):
    if type(memory_id) is not int or memory_id < 1:
        raise MemoryError("invalid_memory_id")
    db = connect(create=False)
    if db is None:
        return False
    try:
        with db:
            changed = db.execute("DELETE FROM memories WHERE id=?", (memory_id,)).rowcount
        return changed == 1
    except sqlite3.Error as exc:
        raise MemoryError("memory_delete_failed") from exc
    finally:
        db.close()


def forget_all():
    """Delete logical records. OS backups/SSD remnants need separate handling."""
    db = connect(create=False)
    if db is None:
        return 0
    try:
        with db:
            changed = db.execute("DELETE FROM memories").rowcount
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return changed
    except sqlite3.Error as exc:
        raise MemoryError("memory_delete_failed") from exc
    finally:
        db.close()


def _fold_mem(text):
    norm = unicodedata.normalize("NFD", str(text or ""))
    return "".join(ch for ch in norm if unicodedata.category(ch) != "Mn").replace("đ", "d").replace("Đ", "d").lower()


def _mem_tokens(text):
    return {t for t in re.findall(r"[a-z0-9_]{2,}", _fold_mem(text))}


def search_visible(character, query="", now_ms=None, limit=6):
    """Return top-ranked visible memories using accent-folded relevance + recency tie-break."""
    rows = list_visible(character, now_ms=now_ms, limit=32)
    if not rows:
        return []
    q_toks = _mem_tokens(query)
    if not q_toks:
        return rows[:max(1, min(32, int(limit)))]
    scored = []
    for idx, row in enumerate(rows):
        m_toks = _mem_tokens(row.get("text", ""))
        overlap = len(q_toks & m_toks)
        recency = max(0.0, 0.25 - idx * 0.01)
        scored.append((overlap + recency, row))
    scored.sort(key=lambda x: (-x[0], -int(x[1].get("id") or 0)))
    return [row for _, row in scored[:max(1, min(32, int(limit)))]]


def detect_conflicts(character, candidate_text, now_ms=None):
    """Detect existing visible memories that likely contradict or supersede `candidate_text`."""
    cand_norm = _fold_mem(candidate_text).strip()
    cand_toks = _mem_tokens(cand_norm)
    if not cand_toks:
        return []
    if character == "shared":
        seen_ids = set()
        rows = []
        for c in ("aqua", "octo"):
            for r in list_visible(c, now_ms=now_ms, limit=32):
                if r["id"] not in seen_ids:
                    seen_ids.add(r["id"])
                    rows.append(r)
    else:
        rows = list_visible(character, now_ms=now_ms, limit=32)
    conflicts = []
    for row in rows:
        row_norm = _fold_mem(row.get("text", "")).strip()
        if not row_norm or row_norm == cand_norm:
            continue
        row_toks = _mem_tokens(row_norm)
        if not row_toks:
            continue
        jaccard = len(cand_toks & row_toks) / max(1, len(cand_toks | row_toks))
        if jaccard >= 0.45:
            conflicts.append(row)
    return conflicts


def prune_expired(now_ms=None):
    """Delete expired memories safely without breaking callers when DB does not exist."""
    now = int(time.time() * 1000) if now_ms is None else int(now_ms)
    db = connect(create=False)
    if db is None:
        return 0
    try:
        with db:
            changed = db.execute("DELETE FROM memories WHERE expires_ms>0 AND expires_ms<=?", (now,)).rowcount
        return int(changed or 0)
    except sqlite3.Error as exc:
        raise MemoryError("memory_delete_failed") from exc
    finally:
        db.close()
