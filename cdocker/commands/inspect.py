"""Inspection & monitoring commands: ps, logs, inspect, stats, top, port, diff, events."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Sequence

from ..backend import ChrootDistroBackend
from ..state import StateStore, get_chroot_distro_root


def _matches_filters(name: str, meta: dict[str, Any], filters: list[str]) -> bool:
    for f in filters:
        if "=" not in f:
            continue
        k, v = f.split("=", 1)
        if k == "name" and v not in name:
            return False
        if k == "label":
            labels = meta.get("Config", {}).get("Labels", {})
            if "=" in v:
                lk, lv = v.split("=", 1)
                if labels.get(lk) != lv:
                    return False
            elif v not in labels:
                return False
    return True


def _read_pid_rss_kb(pid: int) -> int:
    try:
        for line in Path(f"/proc/{pid}/status").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("VmRSS:"):
                parts = line.split()
                if len(parts) >= 2:
                    return int(parts[1])
    except (OSError, ValueError):
        pass
    return 0


def handle_ps(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker ps", add_help=True)
    parser.add_argument("-a", "--all", action="store_true")
    parser.add_argument("-q", "--quiet", action="store_true")
    parser.add_argument("--no-trunc", action="store_true")
    parser.add_argument("-f", "--filter", action="append", default=[])
    parser.add_argument("--format", default=None)
    parser.add_argument("-n", "--last", type=int, default=0)
    parser.add_argument("-s", "--size", action="store_true")
    ns = parser.parse_args(list(args))

    ps_data = backend.ps_json()
    active_names = {s.get("container") for s in ps_data.get("sessions", []) if s.get("container")}
    if ns.size:
        installed = {c.get("name"): c for c in backend.list_containers_json() if c.get("name")}
    else:
        res_q = backend.run(["list", "-q"], capture=True)
        q_names = [ln.strip() for ln in res_q.stdout.splitlines() if ln.strip()] if res_q.returncode == 0 else []
        installed = {n: {"name": n} for n in q_names}
    cd_containers = {c["Name"]: c for c in state.list_containers()}

    all_names = sorted(set(installed.keys()) | set(cd_containers.keys()))
    rows: list[dict[str, Any]] = []
    for name in all_names:
        meta = cd_containers.get(name, {})
        inst = installed.get(name, {})
        if not _matches_filters(name, meta, ns.filter):
            continue
        running = name in active_names or (backend.dry_run and meta.get("State", {}).get("Running", False))
        if not ns.all and not running:
            continue
        cid = meta.get("Id", name)[:12] if not ns.no_trunc else meta.get("Id", name)
        image = meta.get("Image") or inst.get("source") or "unknown"
        status = "Up" if running else meta.get("State", {}).get("Status", "Exited")
        ports = ", ".join(
            f"{pb['HostIp']}:{pb['HostPort']}->{pb['ContainerPort']}/{pb['Protocol']}"
            for pb in meta.get("HostConfig", {}).get("PortBindings", [])
        )
        rows.append({"ID": cid, "Image": image, "Status": status, "Ports": ports, "Names": name})

    if ns.last > 0:
        rows = rows[-ns.last:]
    if ns.quiet:
        for r in rows:
            print(r["ID"])
        return 0
    if ns.format == "json":
        print(json.dumps(rows, indent=2))
        return 0
    print(f"{'CONTAINER ID':<14} {'IMAGE':<24} {'STATUS':<12} {'PORTS':<22} {'NAMES'}")
    for r in rows:
        print(f"{r['ID']:<14} {r['Image']:<24} {r['Status']:<12} {r['Ports']:<22} {r['Names']}")
    return 0


def handle_logs(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker logs", add_help=True)
    parser.add_argument("-f", "--follow", action="store_true")
    parser.add_argument("-n", "--tail", default="all")
    parser.add_argument("-t", "--timestamps", action="store_true")
    parser.add_argument("--since", default=None)
    parser.add_argument("--until", default=None)
    parser.add_argument("container")
    ns = parser.parse_args(list(args))

    meta = state.get_container(ns.container)
    name = meta["Name"] if meta else ns.container
    log_path = get_chroot_distro_root() / "data" / name / "run.log"
    if not log_path.exists():
        if backend.dry_run:
            return 0
        print(f"cdocker: no logs found at {log_path}", file=sys.stderr)
        return 0

    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    if ns.tail != "all":
        try:
            n = int(ns.tail)
            lines = lines[-n:] if n > 0 else []
        except ValueError:
            pass
    for line in lines:
        print(line)

    if ns.follow and not backend.dry_run:
        with log_path.open("r", encoding="utf-8", errors="replace") as f:
            f.seek(0, 2)
            try:
                while True:
                    chunk = f.readline()
                    if chunk:
                        sys.stdout.write(chunk)
                        sys.stdout.flush()
                    else:
                        time.sleep(0.25)
            except KeyboardInterrupt:
                pass
    return 0


def handle_inspect(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker inspect", add_help=True)
    parser.add_argument("-f", "--format", default=None)
    parser.add_argument("--type", default=None, choices=["container", "image", "volume", "network"])
    parser.add_argument("-s", "--size", action="store_true")
    parser.add_argument("objects", nargs="+")
    ns = parser.parse_args(list(args))

    results: list[Any] = []
    for obj in ns.objects:
        found = None
        if ns.type in (None, "container"):
            found = state.get_container(obj)
        if found is None and ns.type in (None, "volume"):
            found = state.get_volume(obj)
        if found is None and ns.type in (None, "network"):
            found = state.get_network(obj)
        if found is None and ns.type in (None, "image"):
            found = state.get_images().get(obj)
        if found is None:
            print(f"Error: No such object: {obj}", file=sys.stderr)
            return 1
        results.append(found)
    print(json.dumps(results, indent=2))
    return 0


def handle_stats(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker stats", add_help=True)
    parser.add_argument("--no-stream", action="store_true")
    parser.add_argument("--no-trunc", action="store_true")
    parser.add_argument("-a", "--all", action="store_true")
    parser.add_argument("--format", default=None)
    parser.add_argument("containers", nargs="*")
    ns = parser.parse_args(list(args))

    installed = {c.get("name"): c for c in backend.list_containers_json() if c.get("name")}
    ps = backend.ps_json()
    sessions_by_c: dict[str, list[dict[str, Any]]] = {}
    for s in ps.get("sessions", []):
        cname = s.get("container")
        if cname:
            sessions_by_c.setdefault(cname, []).append(s)

    targets = ns.containers or sorted(sessions_by_c.keys() if not ns.all else (set(installed.keys()) | set(sessions_by_c.keys())))
    rows = []
    for t in targets:
        info = installed.get(t, {})
        sess = sessions_by_c.get(t, [])
        rss_kb = sum(_read_pid_rss_kb(int(s["pid"])) for s in sess if s.get("pid"))
        mem_str = f"{rss_kb / 1024:.1f} MiB" if rss_kb else "0.0 MiB"
        size_b = info.get("size_bytes")
        size_str = f"{size_b / (1024 * 1024):.1f} MiB" if isinstance(size_b, (int, float)) else str(info.get("size_human", "-"))
        rows.append(
            {
                "Container": t,
                "Status": "running" if sess else "idle",
                "MemUsage": mem_str,
                "PIDs": len(sess),
                "RootfsSize": size_str,
            }
        )

    if ns.format == "json":
        print(json.dumps(rows, indent=2))
        return 0

    print(f"{'CONTAINER':<22} {'STATUS':<10} {'MEM USAGE':<12} {'PIDS':<6} {'ROOTFS SIZE'}")
    for r in rows:
        print(f"{r['Container']:<22} {r['Status']:<10} {r['MemUsage']:<12} {r['PIDs']:<6} {r['RootfsSize']}")
    return 0


def handle_top(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker top", add_help=True)
    parser.add_argument("container")
    parser.add_argument("ps_options", nargs=argparse.REMAINDER)
    ns = parser.parse_args(list(args))
    ps = backend.ps_json()
    sessions = [s for s in ps.get("sessions", []) if s.get("container") == ns.container]
    print(f"{'PID':<10} {'USER':<12} {'TYPE':<8} {'CMD'}")
    for s in sessions:
        print(f"{str(s.get('pid', '-')):<10} {str(s.get('user', 'root')):<12} {str(s.get('type', 'run')):<8} {s.get('cmd', '')}")
    return 0


def handle_port(args: Sequence[str], state: StateStore) -> int:
    parser = argparse.ArgumentParser(prog="cdocker port", add_help=True)
    parser.add_argument("container")
    parser.add_argument("private_port", nargs="?")
    ns = parser.parse_args(list(args))
    meta = state.get_container(ns.container)
    if not meta:
        print(f"Error: No such container: {ns.container}", file=sys.stderr)
        return 1
    for pb in meta.get("HostConfig", {}).get("PortBindings", []):
        cport = f"{pb['ContainerPort']}/{pb['Protocol']}"
        if ns.private_port and ns.private_port not in (str(pb["ContainerPort"]), cport):
            continue
        print(f"{cport} -> {pb['HostIp']}:{pb['HostPort']}")
    return 0


def handle_diff(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker diff", add_help=True)
    parser.add_argument("container")
    ns = parser.parse_args(list(args))
    meta = state.get_container(ns.container)
    name = meta["Name"] if meta else ns.container
    return backend.run(["diff", name]).returncode


def handle_events(args: Sequence[str], state: StateStore) -> int:
    parser = argparse.ArgumentParser(prog="cdocker events", add_help=True)
    parser.add_argument("--since", default=None)
    parser.add_argument("--until", default=None)
    parser.add_argument("-f", "--filter", action="append", default=[])
    parser.add_argument("--format", default=None)
    ns = parser.parse_args(list(args))
    for ev in state.read_events():
        print(json.dumps(ev))
    return 0
