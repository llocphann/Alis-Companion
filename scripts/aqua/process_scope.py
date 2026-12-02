"""Systemd transient-scope & child-environment sanitization helpers for Alis-Companion.

Detached user applications, browsers, file managers, and external model servers
spawned by Companion must run in their own transient systemd user `.scope` and
without Alis's internal Quickshell jemalloc / glthread / Qt scale env overrides.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from functools import lru_cache
import os
from pathlib import Path
import shutil
import stat

_SHELL_ONLY_ENV_VARS = (
    "MALLOC_CONF",
    "MALLOC_ARENA_MAX",
    "MALLOC_MMAP_THRESHOLD_",
    "DRIRC_CONFIGDIR",
    "QT_SCALE_FACTOR",
    "QT_SCALE_FACTOR_ROUNDING_POLICY",
    "QSG_ATLAS_WIDTH",
    "QSG_ATLAS_HEIGHT",
    "QML_USE_GLYPHCACHE_WORKAROUND",
    "QT_ENABLE_GLYPH_CACHE_WORKAROUND",
    "LC_ALL",
    "LC_CTYPE",
    "QT_LOGGING_RULES",
    "QS_DISABLE_CRASH_HANDLER",
    "ALIS_DISABLE_HOT_RELOAD",
    "QT_QPA_PLATFORMTHEME",
    "QT_STYLE_OVERRIDE",
    "ELECTRON_OZONE_PLATFORM_HINT",
)


@lru_cache(maxsize=1)
def _process_in_alis_service_cgroup() -> bool:
    try:
        raw = Path("/proc/self/cgroup").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    return "alis.service" in raw


def should_scope_child() -> bool:
    """Return True when detached children should be placed in a transient systemd scope."""
    if os.environ.get("ALIS_DISABLE_SYSTEMD_SCOPE") == "1":
        return False
    if os.environ.get("ALIS_FORCE_SYSTEMD_SCOPE") == "1":
        return True
    if any(
        os.environ.get(flag) == "1"
        for flag in ("ALIS_TEST_ISOLATED", "AQUA_TEST_ISOLATED", "ALIS_COMPANION_ISOLATED")
    ):
        return False
    return _process_in_alis_service_cgroup()


def clean_child_env(base_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return a copy of `base_env` stripped of Alis shell-only runtime overrides."""
    env = dict(os.environ if base_env is None else base_env)

    orig_malloc_set = env.pop("_ALIS_ORIG_MALLOC_CONF_SET", None)
    orig_malloc = env.pop("_ALIS_ORIG_MALLOC_CONF", None)
    orig_drirc_set = env.pop("_ALIS_ORIG_DRIRC_CONFIGDIR_SET", None)
    orig_drirc = env.pop("_ALIS_ORIG_DRIRC_CONFIGDIR", None)

    gpu_policy_vars = env.pop("ALIS_SHELL_GPU_POLICY_VARS", "")
    for gpu_var in str(gpu_policy_vars or "").split():
        env.pop(gpu_var, None)

    for key in _SHELL_ONLY_ENV_VARS:
        env.pop(key, None)

    if orig_malloc_set == "1" and orig_malloc:
        env["MALLOC_CONF"] = orig_malloc
    if orig_drirc_set == "1" and orig_drirc:
        env["DRIRC_CONFIGDIR"] = orig_drirc

    child_ld = env.pop("ALIS_CHILD_LD_PRELOAD", None)
    if child_ld is not None:
        if child_ld.strip():
            env["LD_PRELOAD"] = child_ld.strip()
        else:
            env.pop("LD_PRELOAD", None)
    elif env.get("LD_PRELOAD"):
        parts = [
            p for p in env["LD_PRELOAD"].replace(":", " ").split()
            if p and "libjemalloc" not in os.path.basename(p)
        ]
        if parts:
            env["LD_PRELOAD"] = ":".join(parts)
        else:
            env.pop("LD_PRELOAD", None)

    return env


def _systemd_user_bus_ready() -> bool:
    rt_dir = os.environ.get("XDG_RUNTIME_DIR", "").strip() or f"/run/user/{os.getuid()}"
    sock = os.path.join(rt_dir, "systemd", "private")
    try:
        st = os.stat(sock)
        return stat.S_ISSOCK(st.st_mode)
    except OSError:
        return False


def scope_cmd(
    argv: Sequence[str],
    description: str = "Alis Companion App",
    *,
    force: bool = False,
) -> list[str]:
    """Wrap `argv` in `systemd-run --user --scope` when escaping `alis.service`."""
    cmd = [str(x) for x in argv if str(x)]
    if not cmd:
        return []
    if cmd[0].endswith("/systemd-run") or os.path.basename(cmd[0]) == "systemd-run":
        return cmd
    if not force and not should_scope_child():
        return cmd
    systemd_run = shutil.which("systemd-run") or (
        "/usr/bin/systemd-run" if os.path.isfile("/usr/bin/systemd-run") else None
    )
    if not systemd_run or not _systemd_user_bus_ready():
        return cmd
    desc = str(description or "Alis Companion App").strip()
    prefix = [systemd_run, "--user", "--scope", "--quiet", "--collect", "--same-dir"]
    if desc:
        prefix.append(f"--description={desc}")
    prefix.append("--")
    return prefix + cmd
