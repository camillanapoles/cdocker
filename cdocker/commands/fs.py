"""Filesystem & snapshot commands: cp, export, import, commit."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import Sequence

from ..backend import ChrootDistroBackend
from ..state import StateStore, get_chroot_distro_root, make_id, now_iso


def handle_cp(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker cp", add_help=True)
    parser.add_argument("-a", "--archive", action="store_true")
    parser.add_argument("-L", "--follow-link", action="store_true")
    parser.add_argument("-q", "--quiet", action="store_true")
    parser.add_argument("src")
    parser.add_argument("dest")
    ns = parser.parse_args(list(args))

    cmd = ["copy", "-r"]
    if ns.quiet:
        cmd.append("-q")
    cmd.extend([ns.src, ns.dest])
    return backend.run(cmd).returncode


def handle_export(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker export", add_help=True)
    parser.add_argument("-o", "--output", default=None)
    parser.add_argument("container")
    ns = parser.parse_args(list(args))

    meta = state.get_container(ns.container)
    name = meta["Name"] if meta else ns.container
    cmd = ["backup", name]
    if ns.output:
        cmd.extend(["--output", ns.output])
    return backend.run(cmd).returncode


def handle_import(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker import", add_help=True)
    parser.add_argument("-c", "--change", action="append", default=[])
    parser.add_argument("-m", "--message", default=None)
    parser.add_argument("--platform", default=None)
    parser.add_argument("file")
    parser.add_argument("repository", nargs="?")
    ns = parser.parse_args(list(args))

    name = (ns.repository or Path(ns.file).stem).replace(":", "-").replace("/", "-")
    cmd = ["install", "-n", name]
    if ns.platform:
        cmd.extend(["-a", ns.platform])
    cmd.append(ns.file)
    res = backend.run(cmd)
    if res.returncode == 0:
        ref = ns.repository or f"{name}:latest"
        state.save_image_tag(ref, {"Id": make_id(ref)[:12], "SourceRef": ns.file, "Created": now_iso()})
    return res.returncode


def handle_commit(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker commit", add_help=True)
    parser.add_argument("-a", "--author", default=None)
    parser.add_argument("-c", "--change", action="append", default=[])
    parser.add_argument("-m", "--message", default=None)
    parser.add_argument("-p", "--pause", action="store_true", default=True)
    parser.add_argument("container")
    parser.add_argument("repository", nargs="?", default="committed:latest")
    ns = parser.parse_args(list(args))

    meta = state.get_container(ns.container)
    name = meta["Name"] if meta else ns.container
    rootfs = get_chroot_distro_root() / "containers" / name / "rootfs"

    dockerfile = f"FROM scratch\nCOPY . /\n"
    for ch in ns.change:
        dockerfile += f"{ch}\n"

    build_args = ["build", "-f", "-", "-t", ns.repository, str(rootfs)]
    res = backend.run(build_args, stdin_data=dockerfile)
    if res.returncode == 0:
        cid = make_id(ns.repository)
        state.save_image_tag(ns.repository, {"Id": cid[:12], "SourceRef": ns.repository, "Created": now_iso()})
        print(f"sha256:{cid}")
    return res.returncode
