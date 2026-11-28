"""Docker container lifecycle commands: run, create, start, stop, restart, kill, rm, exec, attach, wait, rename, pause, unpause, update."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Sequence

from ..backend import ChrootDistroBackend
from ..compat import default_guest_env_flags, refresh_holder_mtime, resolve_exec_command_for_container
from ..port_forward import is_host_port_in_use, start_port_forwarders, stop_port_forwarders
from ..security import (
    SecurityError,
    build_shielded_binds,
    validate_guest_bind_dest,
    validate_host_bind_source,
    validate_privileged_allowed,
)
from ..state import StateStore, make_id, now_iso
from ..yaml_lite import load_dotenv
from .network import sync_container_hosts


def _sanitize_name(raw: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_.-]", "-", raw.replace("/", "-").replace(":", "-")).strip("-")
    if not clean or not clean[0].isalnum():
        clean = "c" + clean
    return clean


def _parse_port(spec: str) -> dict[str, Any]:
    proto = "tcp"
    if "/" in spec:
        spec, proto = spec.rsplit("/", 1)
    parts = spec.split(":")
    if len(parts) == 1:
        port = int(parts[0])
        return {"HostIp": "0.0.0.0", "HostPort": port, "ContainerPort": port, "Protocol": proto}
    if len(parts) == 2:
        cport = int(parts[1])
        hport = int(parts[0]) if parts[0] else cport
        return {"HostIp": "0.0.0.0", "HostPort": hport, "ContainerPort": cport, "Protocol": proto}
    cport = int(parts[2])
    hport = int(parts[1]) if parts[1] else cport
    return {"HostIp": parts[0] or "0.0.0.0", "HostPort": hport, "ContainerPort": cport, "Protocol": proto}


def _parse_volume_spec(spec: str, state: StateStore, *, dry_run: bool = False) -> tuple[str, dict[str, Any]]:
    parts = spec.split(":")
    if len(parts) == 1:
        dest = validate_guest_bind_dest(parts[0])
        vol_name = make_id("anon")[:12]
        vol = state.create_volume(vol_name)
        bind_arg = f"{vol['Mountpoint']}:{dest}"
        return bind_arg, {"Type": "volume", "Name": vol_name, "Source": vol["Mountpoint"], "Destination": dest, "RW": True}

    src = parts[0]
    dest = validate_guest_bind_dest(parts[1])
    opts = parts[2] if len(parts) > 2 else ""
    rw = "ro" not in opts.split(",")
    is_host_path = src.startswith(("/", ".", "~"))
    if is_host_path:
        src_path = validate_host_bind_source(src)
        if not dry_run and not os.path.exists(src_path):
            # Match Docker semantics: auto-create missing safe host bind directory.
            Path(src_path).mkdir(parents=True, exist_ok=True)
        bind_arg = f"{src_path}:{dest}" + (f":{opts}" if opts else "")
        return bind_arg, {"Type": "bind", "Source": src_path, "Destination": dest, "RW": rw, "Mode": opts}

    vol = state.get_volume(src) or state.create_volume(src)
    bind_arg = f"{vol['Mountpoint']}:{dest}" + (f":{opts}" if opts else "")
    return bind_arg, {"Type": "volume", "Name": src, "Source": vol["Mountpoint"], "Destination": dest, "RW": rw, "Mode": opts}


def _parse_mount_spec(spec: str, state: StateStore, *, dry_run: bool = False) -> tuple[str, dict[str, Any]]:
    kv: dict[str, str] = {}
    for part in spec.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            kv[k.strip()] = v.strip()
        elif part.strip() in ("ro", "readonly"):
            kv["readonly"] = "true"
    mtype = kv.get("type", "volume")
    src = kv.get("source") or kv.get("src") or ""
    dest = validate_guest_bind_dest(kv.get("target") or kv.get("dst") or kv.get("destination") or "")
    ro = "readonly" in kv
    opts = "ro" if ro else ""
    if mtype == "bind":
        src_path = validate_host_bind_source(src)
        if not dry_run and not os.path.exists(src_path):
            Path(src_path).mkdir(parents=True, exist_ok=True)
        bind_arg = f"{src_path}:{dest}" + (f":{opts}" if opts else "")
        return bind_arg, {"Type": "bind", "Source": src_path, "Destination": dest, "RW": not ro, "Mode": opts}
    vol_name = src or make_id("anon")[:12]
    vol = state.get_volume(vol_name) or state.create_volume(vol_name)
    bind_arg = f"{vol['Mountpoint']}:{dest}" + (f":{opts}" if opts else "")
    return bind_arg, {"Type": "volume", "Name": vol_name, "Source": vol["Mountpoint"], "Destination": dest, "RW": not ro, "Mode": opts}


def _add_run_create_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("-d", "--detach", action="store_true")
    p.add_argument("-i", "--interactive", action="store_true")
    p.add_argument("-t", "--tty", action="store_true")
    p.add_argument("--name", default=None)
    p.add_argument("--rm", action="store_true")
    p.add_argument("-p", "--publish", action="append", default=[])
    p.add_argument("-P", "--publish-all", action="store_true")
    p.add_argument("-v", "--volume", action="append", default=[])
    p.add_argument("--mount", action="append", default=[])
    p.add_argument("-e", "--env", action="append", default=[])
    p.add_argument("--env-file", action="append", default=[])
    p.add_argument("-w", "--workdir", default=None)
    p.add_argument("-u", "--user", default=None)
    p.add_argument("--entrypoint", default=None)
    p.add_argument("--hostname", default=None)
    p.add_argument("--network", "--net", default="bridge")
    p.add_argument("--restart", default="no")
    p.add_argument("-l", "--label", action="append", default=[])
    p.add_argument("--label-file", action="append", default=[])
    p.add_argument("--read-only", action="store_true")
    p.add_argument("--privileged", action="store_true")
    p.add_argument("--isolated", action="store_true")
    p.add_argument("--no-new-privs", action="store_true")
    p.add_argument("--cap-add", action="append", default=[])
    p.add_argument("--cap-drop", action="append", default=[])
    p.add_argument("--security-opt", action="append", default=[])
    p.add_argument("--platform", default=None)
    p.add_argument("--pull", default="missing", choices=["always", "missing", "never"])
    p.add_argument("--add-host", action="append", default=[])
    p.add_argument("--cidfile", default=None)
    p.add_argument("-m", "--memory", default=None)
    p.add_argument("--cpus", default=None)
    p.add_argument("--tmpfs", action="append", default=[])
    p.add_argument("--shm-size", default=None)
    p.add_argument("--pids-limit", default=None)
    p.add_argument("--shared-home", action="store_true")
    p.add_argument("--shared-tmp", action="store_true")
    p.add_argument("--shared-display", action="store_true")
    p.add_argument("--init", action="store_true")
    p.add_argument("image")
    p.add_argument("command", nargs=argparse.REMAINDER)


def _create_container(ns: argparse.Namespace, state: StateStore, backend: ChrootDistroBackend) -> tuple[int, dict[str, Any] | None]:
    name = ns.name or _sanitize_name(f"{ns.image}-{make_id(ns.image)[:6]}")
    resolved_image = state.resolve_image_ref(ns.image)

    try:
        validate_privileged_allowed(privileged=ns.privileged)
        binds: list[str] = []
        mounts: list[dict[str, Any]] = []
        for vspec in ns.volume:
            b, m = _parse_volume_spec(vspec, state, dry_run=backend.dry_run)
            binds.append(b)
            mounts.append(m)
        for mspec in ns.mount:
            b, m = _parse_mount_spec(mspec, state, dry_run=backend.dry_run)
            binds.append(b)
            mounts.append(m)
    except SecurityError as exc:
        print(f"cdocker: security error: {exc}", file=sys.stderr)
        return 125, None

    port_bindings: list[dict[str, Any]] = []
    for pspec in ns.publish:
        pb = _parse_port(pspec)
        conflict = state.check_port_conflict(pb["HostPort"], exclude_container=name)
        if conflict:
            print(
                f"cdocker: port {pb['HostPort']} is already allocated by container '{conflict}' (host-shared net).",
                file=sys.stderr,
            )
            return 125, None
        if not backend.dry_run and is_host_port_in_use(pb["HostIp"], pb["HostPort"]):
            print(
                f"cdocker: host port {pb['HostIp']}:{pb['HostPort']} is already in use on this device.",
                file=sys.stderr,
            )
            return 125, None
        port_bindings.append(pb)

    if ns.memory or ns.cpus:
        print(
            "cdocker: warning: --memory/--cpus recorded in metadata; chroot-distro does not enforce cgroup limits.",
            file=sys.stderr,
        )

    install_args = ["install", "-n", name]
    if ns.platform:
        install_args.extend(["-a", ns.platform])
    install_args.append(resolved_image)

    env_overrides: dict[str, str] = {}
    auth = state.get_auth()
    if auth and "CD_DOCKER_AUTH" not in os.environ:
        env_overrides["CD_DOCKER_AUTH"] = auth

    if not backend.container_exists(name):
        res = backend.run(install_args, env_overrides=env_overrides)
        if res.returncode != 0:
            return res.returncode, None

    envs: list[str] = []
    for ef in ns.env_file:
        for k, v in load_dotenv(Path(ef)).items():
            envs.append(f"{k}={v}")
    for e in ns.env:
        if "=" in e:
            envs.append(e)
        elif e in os.environ:
            envs.append(f"{e}={os.environ[e]}")

    labels = dict(item.split("=", 1) for item in ns.label if "=" in item)
    cid = make_id(name)
    if ns.cidfile:
        Path(ns.cidfile).write_text(cid, encoding="utf-8")

    cmd_args = [a for a in ns.command if a != "--"] if ns.command else []

    # Default security posture on rooted Android:
    # - No user binds & not --privileged -> full `--isolated` (zero host paths mounted).
    # - Has user binds -> CD_USE_NS=1 + empty-ro Android system shield binds.
    has_host_sharing = bool(binds or ns.shared_home or ns.shared_tmp or ns.shared_display)
    effective_isolated = ns.isolated or (not has_host_sharing and not ns.privileged)

    no_new_privs = ns.no_new_privs or any(
        opt.strip().lower() in ("no-new-privileges", "no-new-privileges:true", "no-new-privileges=true")
        for opt in ns.security_opt
    )

    meta: dict[str, Any] = {
        "Id": cid,
        "Name": name,
        "Image": ns.image,
        "ResolvedImage": resolved_image,
        "Created": now_iso(),
        "State": {
            "Status": "created",
            "Running": False,
            "Paused": False,
            "Pid": 0,
            "ExitCode": 0,
            "StartedAt": "",
            "FinishedAt": "",
            "PortForwardPids": [],
        },
        "Config": {
            "Hostname": ns.hostname or name,
            "User": ns.user or "",
            "Env": envs,
            "Cmd": cmd_args,
            "Entrypoint": [ns.entrypoint] if ns.entrypoint else [],
            "WorkingDir": ns.workdir or "",
            "Labels": labels,
        },
        "HostConfig": {
            "Binds": binds,
            "PortBindings": port_bindings,
            "NetworkMode": ns.network,
            "RestartPolicy": {"Name": ns.restart},
            "AutoRemove": ns.rm,
            "Privileged": ns.privileged,
            "Isolated": effective_isolated,
            "NoNewPrivs": no_new_privs,
            "ReadonlyRootfs": ns.read_only,
            "ExtraHosts": ns.add_host,
            "SharedHome": ns.shared_home,
            "SharedTmp": ns.shared_tmp,
            "SharedDisplay": ns.shared_display,
            "Memory": ns.memory,
            "Cpus": ns.cpus,
            "Tmpfs": list(ns.tmpfs),
            "ShmSize": ns.shm_size,
            "PidsLimit": ns.pids_limit,
        },
        "Mounts": mounts,
    }

    state.save_container(name, meta)
    state.attach_to_network(ns.network, name, aliases=[name])
    if not backend.dry_run:
        sync_container_hosts(state, name, ns.add_host)
    state.record_event("container", "create", cid, {"name": name, "image": ns.image})
    return 0, meta


def _build_exec_flags(meta: dict[str, Any], state: StateStore) -> tuple[list[str], dict[str, str]]:
    cfg = meta["Config"]
    hc = meta["HostConfig"]
    flags: list[str] = []
    env_overrides: dict[str, str] = {}

    if cfg.get("User"):
        flags.extend(["-u", cfg["User"]])
    if cfg.get("WorkingDir"):
        flags.extend(["-w", cfg["WorkingDir"]])

    user_envs = list(cfg.get("Env", []))
    for e in user_envs + default_guest_env_flags(user_envs):
        flags.extend(["-e", e])

    if hc.get("Isolated"):
        flags.append("--isolated")
    else:
        user_binds = list(hc.get("Binds", []))
        if not hc.get("Privileged"):
            env_overrides["CD_USE_NS"] = "1"
            effective_binds = build_shielded_binds(state, meta["Name"], user_binds)
        else:
            effective_binds = user_binds
        for b in effective_binds:
            flags.extend(["-b", b])
        if hc.get("SharedHome"):
            flags.append("--shared-home")
        if hc.get("SharedTmp"):
            flags.append("--shared-tmp")
        if hc.get("SharedDisplay"):
            flags.append("--shared-display")

    if hc.get("NoNewPrivs"):
        flags.append("--no-new-privs")
    if cfg.get("Entrypoint"):
        env_overrides["CD_ENTRYPOINT"] = cfg["Entrypoint"][0]
    return flags, env_overrides


def _start_container(
    meta: dict[str, Any],
    state: StateStore,
    backend: ChrootDistroBackend,
    *,
    detach: bool,
    interactive: bool = False,
) -> int:
    name = meta["Name"]
    for m in meta.get("Mounts", []):
        if m.get("Type") == "volume" and m.get("Name"):
            state.get_volume(m["Name"])
    port_bindings = meta.get("HostConfig", {}).get("PortBindings", [])
    for pb in port_bindings:
        conflict = state.check_port_conflict(pb["HostPort"], exclude_container=name)
        if conflict:
            print(f"cdocker: port {pb['HostPort']} is already in use by '{conflict}'.", file=sys.stderr)
            return 125

    flags, env_overrides = _build_exec_flags(meta, state)
    cmd_args = meta["Config"].get("Cmd", [])
    has_ep = bool(meta["Config"].get("Entrypoint"))

    if interactive and not cmd_args and not has_ep:
        subcmd = ["login", *flags, name]
    else:
        subcmd = ["run"]
        if detach:
            subcmd.append("-d")
        subcmd.extend(flags)
        subcmd.append(name)
        if cmd_args:
            subcmd.append("--")
            subcmd.extend(cmd_args)

    fwd_pids = start_port_forwarders(state.root, name, port_bindings, dry_run=backend.dry_run)

    meta["State"]["Running"] = True
    meta["State"]["Status"] = "running"
    meta["State"]["StartedAt"] = now_iso()
    meta["State"]["PortForwardPids"] = fwd_pids
    state.save_container(name, meta)
    state.record_event("container", "start", meta["Id"], {"name": name})

    res = backend.run(subcmd, env_overrides=env_overrides)
    if detach:
        if res.returncode == 0:
            print(meta["Id"])
        else:
            stop_port_forwarders(state.root, name, fwd_pids)
            meta["State"]["Running"] = False
            meta["State"]["Status"] = "exited"
            meta["State"]["ExitCode"] = res.returncode
            meta["State"]["PortForwardPids"] = []
            state.save_container(name, meta)
        return res.returncode

    stop_port_forwarders(state.root, name, fwd_pids)
    meta["State"]["Running"] = False
    meta["State"]["Status"] = "exited"
    meta["State"]["ExitCode"] = res.returncode
    meta["State"]["FinishedAt"] = now_iso()
    meta["State"]["PortForwardPids"] = []
    state.save_container(name, meta)
    state.record_event("container", "die", meta["Id"], {"name": name, "exitCode": str(res.returncode)})

    if meta["HostConfig"].get("AutoRemove"):
        backend.run(["remove", name])
        shutil.rmtree(state.root / "sandboxes" / name, ignore_errors=True)
        state.detach_from_all_networks(name)
        state.delete_container(name)
    return res.returncode


def handle_run(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker run", add_help=True)
    _add_run_create_flags(parser)
    ns = parser.parse_args(list(args))
    rc, meta = _create_container(ns, state, backend)
    if rc != 0 or not meta:
        return rc
    return _start_container(meta, state, backend, detach=ns.detach, interactive=ns.interactive or ns.tty)


def handle_create(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker create", add_help=True)
    _add_run_create_flags(parser)
    ns = parser.parse_args(list(args))
    rc, meta = _create_container(ns, state, backend)
    if rc == 0 and meta:
        print(meta["Id"])
    return rc


def handle_start(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker start", add_help=True)
    parser.add_argument("-a", "--attach", action="store_true")
    parser.add_argument("-i", "--interactive", action="store_true")
    parser.add_argument("containers", nargs="+")
    ns = parser.parse_args(list(args))
    rc = 0
    for c in ns.containers:
        meta = state.get_container(c)
        if not meta:
            print(f"Error response from daemon: No such container: {c}", file=sys.stderr)
            rc = 1
            continue
        rc = _start_container(meta, state, backend, detach=not ns.attach, interactive=ns.interactive)
    return rc


def handle_stop(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker stop", add_help=True)
    parser.add_argument("-t", "--time", type=int, default=10)
    parser.add_argument("containers", nargs="+")
    ns = parser.parse_args(list(args))
    rc = 0
    for c in ns.containers:
        meta = state.get_container(c)
        name = meta["Name"] if meta else c
        stop_port_forwarders(state.root, name, (meta or {}).get("State", {}).get("PortForwardPids"))
        res = backend.run(["unmount", name])
        if res.returncode != 0:
            res = backend.run(["kill", name])
        if meta:
            meta["State"]["Running"] = False
            meta["State"]["Status"] = "exited"
            meta["State"]["FinishedAt"] = now_iso()
            meta["State"]["PortForwardPids"] = []
            state.save_container(name, meta)
            state.record_event("container", "stop", meta["Id"], {"name": name})
        if res.returncode == 0:
            print(c)
        else:
            rc = res.returncode
    return rc


def handle_restart(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker restart", add_help=True)
    parser.add_argument("-t", "--time", type=int, default=10)
    parser.add_argument("containers", nargs="+")
    ns = parser.parse_args(list(args))
    for c in ns.containers:
        handle_stop([c], state, backend)
        meta = state.get_container(c)
        if meta:
            _start_container(meta, state, backend, detach=True)
        print(c)
    return 0


def handle_kill(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker kill", add_help=True)
    parser.add_argument("-s", "--signal", default="KILL")
    parser.add_argument("containers", nargs="+")
    ns = parser.parse_args(list(args))
    rc = 0
    for c in ns.containers:
        meta = state.get_container(c)
        name = meta["Name"] if meta else c
        stop_port_forwarders(state.root, name, (meta or {}).get("State", {}).get("PortForwardPids"))
        res = backend.run(["kill", name])
        if meta:
            meta["State"]["Running"] = False
            meta["State"]["Status"] = "exited"
            meta["State"]["FinishedAt"] = now_iso()
            meta["State"]["PortForwardPids"] = []
            state.save_container(name, meta)
            state.record_event("container", "kill", meta["Id"], {"name": name, "signal": ns.signal})
        if res.returncode == 0:
            print(c)
        else:
            rc = res.returncode
    return rc


def handle_rm(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker rm", add_help=True)
    parser.add_argument("-f", "--force", action="store_true")
    parser.add_argument("-v", "--volumes", action="store_true")
    parser.add_argument("-l", "--link", action="store_true")
    parser.add_argument("containers", nargs="+")
    ns = parser.parse_args(list(args))
    rc = 0
    for c in ns.containers:
        meta = state.get_container(c)
        name = meta["Name"] if meta else c
        stop_port_forwarders(state.root, name, (meta or {}).get("State", {}).get("PortForwardPids"))
        if ns.force:
            backend.run(["kill", name])
        res = backend.run(["remove", name])
        if res.returncode == 0 or backend.dry_run:
            if ns.volumes and meta:
                for m in meta.get("Mounts", []):
                    if m.get("Type") == "volume" and m.get("Name"):
                        state.remove_volume(m["Name"])
            shutil.rmtree(state.root / "sandboxes" / name, ignore_errors=True)
            state.detach_from_all_networks(name)
            state.delete_container(name)
            if meta:
                state.record_event("container", "destroy", meta["Id"], {"name": name})
            print(c)
        else:
            rc = res.returncode
    return rc


def handle_exec(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker exec", add_help=True)
    parser.add_argument("-d", "--detach", action="store_true")
    parser.add_argument("-i", "--interactive", action="store_true")
    parser.add_argument("-t", "--tty", action="store_true")
    parser.add_argument("-u", "--user", default=None)
    parser.add_argument("-w", "--workdir", default=None)
    parser.add_argument("-e", "--env", action="append", default=[])
    parser.add_argument("--env-file", action="append", default=[])
    parser.add_argument("--privileged", action="store_true")
    parser.add_argument("container")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    ns = parser.parse_args(list(args))

    meta = state.get_container(ns.container)
    name = meta["Name"] if meta else ns.container
    cmd_args = [a for a in ns.command if a != "--"]

    if not backend.dry_run:
        cmd_args, notice = resolve_exec_command_for_container(name, cmd_args)
        if notice:
            print(notice, file=sys.stderr)

    flags: list[str] = []
    if ns.user:
        flags.extend(["-u", ns.user])
    if ns.workdir:
        flags.extend(["-w", ns.workdir])
    exec_envs: list[str] = []
    for ef in ns.env_file:
        for k, v in load_dotenv(Path(ef)).items():
            exec_envs.append(f"{k}={v}")
    for e in ns.env:
        exec_envs.append(e)
    for e in exec_envs + default_guest_env_flags(exec_envs):
        flags.extend(["-e", e])

    env_overrides: dict[str, str] = {}
    if meta:
        hc = meta.get("HostConfig", {})
        if hc.get("Isolated"):
            flags.append("--isolated")
        elif not hc.get("Privileged"):
            env_overrides["CD_USE_NS"] = "1"

    if not backend.dry_run:
        refresh_holder_mtime(name)

    subcmd = ["login", *flags, name]
    if cmd_args:
        subcmd.append("--")
        subcmd.extend(cmd_args)
    return backend.run(subcmd, env_overrides=env_overrides).returncode


def handle_rename(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker rename", add_help=True)
    parser.add_argument("old_name")
    parser.add_argument("new_name")
    ns = parser.parse_args(list(args))
    res = backend.run(["rename", ns.old_name, ns.new_name])
    if res.returncode == 0:
        state.rename_container(ns.old_name, ns.new_name)
    return res.returncode


def handle_attach(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker attach", add_help=True)
    parser.add_argument("--no-stdin", action="store_true")
    parser.add_argument("--sig-proxy", action="store_true", default=True)
    parser.add_argument("container")
    ns = parser.parse_args(list(args))
    meta = state.get_container(ns.container)
    name = meta["Name"] if meta else ns.container
    if not backend.dry_run:
        refresh_holder_mtime(name)
    flags = ["--isolated"] if meta and meta.get("HostConfig", {}).get("Isolated") else []
    env_overrides = {"CD_USE_NS": "1"} if meta and not meta.get("HostConfig", {}).get("Isolated") and not meta.get("HostConfig", {}).get("Privileged") else {}
    return backend.run(["login", *flags, name], env_overrides=env_overrides).returncode


def handle_wait(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker wait", add_help=True)
    parser.add_argument("containers", nargs="+")
    ns = parser.parse_args(list(args))
    for c in ns.containers:
        meta = state.get_container(c)
        name = meta["Name"] if meta else c
        while not backend.dry_run:
            ps = backend.ps_json()
            active = {s.get("container") for s in ps.get("sessions", [])}
            if name not in active:
                break
            time.sleep(0.5)
        exit_code = meta.get("State", {}).get("ExitCode", 0) if meta else 0
        print(exit_code)
    return 0


def handle_pause_unpause(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend, *, pause: bool) -> int:
    prog = "cdocker pause" if pause else "cdocker unpause"
    parser = argparse.ArgumentParser(prog=prog, add_help=True)
    parser.add_argument("containers", nargs="+")
    ns = parser.parse_args(list(args))
    sig = "STOP" if pause else "CONT"
    ps = backend.ps_json()
    for c in ns.containers:
        meta = state.get_container(c)
        name = meta["Name"] if meta else c
        pids = [str(s["pid"]) for s in ps.get("sessions", []) if s.get("container") == name and s.get("pid")]
        if pids and not backend.dry_run:
            import subprocess
            subprocess.run(["su", "-c", f"kill -{sig} {' '.join(pids)}"], check=False)
        if meta:
            meta["State"]["Paused"] = pause
            meta["State"]["Status"] = "paused" if pause else "running"
            state.save_container(name, meta)
        print(c)
    return 0


def handle_update(args: Sequence[str], state: StateStore) -> int:
    parser = argparse.ArgumentParser(prog="cdocker update", add_help=True)
    parser.add_argument("--restart", default=None)
    parser.add_argument("-m", "--memory", default=None)
    parser.add_argument("--cpus", default=None)
    parser.add_argument("containers", nargs="+")
    ns = parser.parse_args(list(args))
    for c in ns.containers:
        meta = state.get_container(c)
        if not meta:
            print(f"Error response from daemon: No such container: {c}", file=sys.stderr)
            return 1
        if ns.restart:
            meta["HostConfig"]["RestartPolicy"] = {"Name": ns.restart}
        if ns.memory:
            meta["HostConfig"]["Memory"] = ns.memory
        if ns.cpus:
            meta["HostConfig"]["Cpus"] = ns.cpus
        state.save_container(meta["Name"], meta)
        print(c)
    return 0
