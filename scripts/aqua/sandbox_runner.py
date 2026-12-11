"""Bubblewrap-isolated subprocess runner with process-group reaping and distinct exit states."""
import os
from pathlib import Path
import re
import selectors
import shutil
import signal
import subprocess
import threading
import time

MAX_CAPTURE_BYTES = 256 * 1024
_GLOBAL_CANCEL_EVENT = threading.Event()

# High-risk destructive shell patterns blocked from autonomous PTY execution.
_OPT_BIN_DIR = r"(?:/[\w./-]+/)?"
_WRAPPER_ITEM = (
    r"(?:[A-Za-z_][A-Za-z0-9_]*=\S+"
    rf"|{_OPT_BIN_DIR}(?:command|builtin|exec|nohup|setsid)"
    rf"|{_OPT_BIN_DIR}nice(?:\s+-n\s+-?\d+|\s+-\d+)?"
    rf"|{_OPT_BIN_DIR}timeout(?:\s+(?:-[a-zA-Z]+(?:\s+\S+)?|--[a-zA-Z0-9_-]+(?:=\S+)?))*\s+\S+"
    rf"|{_OPT_BIN_DIR}stdbuf(?:\s+-[ioe]\s*\S+)+"
    rf"|{_OPT_BIN_DIR}ionice(?:\s+-[cnt]\s*\S+)*"
    rf"|{_OPT_BIN_DIR}env(?:\s+(?:-[a-zA-Z]+|[A-Za-z_][A-Za-z0-9_]*=\S+))*"
    r")"
)
_CMD_PREFIX = rf"(?:^|[;&|(`]\s*)(?:{_WRAPPER_ITEM}\s+)*{_OPT_BIN_DIR}"
_RM_FLAG_TOKEN = r"(?:-[a-zA-Z]+|--[a-zA-Z0-9_-]+)\s+"
_RM_REC_TOKEN = r"(?:-[a-zA-Z]*[rR][a-zA-Z]*|--recursive)\s+"
_RM_DANGER_TARGET = (
    r"(?:/(?:\s|$|\*|[;&|)])"
    r"|~(?:/\*?)?(?:\s|$|[;&|)])"
    r"|\$\{?HOME\}?(?:/\*?)?(?:\s|$|[;&|)])"
    r"|/(?:home|etc|usr|var|boot|sys|proc|dev)(?:/\*?)?(?:\s|$|[;&|)]))"
)
_SUBSHELL_C_RE = re.compile(
    rf"{_CMD_PREFIX}(?:ba|z|da|a)?sh\s+(?:-[a-zA-Z]+\s+)*-[a-zA-Z]*c\s+(['\"])(.*?)\1",
    re.IGNORECASE | re.DOTALL,
)

DANGEROUS_COMMAND_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "destructive_rm_root_or_home",
        re.compile(
            rf"{_CMD_PREFIX}rm\s+(?:{_RM_FLAG_TOKEN})*{_RM_REC_TOKEN}(?:{_RM_FLAG_TOKEN})*(?:--\s+)?{_RM_DANGER_TARGET}",
            re.IGNORECASE,
        ),
    ),
    (
        "raw_disk_or_filesystem_wipe",
        re.compile(
            rf"{_CMD_PREFIX}(?:mkfs(?:\.[a-z0-9]+)?|wipefs|blkdiscard|fdisk|sfdisk|parted|gdisk|shred)\b"
            r"|\bdd\b[^\n;&|]*\bof=/dev/(?:sd|nvme|hd|vd|mmcblk|loop|mapper)"
            r"|>\s*/dev/(?:sd|nvme|hd|vd|mmcblk)",
            re.IGNORECASE,
        ),
    ),
    (
        "fork_bomb",
        re.compile(r":\s*\(\s*\)\s*\{[^}]*:\s*\|\s*:[^}]*&\s*\}\s*;\s*:"),
    ),
    (
        "system_power_or_init_halt",
        re.compile(
            rf"{_CMD_PREFIX}(?:shutdown|reboot|poweroff|halt|telinit|init\s+[06]|systemctl\s+(?:poweroff|reboot|halt|kexec|isolate))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "recursive_root_perm_change",
        re.compile(
            rf"{_CMD_PREFIX}(?:chmod|chown)\s+[^\n;&|]*(?:-R|--recursive)[^\n;&|]*\s+/(?:\s|$|\*|[;&|)])",
            re.IGNORECASE,
        ),
    ),
    (
        "privilege_escalation",
        re.compile(rf"{_CMD_PREFIX}(?:sudo|pkexec|doas|su\s+-)\b", re.IGNORECASE),
    ),
    (
        "remote_pipe_to_shell",
        re.compile(r"\b(?:curl|wget)\b[^\n|]*\|\s*(?:/[\w./-]+/)?(?:ba|z|da|a)?sh\b", re.IGNORECASE),
    ),
)


