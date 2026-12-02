#!/usr/bin/env python3
"""Read-only Zen Browser profile, history, and bookmarks bridge for Alis-Companion.

Always copies `places.sqlite` together with any live `-wal` and `-shm` sidecars
into an isolated temporary directory and executes queries with
`PRAGMA query_only = ON`, ensuring recent uncommitted WAL history/bookmarks are
visible without ever mutating or locking user browser data.
"""
from __future__ import annotations

import contextlib
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile


def _escape_like(raw: str) -> str:
    return raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _zen_root() -> Path:
    custom = str(os.environ.get("ALIS_AQUA_ZEN_ROOT") or "").strip()
    if custom:
        return Path(custom).expanduser()
    return Path.home() / ".zen"


def list_profiles() -> list[dict]:
    """List detected Zen Browser profiles containing `places.sqlite`."""
    root = _zen_root()
    if not root.is_dir():
        return []
    out = []
    for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir():
            continue
        places = child / "places.sqlite"
        if places.is_file():
            out.append({
                "name": child.name,
                "path": str(child),
                "placesPath": str(places),
                "isDefault": "default" in child.name.lower(),
            })
    out.sort(key=lambda item: (not item["isDefault"], item["name"]))
    return out


def _pick_profile(profile_name: str = "") -> Path | None:
    profiles = list_profiles()
    if not profiles:
        return None
    req = str(profile_name or "").strip().lower()
    if req:
        for p in profiles:
            if req in p["name"].lower():
                return Path(p["placesPath"])
    return Path(profiles[0]["placesPath"])


def _query_places_readonly(places_path: Path, sql: str, params: tuple = ()) -> list[tuple]:
    with tempfile.TemporaryDirectory(prefix="aqua_zen_") as td:
        snap = Path(td) / "places.sqlite"
        shutil.copy2(places_path, snap)
        # Copy only -wal (never live -shm, which SQLite warns can be stale/torn when copied
        # out from under an active writer); SQLite reconstructs a fresh -shm in `td`.
        wal_sidecar = Path(f"{places_path}-wal")
        try:
            if wal_sidecar.is_file():
                shutil.copy2(wal_sidecar, Path(f"{snap}-wal"))
        except FileNotFoundError:
            pass
        with contextlib.closing(sqlite3.connect(str(snap), timeout=1.5)) as conn:
            conn.execute("PRAGMA query_only = ON")
            return conn.execute(sql, params).fetchall()


def list_recent_history(limit: int = 12, query: str = "", profile: str = "") -> dict:
    """Return recent Zen Browser history items (read-only)."""
    places = _pick_profile(profile)
    if places is None:
        return {"ok": False, "error": "zen_profile_not_found", "items": []}
    max_n = max(1, min(50, int(limit or 12)))
    q = str(query or "").strip()
    try:
        if q:
            like = f"%{_escape_like(q)}%"
            sql = (
                "SELECT url, COALESCE(title, ''), COALESCE(visit_count, 0), COALESCE(last_visit_date, 0) "
                "FROM moz_places WHERE hidden = 0 AND (url LIKE ? ESCAPE '\\' OR title LIKE ? ESCAPE '\\') "
                "ORDER BY last_visit_date DESC LIMIT ?"
            )
            rows = _query_places_readonly(places, sql, (like, like, max_n))
        else:
            sql = (
                "SELECT url, COALESCE(title, ''), COALESCE(visit_count, 0), COALESCE(last_visit_date, 0) "
                "FROM moz_places WHERE hidden = 0 AND last_visit_date IS NOT NULL "
                "ORDER BY last_visit_date DESC LIMIT ?"
            )
            rows = _query_places_readonly(places, sql, (max_n,))
    except (sqlite3.Error, OSError) as exc:
        return {"ok": False, "error": f"zen_db_unreadable: {exc}", "profile": places.parent.name, "items": []}
    items = [
        {
            "url": str(r[0] or ""),
            "title": str(r[1] or ""),
            "visitCount": int(r[2] or 0),
            "lastVisitUs": int(r[3] or 0),
        }
        for r in rows
    ]
    return {"ok": True, "profile": places.parent.name, "count": len(items), "items": items}


def list_bookmarks(limit: int = 20, query: str = "", profile: str = "") -> dict:
    """Return Zen Browser bookmarks (read-only)."""
    places = _pick_profile(profile)
    if places is None:
        return {"ok": False, "error": "zen_profile_not_found", "items": []}
    max_n = max(1, min(60, int(limit or 20)))
    q = str(query or "").strip()
    try:
        if q:
            like = f"%{_escape_like(q)}%"
            sql = (
                "SELECT b.title, p.url, b.dateAdded FROM moz_bookmarks b "
                "JOIN moz_places p ON b.fk = p.id "
                "WHERE b.type = 1 AND (COALESCE(b.title, '') LIKE ? ESCAPE '\\' OR p.url LIKE ? ESCAPE '\\') "
                "ORDER BY b.dateAdded DESC LIMIT ?"
            )
            rows = _query_places_readonly(places, sql, (like, like, max_n))
        else:
            sql = (
                "SELECT b.title, p.url, b.dateAdded FROM moz_bookmarks b "
                "JOIN moz_places p ON b.fk = p.id "
                "WHERE b.type = 1 ORDER BY b.dateAdded DESC LIMIT ?"
            )
            rows = _query_places_readonly(places, sql, (max_n,))
    except (sqlite3.Error, OSError) as exc:
        return {"ok": False, "error": f"zen_db_unreadable: {exc}", "profile": places.parent.name, "items": []}
    items = [
        {"title": str(r[0] or ""), "url": str(r[1] or ""), "dateAddedUs": int(r[2] or 0)}
        for r in rows
    ]
    return {"ok": True, "profile": places.parent.name, "count": len(items), "items": items}
