#!/usr/bin/env python3
"""Bridge between Alis-Companion and the live Alis-files overlay daemon."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import tool_store
from permission_store import check_permission, is_sensitive_path


_READ_ACTIONS = frozenset((
    "status",
    "get_state",
    "list",
    "search",
    "disk_usage",
    "find_duplicates",
    "bulk_rename_preview",
    "properties",
    "checksum",
    "bookmarks",
    "reveal",
))
_DELETE_ACTIONS = frozenset(("trash",))


_PATH_PARAM_KEYS = (
    "path",
    "dir",
    "dest_dir",
    "target_dir",
    "parent",
    "folder",
    "cwd",
    "root",
    "source",
    "src",
    "destination",
    "dest",
    "dst",
    "target",
    "from",
    "to",
    "archive",
    "archive_path",
    "output",
    "output_dir",
    "select_path",
)
_NAME_CONTAINING_ACTIONS = frozenset((
    "rename",
    "bulk_rename_preview",
    "bulk_rename_apply",
    "mkdir",
    "mkfile",
    "create",
    "compress",
))


def _has_path_traversal_segment(raw_name: str) -> bool:
    if not raw_name:
        return False
    if "\x00" in raw_name or "/" in raw_name or "\\" in raw_name:
        return True
    return raw_name.strip() in (".", "..")


def _extract_param_paths(params: dict[str, Any]) -> list[str]:
    paths: list[str] = []
    for key in _PATH_PARAM_KEYS:
        raw = params.get(key)
        if isinstance(raw, str) and raw.strip():
            paths.append(raw.strip())
    # Combine parent/destination directory + name when both are passed (mkdir/mkfile/create/compress).
    raw_name = params.get("name")
    if isinstance(raw_name, str) and raw_name.strip():
        for dir_key in ("dir", "dest_dir", "target_dir", "output_dir", "parent", "folder", "path"):
            raw_dir = params.get(dir_key)
            if isinstance(raw_dir, str) and raw_dir.strip():
                paths.append(str(Path(raw_dir.strip()).expanduser() / raw_name.strip()))
    raw_list = params.get("paths")
    if isinstance(raw_list, list):
        for item in raw_list:
            if isinstance(item, str) and item.strip():
                paths.append(item.strip())
    raw_pairs = params.get("pairs")
    if isinstance(raw_pairs, list):
        for item in raw_pairs:
            if isinstance(item, dict):
                for side in ("from", "to", "source", "src", "destination", "dest", "dst"):
                    val = item.get(side)
                    if isinstance(val, str) and val.strip():
                        paths.append(val.strip())
    return paths


def check_alis_files_permission(
    action: str,
    params: dict[str, Any] | None = None,
    *,
    permission_checker=None,
    source: str = "agent_step",
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Validate `alis_files` tool action & all referenced paths via permission_store."""
    act = str(action or "list").strip().lower()
    p = dict(params or {})
    if act in _DELETE_ACTIONS:
        category = "file_delete"
        level = "write"
    elif act in _READ_ACTIONS:
        category = "file_read"
        level = "read"
    else:
        category = "file_write"
        level = "write"
    if act in _NAME_CONTAINING_ACTIONS:
        for name_key in ("name", "new_name", "prefix", "suffix", "replace"):
            val = p.get(name_key)
            if isinstance(val, str) and _has_path_traversal_segment(val):
                return {
                    "allowed": False,
                    "reason": "path_traversal_in_name_blocked",
                    "category": category,
                    "targetPath": val,
                    "requiresConfirmation": False,
                    "requiresSudo": False,
                }
    checker = permission_checker if callable(permission_checker) else check_permission
    targets = _extract_param_paths(p) or [""]
    for tp in targets:
        if tp and is_sensitive_path(tp):
            return {
                "allowed": False,
                "reason": "sensitive_path_blocked",
                "category": category,
                "targetPath": tp,
                "requiresConfirmation": False,
                "requiresSudo": False,
            }
        perm = checker(
            category,
            target_path=tp,
            level=level,
            explicit_prompt_target=False,
            source=source,
            now_ms=now_ms,
        )
        if not perm.get("allowed"):
            return perm
    return {
        "allowed": True,
        "reason": "ok",
        "category": category,
        "targetPath": targets[0] if targets else "",
        "requiresConfirmation": False,
        "requiresSudo": False,
    }