def _check_dangerous_single(cmd: str) -> str | None:
    # Normalize leading backslash escapes on command words (e.g. `\rm`, `r\m`) without touching quoted text semantics.
    de_escaped = re.sub(r"\\([a-zA-Z])", r"\1", cmd)
    for variant in (cmd, de_escaped):
        for reason, pat in DANGEROUS_COMMAND_PATTERNS:
            if pat.search(variant):
                return reason
    return None


def check_dangerous_command(command: str) -> str | None:
    """Return a non-empty block reason if `command` matches the destructive command blocklist."""
    cmd = str(command or "")
    if "\x00" in cmd:
        return "null_byte_in_command"
    hit = _check_dangerous_single(cmd)
    if hit:
        return hit
    # Inspect inline subshell payloads (`sh -c '...'` / `bash -c "..."`) recursively (bounded depth).
    pending = [cmd]
    for _ in range(3):
        next_pending: list[str] = []
        for candidate in pending:
            for m in _SUBSHELL_C_RE.finditer(candidate):
                inner = m.group(2)
                inner_hit = _check_dangerous_single(inner)
                if inner_hit:
                    return inner_hit
                next_pending.append(inner)
        if not next_pending:
            break
        pending = next_pending
    return None


def is_panic_cancelled(cancel_check=None) -> bool:
    """Public alias for checking whether global or thread panic cancellation is active."""
    return _is_cancelled(cancel_check)


def _panic_flag_path() -> Path | None:
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if runtime_dir:
        return Path(runtime_dir) / "alis-aqua-panic.flag"
    return None


def request_global_cancel() -> None:
    """Signal all in-flight sandboxed/user commands to terminate immediately."""
    _GLOBAL_CANCEL_EVENT.set()
    pflag = _panic_flag_path()
    if pflag is not None:
        try:
            pflag.write_text(f"{time.time():.6f}", encoding="utf-8")
        except OSError:
            pass


def clear_global_cancel() -> None:
    """Clear the global command cancellation signal."""
    _GLOBAL_CANCEL_EVENT.clear()
    pflag = _panic_flag_path()
    if pflag is not None:
        try:
            pflag.unlink(missing_ok=True)
        except OSError:
            pass


def _is_cancelled(cancel_check=None) -> bool:
    if _GLOBAL_CANCEL_EVENT.is_set():
        return True
    thread_cancel = getattr(threading.current_thread(), "_aqua_cancel_event", None)
    if thread_cancel is not None and thread_cancel.is_set():
        return True
    pflag = _panic_flag_path()
    if pflag is not None and pflag.exists():
        try:
            ts = float(pflag.read_text(encoding="utf-8").strip() or "0")
            if 0.0 <= (time.time() - ts) <= 2.5:
                return True
            pflag.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
    if cancel_check is not None:
        try:
            return bool(cancel_check())
        except Exception:
            return False
    return False


def _pg_alive(pgid: int) -> bool:
    if pgid <= 0:
        return False
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _kill_and_reap(proc: subprocess.Popen, *, sigterm_first: bool = True) -> None:
    pgid = proc.pid
    if sigterm_first and (proc.poll() is None or _pg_alive(pgid)):
        try:
            os.killpg(pgid, signal.SIGTERM)
        except OSError:
            pass
        if proc.poll() is None:
            try:
                proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
        else:
            # Direct child already exited, give surviving grandchildren a brief grace period.
            grace_end = time.monotonic() + 0.2
            while _pg_alive(pgid) and time.monotonic() < grace_end:
                time.sleep(0.02)
    if proc.poll() is None or _pg_alive(pgid):
        try:
            os.killpg(pgid, signal.SIGKILL)
        except OSError:
            pass
        if proc.poll() is None:
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass


def _communicate_capped(
    proc: subprocess.Popen,
    timeout: float,
    max_bytes: int = MAX_CAPTURE_BYTES,
    cancel_check=None,
) -> tuple[bytes, bytes, bool, bool]:
    out_b, err_b, timed_out, output_capped, _cancelled = _communicate_capped_ex(
        proc,
        timeout,
        max_bytes=max_bytes,
        cancel_check=cancel_check,
    )
    return out_b, err_b, timed_out, output_capped


def _communicate_capped_ex(
    proc: subprocess.Popen,
    timeout: float,
    max_bytes: int = MAX_CAPTURE_BYTES,
    cancel_check=None,
) -> tuple[bytes, bytes, bool, bool, bool]:
    """Read stdout/stderr up to `max_bytes` total with wall-clock `timeout` and cancel polling.

    Kills the child's process group if cancelled, the deadline expires, or captured
    output exceeds `max_bytes`, and guarantees pipes are closed and the child is reaped.
    """
    out_buf = bytearray()
    err_buf = bytearray()
    timed_out = False
    output_capped = False
    cancelled = False
    deadline = time.monotonic() + max(0.1, float(timeout))
    sel = selectors.DefaultSelector()
    try:
        for stream, tag in ((proc.stdout, "out"), (proc.stderr, "err")):
            if stream is not None:
                try:
                    os.set_blocking(stream.fileno(), False)
                except OSError:
                    pass
                sel.register(stream, selectors.EVENT_READ, tag)

        while sel.get_map():
            if _is_cancelled(cancel_check):
                cancelled = True
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            events = sel.select(timeout=min(0.15, remaining))
            if _is_cancelled(cancel_check):
                cancelled = True
                break
            if not events:
                continue
            for key, _mask in events:
                stream = key.fileobj
                tag = key.data
                try:
                    chunk = os.read(stream.fileno(), 8192)
                except BlockingIOError:
                    continue
                except OSError:
                    chunk = b""
                if not chunk:
                    sel.unregister(stream)
                    continue
                total_len = len(out_buf) + len(err_buf)
                room = max(0, max_bytes - total_len)
                if room > 0:
                    target = out_buf if tag == "out" else err_buf
                    target.extend(chunk[:room])
                if len(chunk) > room:
                    output_capped = True
                    break
            if output_capped:
                break

        if cancelled or timed_out or output_capped:
            _kill_and_reap(proc, sigterm_first=True)
        else:
            while proc.poll() is None:
                if _is_cancelled(cancel_check):
                    cancelled = True
                    _kill_and_reap(proc, sigterm_first=True)
                    break
                rem = deadline - time.monotonic()
                if rem <= 0:
                    timed_out = True
                    _kill_and_reap(proc, sigterm_first=True)
                    break
                try:
                    proc.wait(timeout=min(0.15, rem))
                except subprocess.TimeoutExpired:
                    continue
    finally:
        for key in list(sel.get_map().values()):
            try:
                sel.unregister(key.fileobj)
            except Exception:
                pass
        sel.close()
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass
        if proc.poll() is None:
            _kill_and_reap(proc, sigterm_first=False)

    return bytes(out_buf), bytes(err_buf), timed_out, output_capped, cancelled


class SandboxError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = str(code)
        self.message = str(message)


def bwrap_binary():
    override = os.environ.get("ALIS_AQUA_BWRAP_BIN", "").strip()
    if override:
        if override == "__MISSING__":
            return None
        return override if Path(override).is_file() and os.access(override, os.X_OK) else None
    found = shutil.which("bwrap") or ("/usr/bin/bwrap" if Path("/usr/bin/bwrap").is_file() else None)
    return found


