"""Docker volume commands backed by host directories."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from ..state import StateStore, make_id


def handle_volume(args: Sequence[str], state: StateStore) -> int:
    parser = argparse.ArgumentParser(prog="cdocker volume", add_help=True)
    sub = parser.add_subparsers(dest="subcmd")

    p_create = sub.add_parser("create")
    p_create.add_argument("-d", "--driver", default="local")
    p_create.add_argument("-o", "--opt", action="append", default=[])
    p_create.add_argument("--label", action="append", default=[])
    p_create.add_argument("name", nargs="?")

    p_ls = sub.add_parser("ls", aliases=["list"])
    p_ls.add_argument("-q", "--quiet", action="store_true")
    p_ls.add_argument("-f", "--filter", action="append", default=[])
    p_ls.add_argument("--format", default=None)

    p_insp = sub.add_parser("inspect")
    p_insp.add_argument("-f", "--format", default=None)
    p_insp.add_argument("names", nargs="+")

    p_rm = sub.add_parser("rm", aliases=["remove"])
    p_rm.add_argument("-f", "--force", action="store_true")
    p_rm.add_argument("names", nargs="+")

    p_prune = sub.add_parser("prune")
    p_prune.add_argument("-a", "--all", action="store_true")
    p_prune.add_argument("-f", "--force", action="store_true")
    p_prune.add_argument("--filter", action="append", default=[])

    ns = parser.parse_args(list(args))
    if not ns.subcmd:
        parser.print_help()
        return 0

    if ns.subcmd == "create":
        name = ns.name or make_id("vol")[:16]
        labels = dict(item.split("=", 1) for item in ns.label if "=" in item)
        state.create_volume(name, driver=ns.driver, labels=labels)
        print(name)
        return 0

    if ns.subcmd in ("ls", "list"):
        vols = state.list_volumes()
        if ns.quiet:
            for v in vols:
                print(v["Name"])
            return 0
        if ns.format == "json":
            print(json.dumps(vols, indent=2))
            return 0
        print(f"{'DRIVER':<10} {'VOLUME NAME'}")
        for v in vols:
            print(f"{v['Driver']:<10} {v['Name']}")
        return 0

    if ns.subcmd == "inspect":
        out = []
        for name in ns.names:
            v = state.get_volume(name)
            if not v:
                print(f"Error response from daemon: get {name}: no such volume", file=sys.stderr)
                return 1
            out.append(v)
        print(json.dumps(out, indent=2))
        return 0

    if ns.subcmd in ("rm", "remove"):
        rc = 0
        for name in ns.names:
            if not state.remove_volume(name):
                if not ns.force:
                    print(f"Error response from daemon: get {name}: no such volume", file=sys.stderr)
                    rc = 1
            else:
                print(name)
        return rc

    if ns.subcmd == "prune":
        used = set()
        for c in state.list_containers():
            for m in c.get("Mounts", []):
                if m.get("Type") == "volume":
                    used.add(m.get("Name"))
        removed = []
        for v in state.list_volumes():
            if v["Name"] not in used:
                state.remove_volume(v["Name"])
                removed.append(v["Name"])
        print("Deleted Volumes:")
        for r in removed:
            print(r)
        return 0

    return 0
