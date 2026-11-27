"""Docker network commands + /etc/hosts service discovery sync."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from ..state import StateStore, get_chroot_distro_root


def sync_container_hosts(state: StateStore, container_name: str, extra_hosts: list[str] | None = None) -> None:
    """Inject network peer aliases and --add-host entries into container /etc/hosts."""
    rootfs = get_chroot_distro_root() / "containers" / container_name / "rootfs"
    hosts_file = rootfs / "etc" / "hosts"
    if not hosts_file.parent.is_dir():
        return

    entries: dict[str, str] = {}
    for net in state.list_networks():
        containers = net.get("Containers", {})
        if container_name in containers:
            for peer_name, peer_info in containers.items():
                for alias in peer_info.get("Aliases", [peer_name]):
                    entries[alias] = "127.0.0.1"

    for h in extra_hosts or []:
        if ":" in h:
            host, ip = h.split(":", 1)
            entries[host.strip()] = ip.strip()

    marker_start = "# >>> cdocker managed hosts >>>"
    marker_end = "# <<< cdocker managed hosts <<<"
    try:
        existing = hosts_file.read_text(encoding="utf-8") if hosts_file.exists() else "127.0.0.1 localhost\n"
    except OSError:
        return

    lines = existing.splitlines()
    filtered: list[str] = []
    skip = False
    for line in lines:
        if line.strip() == marker_start:
            skip = True
            continue
        if line.strip() == marker_end:
            skip = False
            continue
        if not skip:
            filtered.append(line)

    if entries:
        filtered.append(marker_start)
        for host, ip in sorted(entries.items()):
            filtered.append(f"{ip} {host}")
        filtered.append(marker_end)

    try:
        hosts_file.write_text("\n".join(filtered) + "\n", encoding="utf-8")
    except OSError:
        pass


def handle_network(args: Sequence[str], state: StateStore) -> int:
    parser = argparse.ArgumentParser(prog="cdocker network", add_help=True)
    sub = parser.add_subparsers(dest="subcmd")

    p_create = sub.add_parser("create")
    p_create.add_argument("-d", "--driver", default="bridge")
    p_create.add_argument("--subnet", action="append", default=[])
    p_create.add_argument("--gateway", action="append", default=[])
    p_create.add_argument("--label", action="append", default=[])
    p_create.add_argument("--internal", action="store_true")
    p_create.add_argument("--attachable", action="store_true")
    p_create.add_argument("name")

    p_ls = sub.add_parser("ls", aliases=["list"])
    p_ls.add_argument("-q", "--quiet", action="store_true")
    p_ls.add_argument("--no-trunc", action="store_true")
    p_ls.add_argument("--format", default=None)
    p_ls.add_argument("-f", "--filter", action="append", default=[])

    p_insp = sub.add_parser("inspect")
    p_insp.add_argument("-f", "--format", default=None)
    p_insp.add_argument("-v", "--verbose", action="store_true")
    p_insp.add_argument("names", nargs="+")

    p_rm = sub.add_parser("rm", aliases=["remove"])
    p_rm.add_argument("-f", "--force", action="store_true")
    p_rm.add_argument("names", nargs="+")

    p_prune = sub.add_parser("prune")
    p_prune.add_argument("-f", "--force", action="store_true")
    p_prune.add_argument("--filter", action="append", default=[])

    p_conn = sub.add_parser("connect")
    p_conn.add_argument("--alias", action="append", default=[])
    p_conn.add_argument("network")
    p_conn.add_argument("container")

    p_disc = sub.add_parser("disconnect")
    p_disc.add_argument("-f", "--force", action="store_true")
    p_disc.add_argument("network")
    p_disc.add_argument("container")

    ns = parser.parse_args(list(args))
    if not ns.subcmd:
        parser.print_help()
        return 0

    if ns.subcmd == "create":
        labels = dict(item.split("=", 1) for item in ns.label if "=" in item)
        net = state.create_network(ns.name, driver=ns.driver, labels=labels)
        print(net["Id"])
        return 0

    if ns.subcmd in ("ls", "list"):
        nets = state.list_networks()
        if ns.quiet:
            for n in nets:
                print(n["Id"] if ns.no_trunc else n["Id"][:12])
            return 0
        if ns.format == "json":
            print(json.dumps(nets, indent=2))
            return 0
        print(f"{'NETWORK ID':<14} {'NAME':<20} {'DRIVER':<10} {'SCOPE':<8}")
        for n in nets:
            print(f"{n['Id'][:12]:<14} {n['Name']:<20} {n['Driver']:<10} {n['Scope']:<8}")
        return 0

    if ns.subcmd == "inspect":
        out = []
        for name in ns.names:
            n = state.get_network(name)
            if not n:
                print(f"Error response from daemon: network {name} not found", file=sys.stderr)
                return 1
            out.append(n)
        print(json.dumps(out, indent=2))
        return 0

    if ns.subcmd in ("rm", "remove"):
        rc = 0
        for name in ns.names:
            if not state.remove_network(name):
                print(f"Error response from daemon: network {name} cannot be removed", file=sys.stderr)
                rc = 1
            else:
                print(name)
        return rc

    if ns.subcmd == "prune":
        removed = []
        for n in state.list_networks():
            if n["Name"] not in ("bridge", "host", "none") and not n.get("Containers"):
                state.remove_network(n["Name"])
                removed.append(n["Name"])
        print("Deleted Networks:")
        for r in removed:
            print(r)
        return 0

    if ns.subcmd == "connect":
        aliases = ns.alias or [ns.container]
        state.attach_to_network(ns.network, ns.container, aliases=aliases)
        sync_container_hosts(state, ns.container)
        return 0

    if ns.subcmd == "disconnect":
        net = state.get_network(ns.network)
        if net and ns.container in net.get("Containers", {}):
            del net["Containers"][ns.container]
            state._write_json(state.networks_dir / f"{ns.network}.json", net)
            sync_container_hosts(state, ns.container)
        return 0

    return 0