def _build_bwrap_args(bwrap_bin, cwd, writable_dirs=None, readonly_dirs=None, allow_network=False):
    cmd = [
        bwrap_bin,
        "--ro-bind", "/usr", "/usr",
    ]
    for link_name, target in (("/lib", "usr/lib"), ("/lib64", "usr/lib64"), ("/bin", "usr/bin"), ("/sbin", "usr/bin")):
        p = Path(link_name)
        if p.is_symlink():
            cmd.extend(["--symlink", target, link_name])
        elif p.is_dir():
            cmd.extend(["--ro-bind", link_name, link_name])
    for etc_item in ("/etc/ld.so.cache", "/etc/alternatives", "/etc/localtime", "/etc/resolv.conf"):
        if Path(etc_item).exists():
            cmd.extend(["--ro-bind-try", etc_item, etc_item])
    # Cargo/rustup toolchain if present for rust-analyzer / cargo test
    home = Path.home().resolve(strict=False)
    for toolchain_dir in (home / ".cargo", home / ".rustup"):
        if toolchain_dir.is_dir():
            cmd.extend(["--ro-bind-try", str(toolchain_dir), str(toolchain_dir)])

    cmd.extend([
        "--proc", "/proc",
        "--dev", "/dev",
        "--tmpfs", "/tmp",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--cap-drop", "ALL",
        "--die-with-parent",
        "--new-session",
    ])
    if not allow_network:
        cmd.append("--unshare-net")

    ro_list = [Path(d).resolve(strict=False) for d in (readonly_dirs or []) if d]
    rw_list = [Path(d).resolve(strict=False) for d in (writable_dirs or []) if d]
    cwd_path = Path(cwd).resolve(strict=False)
    if cwd_path not in rw_list and cwd_path not in ro_list:
        ro_list.append(cwd_path)

    bound = set()
    for d in ro_list:
        s = str(d)
        if s not in bound and d.exists():
            cmd.extend(["--ro-bind-try", s, s])
            bound.add(s)
    for d in rw_list:
        s = str(d)
        if d.exists():
            cmd.extend(["--bind", s, s])
            bound.add(s)

    if cwd_path.is_dir():
        cmd.extend(["--chdir", str(cwd_path)])
    return cmd


def run_sandboxed(
    argv_or_script,
    cwd=None,
    writable_dirs=None,
    readonly_dirs=None,
    allow_network=False,
    timeout_sec=15.0,
    shell=False,
):
    bwrap_bin = bwrap_binary()
    if not bwrap_bin:
        raise SandboxError(
            "sandbox_unavailable",
            "Missing dependency: bubblewrap (bwrap) is required for sandboxed command execution.",
        )
    work_dir = Path(cwd or (Path.home() / "Desktop")).expanduser().resolve(strict=False)
    if not work_dir.is_dir():
        work_dir = Path.home().resolve(strict=False)

    timeout = max(0.5, min(180.0, float(timeout_sec or 15.0)))
    bwrap_prefix = _build_bwrap_args(
        bwrap_bin,
        cwd=work_dir,
        writable_dirs=writable_dirs,
        readonly_dirs=readonly_dirs,
        allow_network=allow_network,
    )
    if shell:
        inner_cmd = ["/usr/bin/bash", "-c", str(argv_or_script)]
    elif isinstance(argv_or_script, (list, tuple)):
        inner_cmd = [str(x) for x in argv_or_script]
    else:
        inner_cmd = ["/usr/bin/bash", "-c", str(argv_or_script)]

    full_cmd = bwrap_prefix + ["--"] + inner_cmd
    cargo_bin = str(Path.home() / ".cargo/bin")
    safe_env = {
        "PATH": f"{cargo_bin}:/usr/local/bin:/usr/bin:/bin",
        "HOME": str(Path.home().resolve(strict=False)),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TERM": "dumb",
        "PYTHONDONTWRITEBYTECODE": "1",
    }

    started = time.monotonic()
    proc = subprocess.Popen(
        full_cmd,
        cwd=str(work_dir),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=safe_env,
        start_new_session=True,
    )
    out_bytes, err_bytes, timed_out, output_capped, cancelled = _communicate_capped_ex(proc, timeout, MAX_CAPTURE_BYTES)

    elapsed_ms = int((time.monotonic() - started) * 1000)
    stdout_text = (out_bytes or b"").decode("utf-8", errors="replace")
    stderr_text = (err_bytes or b"").decode("utf-8", errors="replace")
    if output_capped:
        cap_notice = "(output exceeded 256 KiB cap; process group terminated)"
        stderr_head = stderr_text[: 8000 - len(cap_notice) - 1].rstrip()
        stderr_text = (stderr_head + "\n" + cap_notice).strip() if stderr_head else cap_notice
    combined = (stdout_text + ("\n" + stderr_text if stderr_text.strip() else "")).strip()
    lines = [ln.strip()[:220] for ln in combined.splitlines() if ln.strip()][:200]

    if cancelled:
        return {
            "status": "cancelled",
            "cancelled": True,
            "timedOut": False,
            "exitCode": -1,
            "elapsedMs": elapsed_ms,
            "lines": lines or ["(command cancelled by panic stop; child processes reaped)"],
            "stdout": stdout_text[:8000],
            "stderr": stderr_text[:8000],
            "sandboxed": True,
        }
    if timed_out:
        return {
            "status": "timed_out",
            "timedOut": True,
            "exitCode": -1,
            "elapsedMs": elapsed_ms,
            "lines": lines or [f"(command timed out after {timeout:.1f}s; child processes reaped)"],
            "stdout": stdout_text[:8000],
            "stderr": stderr_text[:8000],
            "sandboxed": True,
        }
    exit_code = int(proc.returncode if proc.returncode is not None else -1)
    status = "completed" if exit_code == 0 else "failed"
    if not lines:
        lines = ["(completed with exit 0)" if exit_code == 0 else f"(failed with exit {exit_code})"]
    return {
        "status": status,
        "timedOut": False,
        "exitCode": exit_code,
        "elapsedMs": elapsed_ms,
        "lines": lines,
        "stdout": stdout_text[:8000],
        "stderr": stderr_text[:8000],
        "sandboxed": True,
    }