def socket_path() -> Path:
    runtime_dir = str(os.environ.get("XDG_RUNTIME_DIR") or "").strip().rstrip("/")
    base = Path(runtime_dir) if runtime_dir else Path("/tmp")
    return base / f"alis-files-daemon-{os.geteuid()}.sock"


def is_socket_available(sock: Path | None = None) -> bool:
    target = Path(sock or socket_path())
    if not target.exists():
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.6)
            s.connect(str(target))
        return True
    except OSError:
        return False


def call_daemon(
    cmd: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: float = 15.0,
    sock: Path | None = None,
) -> dict[str, Any]:
    target = Path(sock or socket_path())
    payload = json.dumps({"id": 1, "cmd": str(cmd), "params": params or {}}, ensure_ascii=False) + "\n"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(max(0.5, float(timeout)))
        s.connect(str(target))
        s.sendall(payload.encode("utf-8"))
        buf = bytearray()
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            nl = chunk.find(b"\n")
            if nl >= 0:
                buf.extend(chunk[:nl])
                break
            buf.extend(chunk)
    raw = buf.decode("utf-8", errors="replace").strip()
    if not raw:
        raise RuntimeError(f"Empty response from Alis-files daemon for '{cmd}'")
    resp = json.loads(raw)
    if not isinstance(resp, dict) or resp.get("ok") is not True:
        raise RuntimeError(str((resp or {}).get("error") or f"Alis-files '{cmd}' failed"))
    data = resp.get("data")
    return data if isinstance(data, dict) else {"result": data}


def _human_size(num_bytes: int) -> str:
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    val = float(max(0, int(num_bytes)))
    for u in units:
        if val < 1024.0 or u == units[-1]:
            return f"{int(val)} {u}" if u == "B" else f"{val:.1f} {u}"
        val /= 1024.0
    return f"{num_bytes} B"


