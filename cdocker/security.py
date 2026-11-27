"""Android / Termux root security guardrails for cdocker."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

from .state import StateStore

# Host paths that MUST NEVER be bind-mounted into a container on rooted Android.
FORBIDDEN_EXACT_PATHS: frozenset[str] = frozenset(
    {
        "/",
        "/data",
        "/data/data",
        "/data/user",
        "/data/user_de",
        "/storage",
        "/mnt",
        "/mnt/runtime",
    }
)

FORBIDDEN_PREFIXES: tuple[str, ...] = (
    "/system",
    "/system_ext",
    "/vendor",
    "/product",
    "/odm",
    "/apex",
    "/boot",
    "/recovery",
    "/firmware",
    "/persist",
    "/efs",
    "/metadata",
    "/linkerconfig",
    "/debug_ramdisk",
    "/sbin",
    "/acct",
    "/config",
    "/dev",
    "/proc",
    "/sys",
    "/mnt/vendor",
    "/mnt/product",
    "/data/adb",
    "/data/anr",
    "/data/app",
    "/data/backup",
    "/data/cache",
    "/data/dalvik-cache",
    "/data/drm",
    "/data/gsi",
    "/data/local",
    "/data/misc",
    "/data/misc_ce",
    "/data/misc_de",
    "/data/ota",
    "/data/ota_package",
    "/data/property",
    "/data/rollback",
    "/data/system",
    "/data/system_ce",
    "/data/system_de",
    "/data/tombstones",
    "/data/unencrypted",
    "/data/vendor",
    "/data/vendor_ce",
    "/data/vendor_de",
    "/sdcard/Android/data",
    "/sdcard/Android/obb",
    "/storage/emulated/0/Android/data",
    "/storage/emulated/0/Android/obb",
)

# Default Android paths that chroot-distro auto-binds unless overridden.
ANDROID_SHIELD_TARGETS: tuple[str, ...] = (
    "/data",
    "/system",
    "/system_ext",
    "/vendor",
    "/product",
    "/odm",
    "/apex",
    "/storage",
    "/sdcard",
    "/mnt/sdcard",
    "/linkerconfig",
    "/dev/binderfs",
)


class SecurityError(ValueError):
    """Raised when a requested bind, mount, or flag violates Android root safety policy."""


def _is_termux_app_data_path(resolved: str) -> bool:
    """Return True if *resolved* is inside Termux's own files directory."""
    allowed_termux = (
        "/data/data/com.termux/files",
        "/data/user/0/com.termux/files",
    )
    return any(resolved == p or resolved.startswith(p + "/") for p in allowed_termux)


def validate_host_bind_source(raw_src: str, *, allow_unsafe: bool | None = None) -> str:
    """Validate that a host bind mount source is safe on rooted Android.

    Returns the canonicalized absolute path, or raises SecurityError.
    """
    if allow_unsafe is None:
        allow_unsafe = os.environ.get("CDOCKER_ALLOW_UNSAFE_HOST_PATHS", "").lower() in ("1", "true", "yes")

    expanded = os.path.expanduser(raw_src)
    resolved = os.path.realpath(os.path.abspath(expanded))

    if allow_unsafe:
        return resolved

    if resolved in FORBIDDEN_EXACT_PATHS:
        raise SecurityError(
            f"Refusing to bind sensitive host root '{raw_src}' ({resolved}). "
            "Bind a specific project directory or named volume instead "
            "(override only with CDOCKER_ALLOW_UNSAFE_HOST_PATHS=1)."
        )

    # Protect other Android apps' private data under /data/data/<pkg> and /data/user/<n>/<pkg>
    if (resolved.startswith("/data/data/") or resolved.startswith("/data/user/")) and not _is_termux_app_data_path(resolved):
        raise SecurityError(
            f"Refusing to bind non-Termux Android app data '{raw_src}' ({resolved}). "
            "Only paths inside Termux files or safe shared storage are allowed."
        )

    for prefix in FORBIDDEN_PREFIXES:
        if resolved == prefix or resolved.startswith(prefix + "/"):
            raise SecurityError(
                f"Refusing to bind protected Android/kernel system path '{raw_src}' ({resolved}). "
                "This guardrail protects your rooted Android OS from accidental modification "
                "(override only with CDOCKER_ALLOW_UNSAFE_HOST_PATHS=1)."
            )

    return resolved


def validate_guest_bind_dest(dest: str) -> str:
    """Normalize and reject dangerous guest mount targets (/proc, /sys, /dev, /)."""
    norm = "/" + dest.strip("/")
    if norm in ("/", "/proc", "/sys", "/dev") or norm.startswith(("/proc/", "/sys/")):
        raise SecurityError(f"Refusing to override critical container mount target '{dest}'.")
    return norm


def validate_privileged_allowed(*, privileged: bool) -> None:
    """Block --privileged by default on rooted Android unless explicitly opted in."""
    if not privileged:
        return
    if os.environ.get("CDOCKER_ALLOW_PRIVILEGED", "").lower() not in ("1", "true", "yes"):
        raise SecurityError(
            "Refusing '--privileged' on rooted Android by default to protect host OS integrity. "
            "Use standard namespace isolation, or set CDOCKER_ALLOW_PRIVILEGED=1 if you accept the risk."
        )


def ensure_empty_ro_dir(state: StateStore) -> Path:
    """Ensure the read-only empty placeholder directory exists for Android shield binds."""
    d = state.root / "empty_ro"
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o555)
    except OSError:
        pass
    return d


def build_shielded_binds(
    state: StateStore,
    container_name: str,
    user_binds: Iterable[str],
) -> list[str]:
    """Combine Android empty-ro shield binds with user binds without duplicate destinations.

    Every default Android system/storage path that chroot-distro would auto-mount
    is overridden with an empty read-only directory (or a clean per-container empty
    directory if a user binds a subpath under it), preventing host OS leakage while
    allowing user volumes and project bind mounts to work normally.
    """
    empty_ro = str(ensure_empty_ro_dir(state))

    # Parse user binds by normalized guest destination.
    parsed_user: list[tuple[str, str, str]] = []
    user_dests: set[str] = set()
    for spec in user_binds:
        parts = spec.split(":", 2)
        src = parts[0]
        dst = "/" + (parts[1] if len(parts) >= 2 else parts[0]).strip("/")
        opts = parts[2] if len(parts) == 3 else ""
        parsed_user.append((src, dst, opts))
        user_dests.add(dst)

    # Build deduplicated ordered bind list: shields first, then user binds.
    bind_map: dict[str, str] = {}
    for target in ANDROID_SHIELD_TARGETS:
        if target in user_dests:
            # User explicitly mounts this exact destination; no shield needed here
            # because the user's bind itself strips chroot-distro's default mount.
            continue
        has_child_user_bind = any(ud.startswith(target + "/") for ud in user_dests)
        if has_child_user_bind:
            # Use a writable empty per-container dir so child mountpoints can be created
            # without exposing Android's real host directory.
            sandbox_parent = state.root / "sandboxes" / container_name / target.lstrip("/")
            sandbox_parent.mkdir(parents=True, exist_ok=True)
            bind_map[target] = f"{sandbox_parent}:{target}"
        else:
            bind_map[target] = f"{empty_ro}:{target}:ro"

    for src, dst, opts in parsed_user:
        bind_map[dst] = f"{src}:{dst}" + (f":{opts}" if opts else "")

    return list(bind_map.values())