_ARGV_DANGEROUS_BINARIES = frozenset((
    "sh", "bash", "zsh", "dash", "ash", "ksh", "fish",
    "rm", "wipefs", "blkdiscard", "fdisk", "sfdisk", "parted", "gdisk", "shred",
    "dd", "shutdown", "reboot", "poweroff", "halt", "telinit", "init",
    "chmod", "chown", "sudo", "pkexec", "doas", "su", "systemctl",
    "env", "command", "builtin", "exec", "nohup", "nice", "timeout", "setsid",
    "stdbuf", "ionice", "chrt", "curl", "wget",
))

_ARGV_WRAPPER_BINARIES = frozenset((
    "env", "command", "builtin", "exec", "nohup", "nice", "timeout",
    "setsid", "stdbuf", "ionice", "chrt",
))


def _unwrap_argv_wrappers(argv: list[str]) -> list[str]:
    """Peel leading wrapper commands (env, timeout, nohup, nice, setsid, etc.) to inspect inner argv."""
    cur = list(argv)
    for _ in range(8):
        if not cur:
            break
        exe = Path(str(cur[0])).name.lower()
        if exe not in _ARGV_WRAPPER_BINARIES:
            break
        idx = 1
        n = len(cur)
        if exe == "env":
            while idx < n:
                tok = str(cur[idx])
                if tok == "--":
                    idx += 1
                    break
                if tok in ("-u", "-C", "--unset", "--chdir", "-S", "--split-string"):
                    idx += 2
                    continue
                if tok.startswith("-") or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok):
                    idx += 1
                    continue
                break
        elif exe == "timeout":
            while idx < n:
                tok = str(cur[idx])
                if tok == "--":
                    idx += 1
                    break
                if tok in ("-k", "-s", "--kill-after", "--signal"):
                    idx += 2
                    continue
                if tok.startswith("-"):
                    idx += 1
                    continue
                # Skip DURATION positional argument
                idx += 1
                break
        elif exe == "nice":
            while idx < n:
                tok = str(cur[idx])
                if tok == "--":
                    idx += 1
                    break
                if tok in ("-n", "--adjustment"):
                    idx += 2
                    continue
                if tok.startswith("-"):
                    idx += 1
                    continue
                break
        elif exe in ("stdbuf", "ionice", "chrt"):
            while idx < n:
                tok = str(cur[idx])
                if tok == "--":
                    idx += 1
                    break
                if tok in ("-i", "-o", "-e", "-c", "-n", "-p"):
                    idx += 2
                    continue
                if tok.startswith("-"):
                    idx += 1
                    continue
                if exe == "chrt" and tok.isdigit():
                    idx += 1
                    continue
                break
        else:
            # nohup, setsid, command, builtin, exec
            while idx < n:
                tok = str(cur[idx])
                if tok == "--":
                    idx += 1
                    break
                if exe == "exec" and tok == "-a":
                    idx += 2
                    continue
                if tok.startswith("-"):
                    idx += 1
                    continue
                break
        if idx >= n:
            break
        cur = cur[idx:]
    return cur


def _check_dangerous_argv(argv: list[str]) -> str | None:
    if not argv:
        return None
    for item in argv:
        if "\x00" in str(item):
            return "null_byte_in_command"
    inner = _unwrap_argv_wrappers([str(x) for x in argv])
    if not inner:
        return None
    exe_name = Path(str(inner[0])).name.lower()
    if exe_name in ("sh", "bash", "zsh", "dash", "ash", "ksh", "fish"):
        for idx, tok in enumerate(inner[1:], start=1):
            if tok == "--":
                break
            if tok == "-c" or (tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:]):
                if idx + 1 < len(inner):
                    hit = check_dangerous_command(str(inner[idx + 1]))
                    if hit:
                        return hit
        return check_dangerous_command(" ".join(str(x) for x in inner))
    if exe_name in _ARGV_DANGEROUS_BINARIES or exe_name.startswith("mkfs"):
        return check_dangerous_command(" ".join(str(x) for x in inner))
    return None