def _fallback_list(path: str, show_hidden: bool = False) -> dict[str, Any]:
    d = Path(path or os.path.expanduser("~")).expanduser().resolve()
    if not d.is_dir():
        raise FileNotFoundError(f"Directory does not exist: {d}")
    entries = []
    for child in sorted(d.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if not show_hidden and child.name.startswith("."):
            continue
        try:
            st = child.lstat()
            is_dir = child.is_dir()
            size = int(st.st_size)
        except OSError:
            is_dir = False
            size = 0
        entries.append({
            "name": child.name,
            "path": str(child),
            "is_dir": is_dir,
            "size": size,
            "size_label": _human_size(size),
        })
    return {"path": str(d), "entries": entries, "count": len(entries), "via": "fallback"}


def _fallback_find_duplicates(path: str, recursive: bool = True, min_bytes: int = 1, max_groups: int = 50) -> dict[str, Any]:
    root = Path(path or os.path.expanduser("~")).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Directory does not exist: {root}")
    by_size: dict[int, list[Path]] = {}
    walker = os.walk(root, followlinks=False) if recursive else [(str(root), [], [p.name for p in root.iterdir() if p.is_file() and not p.is_symlink()])]
    count = 0
    reached_limit = False
    for dirpath, _dirnames, filenames in walker:
        for fname in filenames:
            count += 1
            if count > 100_000:
                reached_limit = True
                break
            p = Path(dirpath) / fname
            try:
                st = p.lstat()
                if st.st_size >= min_bytes and not os.path.islink(p):
                    by_size.setdefault(int(st.st_size), []).append(p)
            except OSError:
                continue
        if reached_limit:
            break
    groups = []
    wasted_total = 0
    for sz, cands in by_size.items():
        if len(cands) < 2:
            continue
        by_hash: dict[str, list[str]] = {}
        for p in cands:
            try:
                h = hashlib.sha256()
                with p.open("rb") as fh:
                    while chunk := fh.read(65536):
                        h.update(chunk)
                by_hash.setdefault(h.hexdigest(), []).append(str(p))
            except OSError:
                continue
        for digest, files in by_hash.items():
            if len(files) >= 2:
                files.sort()
                wasted = sz * (len(files) - 1)
                wasted_total += wasted
                groups.append({
                    "hash": digest,
                    "size_bytes": sz,
                    "size_label": _human_size(sz),
                    "wasted_bytes": wasted,
                    "wasted_label": _human_size(wasted),
                    "files": files,
                })
    groups.sort(key=lambda g: -int(g["wasted_bytes"]))
    groups = groups[: max(1, min(200, int(max_groups or 50)))]
    return {
        "path": str(root),
        "group_count": len(groups),
        "total_wasted_bytes": wasted_total,
        "total_wasted_label": _human_size(wasted_total),
        "groups": groups,
        "via": "fallback",
    }


def _fallback_disk_usage(path: str) -> dict[str, Any]:
    root = Path(path or os.path.expanduser("~")).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Directory does not exist: {root}")
    children = []
    total_bytes = 0
    total_items = 0
    for child in root.iterdir():
        try:
            if child.is_symlink():
                continue
            if child.is_file():
                b = int(child.stat().st_size)
                items = 1
                is_dir = False
            elif child.is_dir():
                is_dir = True
                b = 0
                items = 0
                for dp, _dn, fns in os.walk(child, followlinks=False):
                    for fn in fns:
                        items += 1
                        try:
                            fp = Path(dp) / fn
                            if not fp.is_symlink():
                                b += int(fp.stat().st_size)
                        except OSError:
                            pass
            else:
                continue
            total_bytes += b
            total_items += items
            children.append({
                "name": child.name,
                "path": str(child),
                "is_dir": is_dir,
                "bytes": b,
                "size_label": _human_size(b),
                "item_count": items,
            })
        except OSError:
            continue
    children.sort(key=lambda c: -int(c["bytes"]))
    return {
        "total_bytes": total_bytes,
        "total_label": _human_size(total_bytes),
        "total_items": total_items,
        "children": children[:80],
        "via": "fallback",
    }


def _fallback_bulk_rename_preview(paths: list[str], params: dict[str, Any]) -> dict[str, Any]:
    find_s = str(params.get("find") or "")
    repl_s = str(params.get("replace") or "")
    use_re = bool(params.get("use_regex"))
    prefix = str(params.get("prefix") or "")
    suffix = str(params.get("suffix") or "")
    add_num = bool(params.get("add_numbering"))
    num_start = int(params.get("number_start") or 1)
    num_step = max(1, int(params.get("number_step") or 1))
    num_pad = max(1, min(12, int(params.get("number_pad") or 2)))
    num_start_pos = bool(params.get("number_at_start"))
    case_t = str(params.get("case_transform") or "").lower()
    preserve_ext = params.get("preserve_extension", True) is not False
    try:
        compiled = re.compile(find_s) if (use_re and find_s) else None
    except re.error as exc:
        return {
            "ok": False,
            "error": f"Invalid regex pattern: {exc}",
            "items": [],
            "conflict_count": 0,
            "count": 0,
            "via": "fallback",
        }

    seen_dests: set[str] = set()
    src_set = {os.path.normpath(str(Path(p).expanduser())) for p in paths}
    items = []
    conflicts = 0
    for idx, raw_p in enumerate(paths):
        src = Path(os.path.normpath(str(Path(raw_p).expanduser())))
        old_name = src.name
        if preserve_ext and not src.is_dir() and "." in old_name and not old_name.startswith("."):
            stem, ext = old_name.rsplit(".", 1)
        else:
            stem, ext = old_name, ""
        if compiled is not None:
            try:
                stem = compiled.sub(repl_s, stem)
            except re.error as exc:
                return {
                    "ok": False,
                    "error": f"Invalid regex replacement: {exc}",
                    "items": [],
                    "conflict_count": 0,
                    "count": 0,
                    "via": "fallback",
                }
        elif find_s:
            stem = stem.replace(find_s, repl_s)
        if case_t == "lowercase":
            stem = stem.lower()
        elif case_t == "uppercase":
            stem = stem.upper()
        elif case_t in ("title", "titlecase", "title_case"):
            stem = stem.title()
        base = f"{prefix}{stem}{suffix}"
        if add_num:
            tag = str(num_start + idx * num_step).zfill(num_pad)
            base = f"{tag}_{base}" if num_start_pos else f"{base}_{tag}"
        new_name = f"{base}.{ext}" if ext else base
        dest = str(src.parent / new_name)
        conflict = None
        if not new_name or "/" in new_name:
            conflict = "Invalid name"
        elif dest in seen_dests:
            conflict = "Duplicate target name"
        elif dest != str(src) and os.path.lexists(dest) and dest not in src_set:
            conflict = "Target already exists"
        seen_dests.add(dest)
        if conflict:
            conflicts += 1
        items.append({
            "source": str(src),
            "old_name": old_name,
            "new_name": new_name,
            "destination": dest,
            "conflict": conflict,
        })
    return {"items": items, "conflict_count": conflicts, "count": len(items), "via": "fallback"}


def reveal_in_alis_files(abs_path: str) -> dict[str, Any]:
    clean = str(Path(abs_path).expanduser())
    alis_bin = shutil.which("alis") or os.path.expanduser("~/.local/bin/alis")
    try:
        res = subprocess.run(
            [alis_bin, "ipc", "alis-files", "revealPath", clean],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3.0,
            check=False,
        )
        if res.returncode == 0:
            return {"ok": True, "revealed": clean, "via": "ipc"}
    except Exception:
        pass
    bin_path = shutil.which("alis-files") or os.path.expanduser("~/.local/bin/alis-files")
    if os.path.isfile(bin_path):
        from process_scope import clean_child_env, scope_cmd
        proc = subprocess.Popen(
            scope_cmd([bin_path, "--select", clean], "Reveal in Alis Files"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=clean_child_env(),
            start_new_session=True,
        )
        threading.Thread(target=proc.wait, daemon=True).start()
        return {"ok": True, "revealed": clean, "via": "binary"}
    return {"ok": False, "error": "Alis-files IPC and binary unavailable", "revealed": clean}


def read_window_state_fallback() -> dict[str, Any] | None:
    """Read GTK4 `alis-files` exported window state from `$XDG_RUNTIME_DIR/alis-files-window-current.json`."""
    rt_dir = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    state_file = rt_dir / "alis-files-window-current.json"
    if not state_file.is_file():
        return None
    try:
        st = state_file.stat()
        if time.time() - float(st.st_mtime) > 120.0:
            return None
        data = json.loads(state_file.read_text(encoding="utf-8", errors="replace"))
        if not isinstance(data, dict):
            return None
        pid = int(data.get("pid") or 0)
        if pid > 0 and not Path(f"/proc/{pid}").exists():
            return None
        return data
    except Exception:
        return None


def dispatch(
    action: str,
    params: dict[str, Any] | None = None,
    *,
    sock: Path | None = None,
) -> dict[str, Any]:
    act = str(action or "").strip().lower()
    p = dict(params or {})

    if act == "status":
        win_state = read_window_state_fallback()
        return {
            "socket": str(sock or socket_path()),
            "connected": is_socket_available(sock),
            "gtkWindow": win_state,
        }

    if act == "get_state":
        if is_socket_available(sock):
            try:
                out = call_daemon("get_state", {}, timeout=5.0, sock=sock)
                out.setdefault("via", "socket")
                out["ok"] = True
                return out
            except (RuntimeError, OSError, ValueError):
                pass
        win_state = read_window_state_fallback()
        if isinstance(win_state, dict):
            return {
                "ok": True,
                "activePath": str(win_state.get("cwd") or ""),
                "selectedPaths": list(win_state.get("selected") or []),
                "splitActive": bool(win_state.get("splitDir")),
                "secondaryPath": str(win_state.get("splitDir") or ""),
                "pid": int(win_state.get("pid") or 0),
                "via": "gtk_window_file",
            }
        return {"ok": False, "error": "Neither Alis-files daemon socket nor active GTK4 window state is available"}

    if act == "reveal":
        target = str(p.get("path") or "").strip()
        if not target:
            return {"ok": False, "error": "Missing path for reveal"}
        return reveal_in_alis_files(target)

    # Prefer live daemon socket when available
    if is_socket_available(sock):
        cmd_map = {
            "list": "list",
            "search": "search",
            "disk_usage": "disk_usage",
            "find_duplicates": "find_duplicates",
            "bulk_rename_preview": "bulk_rename_preview",
            "bulk_rename_apply": "bulk_rename_apply",
            "batch_move": "batch_move",
            "trash": "trash",
            "restore": "restore",
            "undo": "undo",
            "redo": "redo",
            "properties": "properties",
            "checksum": "checksum",
            "bookmarks": "sync_config",
            "compress": "compress",
            "extract": "extract",
            "mkdir": "mkdir",
            "mkfile": "mkfile",
            "copy": "copy",
            "move": "move",
        }
        _READ_ONLY_FALLBACK_ACTIONS = frozenset((
            "list", "find_duplicates", "disk_usage", "bulk_rename_preview",
            "search", "stat", "info", "get_selection", "ping",
        ))
        rpc_cmd = cmd_map.get(act)
        if rpc_cmd:
            try:
                out = call_daemon(rpc_cmd, p, timeout=30.0 if act in ("disk_usage", "find_duplicates", "search", "compress", "extract") else 12.0, sock=sock)
                out.setdefault("via", "socket")
                out["ok"] = True
                return out
            except (ConnectionRefusedError, FileNotFoundError) as exc:
                # Daemon offline before request delivery: safe to fall back locally.
                daemon_err = str(exc)
            except (TimeoutError, OSError) as exc:
                daemon_err = str(exc)
                if act not in _READ_ONLY_FALLBACK_ACTIONS:
                    return {
                        "ok": False,
                        "error": f"Alis Files daemon timed out or disconnected during '{act}' ({daemon_err}); refusing duplicate fallback.",
                        "via": "socket",
                    }
            except (RuntimeError, ValueError) as exc:
                daemon_err = str(exc)
                low_err = daemon_err.lower()
                if "unknown command" in low_err:
                    pass
                elif "empty response" in low_err and act in _READ_ONLY_FALLBACK_ACTIONS:
                    pass
                else:
                    return {"ok": False, "error": daemon_err, "via": "socket"}
        else:
            daemon_err = ""
    else:
        daemon_err = ""

    # Graceful local fallback when overlay daemon socket is offline
    try:
        if act == "list":
            res = _fallback_list(str(p.get("path") or os.path.expanduser("~")), bool(p.get("show_hidden")))
            res["ok"] = True
            return res
        if act == "find_duplicates":
            res = _fallback_find_duplicates(
                str(p.get("path") or os.path.expanduser("~")),
                bool(p.get("recursive", True)),
                int(p.get("min_bytes") or 1),
                int(p.get("max_groups") or 50),
            )
            res["ok"] = True
            return res
        if act == "disk_usage":
            res = _fallback_disk_usage(str(p.get("path") or os.path.expanduser("~")))
            res["ok"] = True
            return res
        if act == "bulk_rename_preview":
            res = _fallback_bulk_rename_preview(list(p.get("paths") or []), p)
            res.setdefault("ok", True)
            return res
        if act == "trash":
            trashed = []
            now_ms = int(time.time() * 1000)
            for raw_target in (p.get("paths") or []):
                tp = Path(str(raw_target)).expanduser()
                if tp.exists() or tp.is_symlink():
                    dest, _info = tool_store._move_to_freedesktop_trash(tp, now_ms)
                    trashed.append(str(dest))
            return {"ok": True, "count": len(trashed), "trashed": trashed, "message": f"Moved {len(trashed)} item(s) to Trash", "via": "fallback"}
        if act == "bulk_rename_apply":
            prev = _fallback_bulk_rename_preview(list(p.get("paths") or []), p)
            if prev.get("ok") is False:
                return prev
            if prev["conflict_count"] > 0:
                return {"ok": False, "error": "Bulk rename conflicts detected; resolve before applying", "items": prev["items"], "via": "fallback"}
            to_rename = [it for it in prev["items"] if it["source"] != it["destination"]]
            for it in to_rename:
                if not os.path.lexists(it["source"]):
                    return {"ok": False, "error": f"Source path does not exist: {it['source']}", "via": "fallback"}
            # Two-phase rename via unique temporary siblings so swaps/chains never clobber data
            token = uuid.uuid4().hex[:10]
            staged: list[tuple[str, str, str]] = []
            completed: list[tuple[str, str, str]] = []
            try:
                for idx, it in enumerate(to_rename):
                    src_p = Path(it["source"])
                    tmp_p = src_p.parent / f".alis-bulk-rename-{token}-{idx}-{src_p.name}"
                    os.rename(it["source"], str(tmp_p))
                    staged.append((it["source"], str(tmp_p), it["destination"]))
                for src_s, tmp_s, dst_s in staged:
                    if os.path.lexists(dst_s):
                        raise FileExistsError(f"Target already exists: {dst_s}")
                    os.rename(tmp_s, dst_s)
                    completed.append((src_s, tmp_s, dst_s))
            except OSError as exc:
                for _src_s, tmp_s, dst_s in reversed(completed):
                    try:
                        os.rename(dst_s, tmp_s)
                    except OSError:
                        pass
                for src_s, tmp_s, _dst_s in reversed(staged):
                    if os.path.lexists(tmp_s) and not os.path.lexists(src_s):
                        try:
                            os.rename(tmp_s, src_s)
                        except OSError:
                            pass
                return {"ok": False, "error": f"Bulk rename failed and was rolled back: {exc}", "via": "fallback"}
            moved = [{"from": s, "to": d} for s, _t, d in completed]
            return {"ok": True, "count": len(moved), "pairs": moved, "message": f"Renamed {len(moved)} item(s)", "via": "fallback"}
        if act == "batch_move":
            pairs = list(p.get("pairs") or [])
            validated: list[tuple[Path, Path]] = []
            seen_srcs: set[str] = set()
            seen_dsts: set[str] = set()
            src_set = {
                os.path.normpath(str(Path(str(item.get("from") or "")).expanduser()))
                for item in pairs
                if isinstance(item, dict) and str(item.get("from") or "").strip()
            }
            for item in pairs:
                if not isinstance(item, dict):
                    continue
                src_raw = str(item.get("from") or "").strip()
                dst_raw = str(item.get("to") or "").strip()
                if not src_raw or not dst_raw:
                    continue
                src_key = os.path.normpath(str(Path(src_raw).expanduser()))
                dst_key = os.path.normpath(str(Path(dst_raw).expanduser()))
                if src_key == dst_key:
                    continue
                src_p = Path(src_key)
                dst_p = Path(dst_key)
                if not os.path.lexists(src_key):
                    return {"ok": False, "error": f"Source path does not exist: {src_p}", "via": "fallback"}
                if src_key in seen_srcs:
                    return {"ok": False, "error": f"Duplicate source in batch_move: {src_p}", "via": "fallback"}
                if dst_key in seen_dsts:
                    return {"ok": False, "error": f"Duplicate destination in batch_move: {dst_p}", "via": "fallback"}
                if os.path.lexists(dst_key) and dst_key not in src_set:
                    return {"ok": False, "error": f"Destination already exists: {dst_p}", "via": "fallback"}
                seen_srcs.add(src_key)
                seen_dsts.add(dst_key)
                validated.append((src_p, dst_p))
            # Two-phase staging via unique temporary siblings so swaps (a<->b) and chains (a->b->c) never lose data.
            token = uuid.uuid4().hex[:10]
            staged: list[tuple[Path, Path, Path]] = []
            completed: list[tuple[Path, Path, Path]] = []
            try:
                for idx, (src_p, dst_p) in enumerate(validated):
                    tmp_p = src_p.parent / f".alis-batch-move-{token}-{idx}-{src_p.name}"
                    os.rename(str(src_p), str(tmp_p))
                    staged.append((src_p, tmp_p, dst_p))
                for src_p, tmp_p, dst_p in staged:
                    dst_p.parent.mkdir(parents=True, exist_ok=True)
                    if os.path.lexists(str(dst_p)):
                        raise FileExistsError(f"Destination already exists: {dst_p}")
                    shutil.move(str(tmp_p), str(dst_p))
                    completed.append((src_p, tmp_p, dst_p))
            except OSError as exc:
                for _src_p, tmp_p, dst_p in reversed(completed):
                    if os.path.lexists(str(dst_p)) and not os.path.lexists(str(tmp_p)):
                        try:
                            shutil.move(str(dst_p), str(tmp_p))
                        except OSError:
                            pass
                for src_p, tmp_p, _dst_p in reversed(staged):
                    if os.path.lexists(str(tmp_p)) and not os.path.lexists(str(src_p)):
                        try:
                            os.rename(str(tmp_p), str(src_p))
                        except OSError:
                            pass
                return {"ok": False, "error": f"Batch move failed and was rolled back: {exc}", "via": "fallback"}
            return {"ok": True, "count": len(completed), "message": f"Moved {len(completed)} item(s)", "via": "fallback"}
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": str(exc), "via": "fallback"}

    if daemon_err:
        return {"ok": False, "error": daemon_err, "via": "socket"}
    return {"ok": False, "error": f"Alis-files daemon socket offline and no fallback for action '{act}'"}
