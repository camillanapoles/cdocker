"""Build & Buildx plugin commands: build, buildx {build, ls, inspect, prune, version}."""

from __future__ import annotations

import argparse
import os
import sys
from typing import Sequence

from ..backend import ChrootDistroBackend
from ..state import StateStore, make_id, now_iso


def _add_build_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("-f", "--file", default=None)
    p.add_argument("-t", "--tag", action="append", default=[])
    p.add_argument("--build-arg", action="append", default=[])
    p.add_argument("--build-context", action="append", default=[])
    p.add_argument("--platform", action="append", default=[])
    p.add_argument("--target", default=None)
    p.add_argument("-o", "--output", action="append", default=[])
    p.add_argument("--no-cache", action="store_true")
    p.add_argument("--cache-from", action="append", default=[])
    p.add_argument("--cache-to", action="append", default=[])
    p.add_argument("--secret", action="append", default=[])
    p.add_argument("--ssh", action="append", default=[])
    p.add_argument("--progress", default="auto", choices=["auto", "plain", "tty", "rawjson"])
    p.add_argument("--pull", action="store_true")
    p.add_argument("--load", action="store_true")
    p.add_argument("--push", action="store_true")
    p.add_argument("--label", action="append", default=[])
    p.add_argument("--network", default=None)
    p.add_argument("--install-as", default=None)
    p.add_argument("-q", "--quiet", action="store_true")
    p.add_argument("context", nargs="?", default=".")


def handle_build(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker build", add_help=True)
    _add_build_flags(parser)
    ns = parser.parse_args(list(args))

    cmd = ["build"]
    if ns.file:
        cmd.extend(["-f", ns.file])
    for t in ns.tag:
        cmd.extend(["-t", t])
    for ba in ns.build_arg:
        cmd.extend(["--build-arg", ba])
    for bc in ns.build_context:
        cmd.extend(["--build-context", bc])
    for pl in ns.platform:
        cmd.extend(["--platform", pl])
    if ns.target:
        cmd.extend(["--target", ns.target])
    for out in ns.output:
        cmd.extend(["-o", out])
    if ns.no_cache:
        cmd.append("--no-cache")
    for cf in ns.cache_from:
        cmd.extend(["--cache-from", cf])
    for ct in ns.cache_to:
        cmd.extend(["--cache-to", ct])
    for sec in ns.secret:
        cmd.extend(["--secret", sec])
    for ssh in ns.ssh:
        cmd.extend(["--ssh", ssh])
    if ns.progress:
        cmd.extend(["--progress", ns.progress])
    if ns.install_as:
        cmd.extend(["--install-as", ns.install_as])
    if ns.quiet:
        cmd.append("-q")
    cmd.append(ns.context)

    env_overrides: dict[str, str] = {}
    if (
        "CD_USE_ISOLATION" not in os.environ
        and os.environ.get("CDOCKER_BUILD_UNISOLATED", "").lower() not in ("1", "true", "yes")
    ):
        env_overrides["CD_USE_ISOLATION"] = "1"
    if "CD_DOWNLOAD_WORKERS" not in os.environ:
        env_overrides["CD_DOWNLOAD_WORKERS"] = str(min(8, max(4, os.cpu_count() or 4)))

    res = backend.run(cmd, env_overrides=env_overrides)
    if res.returncode == 0:
        for t in ns.tag or ["latest"]:
            state.save_image_tag(
                t,
                {
                    "Id": make_id(t)[:12],
                    "SourceRef": t,
                    "Created": now_iso(),
                    "Platform": ns.platform[0] if ns.platform else "",
                    "Target": ns.target or "",
                    "Dockerfile": ns.file or "Dockerfile",
                },
            )
            if ns.push:
                backend.run(["push", t])
    return res.returncode


def handle_buildx(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    if not args or args[0] in ("-h", "--help"):
        print("Usage: cdocker buildx COMMAND\n\nCommands:\n  build    Start a build\n  ls       List builder instances\n  inspect  Inspect current builder\n  prune    Remove build cache\n  version  Show buildx version")
        return 0
    subcmd = args[0]
    rest = args[1:]
    if subcmd == "build":
        return handle_build(rest, state, backend)
    if subcmd == "ls":
        print("NAME/NODE      DRIVER/ENDPOINT   STATUS    PLATFORMS")
        print("default *      chroot-distro     running   linux/arm64, linux/amd64")
        return 0
    if subcmd == "inspect":
        print("Name:   default\nDriver: chroot-distro\nStatus: running\nPlatforms: linux/arm64, linux/amd64")
        return 0
    if subcmd == "prune":
        return backend.run(["clear-cache", "--build-cache"]).returncode
    if subcmd == "version":
        print("cdocker-buildx v0.1.0 (chroot-distro 3.3.0 build_engine)")
        return 0
    print(f"cdocker buildx: unknown subcommand '{subcmd}'", file=sys.stderr)
    return 1