def run_user_command(
    argv_or_script,
    cwd=None,
    timeout_sec=20.0,
    shell=True,
    allow_dangerous=False,
):
    """Run a command with the user's full local session environment and permissions."""
    if os.environ.get("ALIS_AQUA_BWRAP_BIN") == "__MISSING__":
        raise SandboxError(
            "sandbox_unavailable",
            "Missing dependency: bubblewrap (bwrap) is required for sandboxed command execution.",
        )
    if not allow_dangerous:
        if shell or not isinstance(argv_or_script, (list, tuple)):
            blocked_reason = check_dangerous_command(str(argv_or_script or ""))
        else:
            blocked_reason = _check_dangerous_argv([str(x) for x in argv_or_script])
        if blocked_reason:
            raise SandboxError(
                "dangerous_command_blocked",
                f"Blocked dangerous command ({blocked_reason}).",
            )
    home = Path.home().resolve(strict=False)
    work_dir = Path(cwd or home).expanduser().resolve(strict=False)
    if not work_dir.is_dir():
        work_dir = home

    timeout = max(0.5, min(180.0, float(timeout_sec or 20.0)))
    if shell:
        cmd = ["/usr/bin/bash", "-c", str(argv_or_script)]
    elif isinstance(argv_or_script, (list, tuple)):
        cmd = [str(x) for x in argv_or_script]
    else:
        cmd = ["/usr/bin/bash", "-c", str(argv_or_script)]

    env = dict(os.environ)
    cargo_bin = str(home / ".cargo/bin")
    local_bin = str(home / ".local/bin")
    current_path = env.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    env["PATH"] = f"{local_bin}:{cargo_bin}:{current_path}"
    env["HOME"] = str(home)
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    started = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        cwd=str(work_dir),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        start_new_session=True,
    )
    out_bytes, err_bytes, timed_out, output_capped, cancelled = _communicate_capped_ex(proc, timeout, MAX_CAPTURE_BYTES)

    elapsed_ms = int((time.monotonic() - started) * 1000)
    stdout_text = (out_bytes or b"").decode("utf-8", errors="replace")
    stderr_text = (err_bytes or b"").decode("utf-8", errors="replace")
    if output_capped:
        cap_notice = "(output exceeded 256 KiB cap; process group terminated)"
        stderr_head = stderr_text[: 8000 - len(cap_notice) - 1].rstrip()
        stderr_text = (stderr_head + "\n" + cap_notice).strip() if stderr_head else cap_notice
    combined = (stdout_text + ("\n" + stderr_text if stderr_text.strip() else "")).strip()
    lines = [ln.strip()[:220] for ln in combined.splitlines() if ln.strip()][:200]

    if cancelled:
        return {
            "status": "cancelled",
            "cancelled": True,
            "timedOut": False,
            "exitCode": -1,
            "elapsedMs": elapsed_ms,
            "lines": lines or ["(command cancelled by panic stop; child processes reaped)"],
            "stdout": stdout_text[:8000],
            "stderr": stderr_text[:8000],
            "sandboxed": True,
        }
    if timed_out:
        return {
            "status": "timed_out",
            "timedOut": True,
            "exitCode": -1,
            "elapsedMs": elapsed_ms,
            "lines": lines or [f"(command timed out after {timeout:.1f}s; child processes reaped)"],
            "stdout": stdout_text[:8000],
            "stderr": stderr_text[:8000],
            "sandboxed": False,
        }
    exit_code = int(proc.returncode if proc.returncode is not None else -1)
    status = "completed" if exit_code == 0 else "failed"
    if not lines:
        lines = ["(completed with exit 0)" if exit_code == 0 else f"(failed with exit {exit_code})"]
    return {
        "status": status,
        "timedOut": False,
        "exitCode": exit_code,
        "elapsedMs": elapsed_ms,
        "lines": lines,
        "stdout": stdout_text[:8000],
        "stderr": stderr_text[:8000],
        "sandboxed": False,
    }
