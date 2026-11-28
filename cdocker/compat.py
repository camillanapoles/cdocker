"""Termux <-> Linux automatic compatibility helpers."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

from .state import get_chroot_distro_root

DEFAULT_LINUX_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

# Termux/Android host env vars that should never leak into standard Linux containers.
HOST_ENV_STRIP_KEYS: tuple[str, ...] = (
    "LD_PRELOAD",
    "LD_LIBRARY_PATH",
    "ANDROID_ROOT",
    "ANDROID_DATA",
    "ANDROID_ART_ROOT",
    "ANDROID_I18N_ROOT",
    "ANDROID_TZDATA_ROOT",
    "ANDROID_STORAGE",
    "ANDROID_ASSETS",
    "BOOTCLASSPATH",
    "DEX2OATBOOTCLASSPATH",
    "SYSTEMSERVERCLASSPATH",
)


def sanitize_host_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Strip Termux loader shims (LD_PRELOAD, etc.) before invoking chroot-distro."""
    env = dict(os.environ if base_env is None else base_env)
    env.pop("LD_PRELOAD", None)
    env.pop("LD_LIBRARY_PATH", None)
    return env


def default_guest_env_flags(user_envs: list[str]) -> list[str]:
    """Return safe Linux defaults for TERM, PATH, and LANG when not set by the user."""
    existing_keys = {e.split("=", 1)[0] for e in user_envs if "=" in e}
    extra: list[str] = []

    host_term = os.environ.get("TERM", "")
    if "TERM" not in existing_keys:
        safe_term = host_term if host_term in ("xterm", "xterm-256color", "screen", "screen-256color", "vt100") else "xterm-256color"
        extra.append(f"TERM={safe_term}")

    if "LANG" not in existing_keys:
        extra.append("LANG=C.UTF-8")

    if "PATH" not in existing_keys:
        extra.append(f"PATH={DEFAULT_LINUX_PATH}")

    return extra


def resolve_exec_command_for_container(container_name: str, cmd_args: list[str]) -> tuple[list[str], str | None]:
    """Auto-fix common Linux-vs-Alpine exec pitfalls (e.g. `bash` requested when only `sh` exists).

    Returns (resolved_cmd_args, optional_notice_message).
    """
    if not cmd_args:
        return cmd_args, None

    auto_fallback = os.environ.get("CDOCKER_AUTO_SH_FALLBACK", "1").lower() not in ("0", "false", "no")
    if not auto_fallback:
        return cmd_args, None

    first = cmd_args[0]
    if first in ("bash", "/bin/bash", "/usr/bin/bash"):
        rootfs = get_chroot_distro_root() / "containers" / container_name / "rootfs"
        if rootfs.is_dir():
            has_bash = os.path.lexists(rootfs / "bin" / "bash") or os.path.lexists(rootfs / "usr" / "bin" / "bash")
            has_sh = os.path.lexists(rootfs / "bin" / "sh")
            if not has_bash and has_sh:
                return ["/bin/sh", *cmd_args[1:]], (
                    f"cdocker: notice: '{first}' not found in '{container_name}' (e.g. Alpine); falling back to /bin/sh."
                )

    return cmd_args, None


def refresh_holder_mtime(container_name: str) -> None:
    """Work around Android GKI procfs dentry eviction drifting /proc/<pid> st_mtime.

    chroot-distro validates namespace holders by comparing /proc/<pid>.st_mtime
    against line 2 of data/<name>/holder.pid. On Android GKI kernels, procfs
    re-instantiates evicted /proc/<pid> inodes with current_time, causing valid
    holders to fail the 0.1s drift check on subsequent `exec`/`attach` calls.
    If the recorded holder PID is still alive and its cmdline belongs to
    chroot-distro for *container_name*, refresh line 2 to its current st_mtime.
    """
    holder_file = get_chroot_distro_root() / "data" / container_name / "holder.pid"
    if not holder_file.is_file():
        return
    try:
        lines = holder_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    if len(lines) < 2:
        return
    pid_str = lines[0].strip()
    if not pid_str.isdigit():
        return
    sh_fix = (
        f"hf={shlex.quote(str(holder_file))}; "
        f"pid={pid_str}; "
        f"cname={shlex.quote(container_name)}; "
        'if [ -f "$hf" ] && [ -r "/proc/$pid/cmdline" ]; then '
        '  cmd=$(tr "\\0" " " < "/proc/$pid/cmdline" 2>/dev/null || true); '
        '  case "$cmd" in '
        '    *chroot-distro*"$cname"*) printf "%s\\n\\ncustom\\n" "$pid" > "$hf" ;; '
        '  esac; '
        "fi"
    )
    subprocess.run(
        ["su", "-c", sh_fix],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
