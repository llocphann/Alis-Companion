#!/usr/bin/env python3
"""Verify human-only Git commit attribution (author, committer, and trailers)."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

ZERO_OID = "0" * 40

FORBIDDEN_IDENTITY_RE = re.compile(
    r"(?i)(?:\[bot\]|\bbot\b|codex|claude|gemini|antigravity|copilot|openai|"
    r"anthropic|dependabot|github-actions|cursoragent|devin|factory-droid|"
    r"ampcode|actions@users\.noreply\.github\.com|noreply@anthropic\.com|"
    r"noreply@github\.com)"
)

TRAILER_LINE_RE = re.compile(
    r"(?im)^(co-authored-by|signed-off-by|acked-by|reviewed-by|"
    r"tested-by|reported-by|assisted-by|generated-by|helped-by)\s*:\s*(.+)$"
)


def _git(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd else None,
        text=True,
        capture_output=True,
    )


def _configured_identity(cwd: Path | None = None) -> tuple[str, str]:
    name = _git("config", "user.name", cwd=cwd).stdout.strip()
    email = _git("config", "user.email", cwd=cwd).stdout.strip()
    return name, email


def _resolve_env_identity(cwd: Path | None = None) -> tuple[str, str, str, str]:
    cfg_name, cfg_email = _configured_identity(cwd)
    aname = os.environ.get("GIT_AUTHOR_NAME", "").strip() or cfg_name
    aemail = os.environ.get("GIT_AUTHOR_EMAIL", "").strip() or cfg_email
    cname = os.environ.get("GIT_COMMITTER_NAME", "").strip() or cfg_name or aname
    cemail = os.environ.get("GIT_COMMITTER_EMAIL", "").strip() or cfg_email or aemail
    return aname, aemail, cname, cemail


def _check_identity_pair(label: str, name: str, email: str, exp_name: str, exp_email: str) -> list[str]:
    errors: list[str] = []
    if not name or not email:
        errors.append(f"{label} identity is incomplete: name={name!r}, email={email!r}")
        return errors
    for field_name, val in ((f"{label}.name", name), (f"{label}.email", email)):
        if FORBIDDEN_IDENTITY_RE.search(val):
            errors.append(f"{field_name} matches forbidden bot/AI identity: {val!r}")
    if exp_name and name != exp_name:
        errors.append(f"{label}.name {name!r} does not match git config user.name {exp_name!r}")
    if exp_email and email.lower() != exp_email.lower():
        errors.append(f"{label}.email {email!r} does not match git config user.email {exp_email!r}")
    return errors


def _check_message_text(text: str, source: str) -> list[str]:
    errors: list[str] = []
    for raw_line in text.splitlines():
        if raw_line.lstrip().startswith("#"):
            continue
        m = TRAILER_LINE_RE.match(raw_line.strip())
        if not m:
            continue
        key, value = m.group(1), m.group(2).strip()
        if FORBIDDEN_IDENTITY_RE.search(value) or FORBIDDEN_IDENTITY_RE.search(key):
            errors.append(f"{source}: forbidden attribution trailer '{key}: {value}'")
        elif key.lower() == "co-authored-by" and "noreply" in value.lower():
            errors.append(f"{source}: forbidden noreply Co-authored-by trailer '{key}: {value}'")
    return errors


def check_env(cwd: Path | None = None) -> list[str]:
    exp_name, exp_email = _configured_identity(cwd)
    aname, aemail, cname, cemail = _resolve_env_identity(cwd)
    errors = _check_identity_pair("Author", aname, aemail, exp_name, exp_email)
    errors += _check_identity_pair("Committer", cname, cemail, exp_name, exp_email)
    return errors


def check_msg(path: Path) -> list[str]:
    if not path.is_file():
        return [f"commit message file not found: {path}"]
    return _check_message_text(path.read_text(encoding="utf-8", errors="replace"), str(path))


def check_revs(rev_args: list[str], cwd: Path | None = None) -> list[str]:
    exp_name, exp_email = _configured_identity(cwd)
    res = _git("rev-list", *rev_args, cwd=cwd)
    if res.returncode != 0:
        return [f"git rev-list {' '.join(rev_args)} failed: {res.stderr.strip()}"]
    shas = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    if not shas:
        return []
    errors: list[str] = []
    for sha in shas:
        meta = _git("show", "-s", "--format=%an%x00%ae%x00%cn%x00%ce%x00%B", sha, cwd=cwd)
        if meta.returncode != 0:
            errors.append(f"git show {sha[:9]} failed: {meta.stderr.strip()}")
            continue
        parts = meta.stdout.split("\x00", 4)
        if len(parts) < 5:
            errors.append(f"unexpected metadata format for {sha[:9]}")
            continue
        aname, aemail, cname, cemail, body = parts
        short = sha[:9]
        for err in _check_identity_pair(f"{short} Author", aname, aemail, exp_name, exp_email):
            errors.append(err)
        for err in _check_identity_pair(f"{short} Committer", cname, cemail, exp_name, exp_email):
            errors.append(err)
        errors.extend(_check_message_text(body, f"commit {short}"))
    return errors


def check_pre_push_stdin(cwd: Path | None = None) -> list[str]:
    errors = check_env(cwd)
    lines = [line.strip() for line in sys.stdin.read().splitlines() if line.strip()]
    for line in lines:
        parts = line.split()
        if len(parts) != 4:
            continue
        _lref, lsha, _rref, rsha = parts
        if lsha == ZERO_OID:
            continue
        lcommit = _git("rev-parse", "--verify", f"{lsha}^{{commit}}", cwd=cwd)
        if lcommit.returncode != 0:
            continue
        ltarget = lcommit.stdout.strip()
        if rsha == ZERO_OID:
            errors.extend(check_revs([ltarget, "--not", "--remotes"], cwd=cwd))
        else:
            rcommit = _git("rev-parse", "--verify", f"{rsha}^{{commit}}", cwd=cwd)
            if rcommit.returncode == 0:
                errors.extend(check_revs([f"{rcommit.stdout.strip()}..{ltarget}"], cwd=cwd))
            else:
                errors.extend(check_revs([ltarget, "--not", "--remotes"], cwd=cwd))
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Enforce human-only commit attribution.")
    parser.add_argument("--check-env", action="store_true", help="Validate author/committer identity before commit.")
    parser.add_argument("--check-msg", type=Path, help="Validate commit message file against bot/AI trailers.")
    parser.add_argument("--check-range", nargs="+", help="Validate git rev-list arguments (e.g. @{u}..HEAD).")
    parser.add_argument("--check-all-head", action="store_true", help="Validate every commit reachable from HEAD.")
    parser.add_argument("--check-pre-push-stdin", action="store_true", help="Validate pre-push ref updates read from stdin.")
    args = parser.parse_args()

    errors: list[str] = []
    if args.check_env:
        errors.extend(check_env())
    if args.check_msg is not None:
        errors.extend(check_msg(args.check_msg))
    if args.check_range is not None:
        errors.extend(check_revs(args.check_range))
    if args.check_all_head:
        errors.extend(check_revs(["HEAD"]))
    if args.check_pre_push_stdin:
        errors.extend(check_pre_push_stdin())

    if not any((args.check_env, args.check_msg is not None, args.check_range is not None, args.check_all_head, args.check_pre_push_stdin)):
        parser.print_help(sys.stderr)
        return 2

    if errors:
        for err in errors:
            print(f"[attribution-gate] ERROR: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
