"""Image & registry commands: images, pull, push, tag, rmi, search, history, save, load, login, logout."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Sequence

from ..backend import ChrootDistroBackend
from ..state import StateStore, get_chroot_distro_root, make_id, now_iso


def handle_images(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker images", add_help=True)
    parser.add_argument("-a", "--all", action="store_true")
    parser.add_argument("--digests", action="store_true")
    parser.add_argument("-f", "--filter", action="append", default=[])
    parser.add_argument("--format", default=None)
    parser.add_argument("--no-trunc", action="store_true")
    parser.add_argument("-q", "--quiet", action="store_true")
    parser.add_argument("repository", nargs="?")
    ns = parser.parse_args(list(args))

    imgs = state.get_images()
    manifests_dir = get_chroot_distro_root() / "cache" / "oci_manifests"
    if manifests_dir.is_dir():
        for p in manifests_dir.glob("*.json"):
            ref = p.stem.replace("_", ":", 1) if "_" in p.stem else p.stem
            if ref not in imgs:
                imgs[ref] = {"Id": make_id(ref)[:12], "SourceRef": ref, "Created": now_iso()}

    rows = []
    for ref, info in sorted(imgs.items()):
        if ns.repository and not ref.startswith(ns.repository):
            continue
        repo, _, tag = ref.partition(":")
        rows.append({"Repository": repo, "Tag": tag or "latest", "ID": info.get("Id", "")[:12], "Created": info.get("Created", "-")})

    if ns.quiet:
        for r in rows:
            print(r["ID"])
        return 0
    if ns.format == "json":
        print(json.dumps(rows, indent=2))
        return 0
    print(f"{'REPOSITORY':<30} {'TAG':<14} {'IMAGE ID':<14} {'CREATED'}")
    for r in rows:
        print(f"{r['Repository']:<30} {r['Tag']:<14} {r['ID']:<14} {r['Created']}")
    return 0


def handle_pull(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker pull", add_help=True)
    parser.add_argument("-a", "--all-tags", action="store_true")
    parser.add_argument("--platform", default=None)
    parser.add_argument("-q", "--quiet", action="store_true")
    parser.add_argument("image")
    ns = parser.parse_args(list(args))

    staging = f"cdocker-pull-{make_id(ns.image)[:8]}"
    cmd = ["install", "-n", staging]
    if ns.platform:
        cmd.extend(["-a", ns.platform])
    if ns.quiet:
        cmd.append("-q")
    cmd.append(ns.image)

    env_overrides: dict[str, str] = {}
    auth = state.get_auth()
    if auth and "CD_DOCKER_AUTH" not in os.environ:
        env_overrides["CD_DOCKER_AUTH"] = auth

    res = backend.run(cmd, env_overrides=env_overrides)
    if res.returncode == 0:
        state.save_image_tag(ns.image, {"Id": make_id(ns.image)[:12], "SourceRef": ns.image, "Created": now_iso()})
        backend.run(["remove", "-q", staging])
    return res.returncode


def handle_push(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker push", add_help=True)
    parser.add_argument("-a", "--all-tags", action="store_true")
    parser.add_argument("--platform", default=None)
    parser.add_argument("-q", "--quiet", action="store_true")
    parser.add_argument("image")
    ns = parser.parse_args(list(args))

    cmd = ["push"]
    if ns.platform:
        cmd.extend(["-a", ns.platform])
    if ns.quiet:
        cmd.append("-q")
    cmd.append(ns.image)

    env_overrides: dict[str, str] = {}
    auth = state.get_auth()
    if auth and "CD_DOCKER_AUTH" not in os.environ:
        env_overrides["CD_DOCKER_AUTH"] = auth
    return backend.run(cmd, env_overrides=env_overrides).returncode


def handle_tag(args: Sequence[str], state: StateStore) -> int:
    parser = argparse.ArgumentParser(prog="cdocker tag", add_help=True)
    parser.add_argument("source")
    parser.add_argument("target")
    ns = parser.parse_args(list(args))
    resolved = state.resolve_image_ref(ns.source)
    state.save_image_tag(ns.target, {"Id": make_id(ns.target)[:12], "SourceRef": resolved, "Created": now_iso()})
    return 0


def handle_rmi(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker rmi", add_help=True)
    parser.add_argument("-f", "--force", action="store_true")
    parser.add_argument("--no-prune", action="store_true")
    parser.add_argument("images", nargs="+")
    ns = parser.parse_args(list(args))
    for img in ns.images:
        state.remove_image_tag(img)
        print(f"Untagged: {img}")
    return 0


def handle_search(args: Sequence[str], backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker search", add_help=True)
    parser.add_argument("-f", "--filter", action="append", default=[])
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--no-trunc", action="store_true")
    parser.add_argument("--format", default=None)
    parser.add_argument("term")
    ns = parser.parse_args(list(args))
    return backend.run(["search", "--limit", str(ns.limit), ns.term]).returncode


def handle_history(args: Sequence[str], state: StateStore) -> int:
    parser = argparse.ArgumentParser(prog="cdocker history", add_help=True)
    parser.add_argument("-H", "--human", action="store_true", default=True)
    parser.add_argument("--no-trunc", action="store_true")
    parser.add_argument("-q", "--quiet", action="store_true")
    parser.add_argument("--format", default=None)
    parser.add_argument("image")
    ns = parser.parse_args(list(args))
    info = state.get_images().get(ns.image, {"Id": "<missing>", "Created": "-"})
    print(f"{'IMAGE':<14} {'CREATED':<22} {'CREATED BY'}")
    print(f"{info.get('Id', '<missing>'):<14} {info.get('Created', '-'):<22} chroot-distro OCI image")
    return 0


def handle_save(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker save", add_help=True)
    parser.add_argument("-o", "--output", required=True)
    parser.add_argument("images", nargs="+")
    ns = parser.parse_args(list(args))
    ref = ns.images[0]
    dockerfile = f"FROM {ref}\n"
    return backend.run(["build", "-f", "-", "-o", ns.output, "."], stdin_data=dockerfile).returncode


def handle_load(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker load", add_help=True)
    parser.add_argument("-i", "--input", required=True)
    parser.add_argument("-q", "--quiet", action="store_true")
    ns = parser.parse_args(list(args))
    name = Path(ns.input).stem.split(".")[0]
    cmd = ["install", "-n", name]
    if ns.quiet:
        cmd.append("-q")
    cmd.append(ns.input)
    res = backend.run(cmd)
    if res.returncode == 0:
        state.save_image_tag(f"{name}:latest", {"Id": make_id(name)[:12], "SourceRef": ns.input, "Created": now_iso()})
        print(f"Loaded image: {name}:latest")
    return res.returncode


def handle_login(args: Sequence[str], state: StateStore) -> int:
    parser = argparse.ArgumentParser(prog="cdocker login", add_help=True)
    parser.add_argument("-u", "--username", required=True)
    parser.add_argument("-p", "--password", default=None)
    parser.add_argument("--password-stdin", action="store_true")
    parser.add_argument("server", nargs="?", default="docker.io")
    ns = parser.parse_args(list(args))
    pw = ns.password
    if ns.password_stdin:
        pw = sys.stdin.read().strip()
    if pw is None:
        print("Error: --password or --password-stdin is required", file=sys.stderr)
        return 1
    state.save_auth(ns.server, f"{ns.username}:{pw}")
    print("Login Succeeded")
    return 0


def handle_logout(args: Sequence[str], state: StateStore) -> int:
    parser = argparse.ArgumentParser(prog="cdocker logout", add_help=True)
    parser.add_argument("server", nargs="?", default="docker.io")
    ns = parser.parse_args(list(args))
    state.remove_auth(ns.server)
    print(f"Removing login credentials for {ns.server}")
    return 0
