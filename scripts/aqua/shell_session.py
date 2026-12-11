#!/usr/bin/env python3
"""PTY-backed persistent stateful shell sessions for Alis-Companion.

Maintains interactive bash sessions across agent turns so `cd`, virtualenvs,
and exported environment variables persist safely with hard output & timeout
bounds plus clean process-group termination on panic stop or close.
"""
from __future__ import annotations

import atexit
import codecs
import fcntl
import os
from pathlib import Path
import pty
import re
import select
import signal
import subprocess
import termios
import threading
import time
import uuid

try:
    import sandbox_runner
except Exception:
    sandbox_runner = None

try:
    from process_scope import clean_child_env as _clean_child_env
except Exception:
    _clean_child_env = None


_MAX_SESSIONS = 6
_MAX_OUTPUT_CHARS = 64_000
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_LOCK = threading.RLock()
_SESSIONS: dict[str, "_PtySession"] = {}


def _strip_ansi(raw: str) -> str:
    txt = _ANSI_RE.sub("", raw or "")
    return txt.replace("\r\n", "\n").replace("\r", "\n")


class _PtySession:
    _closing: bool = False
    _wake_r: int = -1
    _wake_w: int = -1

    def __init__(self, session_id: str, cwd: str, shell_bin: str = "/bin/bash") -> None:
        self.session_id = session_id
        self.cwd = cwd
        self.shell_bin = shell_bin
        self.created_ms = int(time.time() * 1000)
        self.last_used_ms = self.created_ms
        self._lock = threading.Lock()
        self._wake_lock = threading.Lock()
        self._closing = False
        self._wake_r, self._wake_w = os.pipe()
        for wfd in (self._wake_r, self._wake_w):
            try:
                wfl = fcntl.fcntl(wfd, fcntl.F_GETFL)
                fcntl.fcntl(wfd, fcntl.F_SETFL, wfl | os.O_NONBLOCK)
            except OSError:
                pass

        env = _clean_child_env() if callable(_clean_child_env) else os.environ.copy()
        env["TERM"] = "dumb"
        env["PS1"] = ""
        env["PROMPT_COMMAND"] = ""

        master_fd, slave_fd = pty.openpty()
        try:
            attrs = termios.tcgetattr(slave_fd)
            attrs[3] = attrs[3] & ~termios.ECHO
            termios.tcsetattr(slave_fd, termios.TCSANOW, attrs)
        except Exception:
            pass

        self.master_fd = master_fd
        try:
            self.proc = subprocess.Popen(
                [shell_bin, "--norc", "--noprofile", "-i"],
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                cwd=cwd,
                env=env,
                start_new_session=True,
                close_fds=True,
            )
        except Exception:
            try:
                os.close(self.master_fd)
            except OSError:
                pass
            self.master_fd = -1
            for wfd_attr in ("_wake_r", "_wake_w"):
                wfd = getattr(self, wfd_attr, -1)
                if wfd >= 0:
                    try:
                        os.close(wfd)
                    except OSError:
                        pass
                    setattr(self, wfd_attr, -1)
            raise
        finally:
            try:
                os.close(slave_fd)
            except OSError:
                pass
        fl = fcntl.fcntl(self.master_fd, fcntl.F_GETFL)
        fcntl.fcntl(self.master_fd, fcntl.F_SETFL, fl | os.O_NONBLOCK)
        # Drain initial shell prompt noise briefly
        self._drain_available(0.08)

    def is_alive(self) -> bool:
        return self.proc.poll() is None

    def _write_all(self, data: bytes, timeout: float = 5.0) -> None:
        """Write every byte to non-blocking master_fd, handling partial writes and EAGAIN."""
        view = memoryview(data)
        written = 0
        deadline = time.monotonic() + max(0.2, float(timeout))
        while written < len(view):
            if self._closing or self.master_fd < 0:
                raise OSError("PTY session closed")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("PTY write timed out")
            read_fds = [self._wake_r] if self._wake_r >= 0 else []
            r_ready, writable, _ = select.select(read_fds, [self.master_fd], [], min(0.1, remaining))
            if r_ready or self._closing or self.master_fd < 0:
                raise OSError("PTY session closed")
            if not writable:
                continue
            try:
                n = os.write(self.master_fd, view[written:])
            except BlockingIOError:
                continue
            if n <= 0:
                raise OSError("Zero-byte write to PTY master_fd")
            written += n

    def _drain_available(self, wait_sec: float = 0.05) -> str:
        end = time.monotonic() + max(0.0, wait_sec)
        chunks: list[str] = []
        total = 0
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        while time.monotonic() < end:
            if self._closing or self.master_fd < 0:
                break
            read_fds = [self.master_fd] + ([self._wake_r] if self._wake_r >= 0 else [])
            r, _, _ = select.select(read_fds, [], [], 0.02)
            if not r:
                continue
            if self._wake_r >= 0 and self._wake_r in r:
                break
            try:
                data = os.read(self.master_fd, 4096)
            except BlockingIOError:
                continue
            except OSError:
                break
            if not data:
                break
            txt = decoder.decode(data, final=False)
            if txt:
                chunks.append(txt)
                total += len(txt)
            if total >= _MAX_OUTPUT_CHARS:
                break
        tail = decoder.decode(b"", final=True)
        if tail:
            chunks.append(tail)
        return "".join(chunks)

    def run(self, command: str, timeout: float = 15.0) -> dict:
        cmd = str(command or "").strip()
        if not cmd:
            return {"ok": False, "error": "empty_command", "sessionId": self.session_id}
        if sandbox_runner is not None:
            blocked_reason = sandbox_runner.check_dangerous_command(cmd)
            if blocked_reason:
                return {
                    "ok": False,
                    "error": f"dangerous_command_blocked:{blocked_reason}",
                    "sessionId": self.session_id,
                }
        if not self.is_alive():
            return {"ok": False, "error": "session_exited", "sessionId": self.session_id}

        marker = f"__ALIS_PTY_DONE_{uuid.uuid4().hex[:12]}__"
        eff_timeout = max(0.5, min(120.0, float(timeout or 15.0)))
        with self._lock:
            if self._closing or self.master_fd < 0 or not self.is_alive():
                return {"ok": False, "error": "session_exited", "sessionId": self.session_id}
            self.last_used_ms = int(time.time() * 1000)
            self._drain_available(0.01)
            wrapped = f"{cmd}\nprintf '\\n{marker}:%d:%s\\n' \"$?\" \"$PWD\"\n"
            try:
                self._write_all(wrapped.encode("utf-8"), timeout=min(5.0, eff_timeout))
            except (OSError, TimeoutError) as exc:
                return {"ok": False, "error": str(exc), "sessionId": self.session_id}

            buf = ""
            decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            deadline = time.monotonic() + eff_timeout
            timed_out = False
            cancelled = False
            marker_re = re.compile(rf"{re.escape(marker)}:(-?\d+):([^\n]*)\n")

            while True:
                if self._closing or self.master_fd < 0:
                    cancelled = True
                    break
                if sandbox_runner is not None and getattr(sandbox_runner, "is_panic_cancelled", getattr(sandbox_runner, "_is_cancelled", lambda: False))():
                    cancelled = True
                    self.interrupt(drain=True, _holding_lock=True)
                    break
                m = marker_re.search(buf)
                if m:
                    exit_code = int(m.group(1))
                    new_cwd = m.group(2).strip() or self.cwd
                    self.cwd = new_cwd
                    clean_out = _strip_ansi(buf[: m.start()]).strip()
                    truncated = len(clean_out) > _MAX_OUTPUT_CHARS
                    if truncated:
                        clean_out = clean_out[-_MAX_OUTPUT_CHARS:]
                    return {
                        "ok": True,
                        "sessionId": self.session_id,
                        "exitCode": exit_code,
                        "cwd": self.cwd,
                        "output": clean_out,
                        "truncated": truncated,
                        "timedOut": False,
                        "cancelled": False,
                    }
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    self.interrupt(drain=True, _holding_lock=True)
                    break
                read_fds = [self.master_fd] + ([self._wake_r] if self._wake_r >= 0 else [])
                r, _, _ = select.select(read_fds, [], [], min(0.1, remaining))
                if not r:
                    continue
                if self._wake_r >= 0 and self._wake_r in r:
                    cancelled = True
                    break
                try:
                    data = os.read(self.master_fd, 4096)
                except BlockingIOError:
                    continue
                except OSError:
                    break
                if not data:
                    break
                buf += decoder.decode(data, final=False)
                if len(buf) > _MAX_OUTPUT_CHARS * 2:
                    buf = buf[-_MAX_OUTPUT_CHARS:]

            buf += decoder.decode(b"", final=True)
            clean_out = _strip_ansi(buf).strip()
            return {
                "ok": False,
                "sessionId": self.session_id,
                "exitCode": -1,
                "cwd": self.cwd,
                "output": clean_out[-_MAX_OUTPUT_CHARS:],
                "timedOut": timed_out,
                "cancelled": cancelled,
                "error": "cancelled" if cancelled else ("timeout" if timed_out else "eof"),
            }

    def read_pending(self) -> dict:
        with self._lock:
            out = _strip_ansi(self._drain_available(0.05)).strip()
            return {
                "ok": True,
                "sessionId": self.session_id,
                "alive": self.is_alive(),
                "cwd": self.cwd,
                "output": out[-_MAX_OUTPUT_CHARS:],
            }

    def _fg_pgid(self) -> int | None:
        if self.master_fd < 0:
            return None
        try:
            pg = os.tcgetpgrp(self.master_fd)
            return pg if pg > 0 else None
        except OSError:
            return None

    @staticmethod
    def _pg_alive(pgid: int) -> bool:
        try:
            os.killpg(pgid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False

    def interrupt(self, *, drain: bool = True, _holding_lock: bool = False) -> None:
        if not self.is_alive():
            return
        acquired = True if _holding_lock else self._lock.acquire(blocking=False)
        try:
            fg = self._fg_pgid() if acquired else None
            # Deliver Ctrl-C via PTY line discipline only when holding self._lock,
            # and always deliver SIGINT to the active foreground / shell process group.
            if acquired and self.master_fd >= 0:
                try:
                    self._write_all(b"\x03", timeout=0.5)
                except (OSError, TimeoutError):
                    pass
            target_pg = fg if (fg and fg != self.proc.pid) else self.proc.pid
            try:
                os.killpg(target_pg, signal.SIGINT)
            except OSError:
                pass
            if not drain or not acquired:
                return
            # Confirm foreground child stopped and drain residual output so next command stays clean
            wait_end = time.monotonic() + 0.35
            while time.monotonic() < wait_end:
                self._drain_available(0.04)
                cur_fg = self._fg_pgid()
                if cur_fg is None or cur_fg == self.proc.pid:
                    break
            cur_fg = self._fg_pgid()
            if cur_fg is not None and cur_fg != self.proc.pid and self._pg_alive(cur_fg):
                try:
                    os.killpg(cur_fg, signal.SIGTERM)
                except OSError:
                    pass
                term_end = time.monotonic() + 0.25
                while time.monotonic() < term_end:
                    self._drain_available(0.04)
                    if not self._pg_alive(cur_fg) or self._fg_pgid() == self.proc.pid:
                        break
                if self._pg_alive(cur_fg):
                    try:
                        os.killpg(cur_fg, signal.SIGKILL)
                    except OSError:
                        pass
            self._drain_available(0.12)
        finally:
            if not _holding_lock and acquired:
                self._lock.release()

    def close(self) -> None:
        self._closing = True
        wlock = getattr(self, "_wake_lock", None)
        if wlock is not None:
            with wlock:
                wfd = getattr(self, "_wake_w", -1)
                if isinstance(wfd, int) and wfd >= 0:
                    try:
                        os.write(wfd, b"\x01")
                    except OSError:
                        pass
        else:
            wfd = getattr(self, "_wake_w", -1)
            if isinstance(wfd, int) and wfd >= 0:
                try:
                    os.write(wfd, b"\x01")
                except OSError:
                    pass
        if self.is_alive():
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
                self.proc.wait(timeout=1.0)
            except Exception:
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except OSError:
                    pass
                try:
                    self.proc.wait(timeout=1.0)
                except Exception:
                    pass
        lock = getattr(self, "_lock", None)
        if lock is not None:
            lock.acquire()
        try:
            if getattr(self, "master_fd", -1) >= 0:
                try:
                    os.close(self.master_fd)
                except OSError:
                    pass
                self.master_fd = -1
            if wlock is not None:
                with wlock:
                    for attr in ("_wake_r", "_wake_w"):
                        fd = getattr(self, attr, -1)
                        if isinstance(fd, int) and fd >= 0:
                            setattr(self, attr, -1)
                            try:
                                os.close(fd)
                            except OSError:
                                pass
            else:
                for attr in ("_wake_r", "_wake_w"):
                    fd = getattr(self, attr, -1)
                    if isinstance(fd, int) and fd >= 0:
                        setattr(self, attr, -1)
                        try:
                            os.close(fd)
                        except OSError:
                            pass
        finally:
            if lock is not None:
                lock.release()


def _close_all_sessions() -> None:
    with _LOCK:
        for sid, sess in list(_SESSIONS.items()):
            try:
                sess.close()
            except Exception:
                pass
        _SESSIONS.clear()


atexit.register(_close_all_sessions)


def dispatch(
    op: str,
    *,
    session_id: str = "",
    command: str = "",
    cwd: str = "",
    timeout: float = 15.0,
) -> dict:
    """Operate persistent stateful PTY shell sessions (`open|run|read|interrupt|close|list`)."""
    act = str(op or "run").strip().lower()
    sid = str(session_id or "default").strip() or "default"
    with _LOCK:
        if act == "list":
            return {
                "ok": True,
                "sessions": [
                    {
                        "sessionId": k,
                        "cwd": s.cwd,
                        "alive": s.is_alive(),
                        "createdMs": s.created_ms,
                        "lastUsedMs": s.last_used_ms,
                    }
                    for k, s in _SESSIONS.items()
                ],
            }
        if act == "close":
            sess = _SESSIONS.pop(sid, None)
            if sess is not None:
                sess.close()
            return {"ok": True, "sessionId": sid, "closed": sess is not None}
        if act == "close_all":
            count = len(_SESSIONS)
            _close_all_sessions()
            return {"ok": True, "closedCount": count}

        sess = _SESSIONS.get(sid)
        if act in ("read", "interrupt"):
            if sess is None or not sess.is_alive():
                if sess is not None:
                    sess.close()
                    _SESSIONS.pop(sid, None)
                return {"ok": False, "sessionId": sid, "alive": False, "error": "session_not_found"}
        elif act == "open" or sess is None or not sess.is_alive():
            if sess is not None:
                sess.close()
                _SESSIONS.pop(sid, None)
            if len(_SESSIONS) >= _MAX_SESSIONS:
                oldest = min(_SESSIONS.items(), key=lambda item: item[1].last_used_ms)[0]
                old_s = _SESSIONS.pop(oldest)
                old_s.close()
            target_cwd = str(Path(cwd or os.path.expanduser("~")).expanduser().resolve(strict=False))
            if not Path(target_cwd).is_dir():
                target_cwd = os.path.expanduser("~")
            sess = _PtySession(sid, target_cwd)
            _SESSIONS[sid] = sess
            if act == "open" and not str(command or "").strip():
                return {"ok": True, "sessionId": sid, "cwd": sess.cwd, "opened": True}

    if act == "read":
        return sess.read_pending()
    if act == "interrupt":
        sess.interrupt()
        return {"ok": True, "sessionId": sid, "interrupted": True}
    if act in ("run", "open"):
        return sess.run(command, timeout=timeout)
    return {"ok": False, "error": f"Unknown shell_session operation '{act}'"}
