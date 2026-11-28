"""Compose plugin: cdocker compose / cdocker-compose (up, down, ps, logs, exec, run, build, pull, push, start, stop, restart, rm, config, ls)."""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from pathlib import Path
from typing import Any, Sequence

from ..backend import ChrootDistroBackend
from ..state import StateStore, now_iso
from ..yaml_lite import interpolate_env, load_dotenv, parse_yaml
from .build import handle_build
from .container import handle_exec, handle_kill, handle_rm, handle_run, handle_start, handle_stop
from .image import handle_pull, handle_push
from .inspect import handle_logs, handle_ps
from .network import sync_container_hosts


def _find_compose_file(project_dir: Path, explicit: list[str]) -> list[Path]:
    if explicit:
        return [Path(f) for f in explicit]
    for cand in ("compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml"):
        p = project_dir / cand
        if p.is_file():
            return [p]
    raise FileNotFoundError(f"no configuration file provided: not found in {project_dir}")


def _topo_sort_services(services: dict[str, Any]) -> list[str]:
    visited: set[str] = set()
    visiting: set[str] = set()
    order: list[str] = []

    def dfs(name: str) -> None:
        if name in visited:
            return
        if name in visiting:
            raise ValueError(f"Circular depends_on detected involving '{name}'")
        visiting.add(name)
        svc = services.get(name, {}) or {}
        deps = svc.get("depends_on", [])
        if isinstance(deps, dict):
            deps = list(deps.keys())
        for d in deps or []:
            if d in services:
                dfs(d)
        visiting.remove(name)
        visited.add(name)
        order.append(name)

    for s in services:
        dfs(s)
    return order


def _env_to_dict(env_spec: Any) -> dict[str, str]:
    if not env_spec:
        return {}
    if isinstance(env_spec, dict):
        return {str(k): ("" if v is None else str(v)) for k, v in env_spec.items()}
    out: dict[str, str] = {}
    for item in env_spec:
        s = str(item)
        if "=" in s:
            k, v = s.split("=", 1)
            out[k] = v
        else:
            out[s] = ""
    return out


def _volume_target(vol: Any) -> str:
    if isinstance(vol, dict):
        return str(vol.get("target") or vol.get("dst") or "").rstrip("/") or "/"
    parts = str(vol).split(":")
    raw = parts[1] if len(parts) >= 2 else parts[0]
    return raw.rstrip("/") or "/"


def _merge_volumes(base_vols: list[Any], over_vols: list[Any]) -> list[Any]:
    merged = list(base_vols)
    index_by_target = {_volume_target(v): i for i, v in enumerate(merged)}
    for v in over_vols:
        tgt = _volume_target(v)
        if tgt in index_by_target:
            merged[index_by_target[tgt]] = v
        else:
            index_by_target[tgt] = len(merged)
            merged.append(v)
    return merged


def _merge_build(base_build: Any, over_build: Any) -> dict[str, Any]:
    b = {"context": base_build} if isinstance(base_build, str) else dict(base_build or {})
    o = {"context": over_build} if isinstance(over_build, str) else dict(over_build or {})
    out = dict(b)
    for k, v in o.items():
        if k == "args":
            merged_args = _env_to_dict(out.get("args"))
            merged_args.update(_env_to_dict(v))
            out["args"] = merged_args
        else:
            out[k] = v
    return out


def _merge_service(base_svc: dict[str, Any], over_svc: dict[str, Any]) -> dict[str, Any]:
    out = dict(base_svc)
    for k, v in over_svc.items():
        if k == "environment":
            merged_env = _env_to_dict(out.get("environment"))
            merged_env.update(_env_to_dict(v))
            out["environment"] = merged_env
        elif k == "build":
            out["build"] = _merge_build(out.get("build"), v)
        elif k == "labels" and isinstance(out.get("labels"), dict) and isinstance(v, dict):
            out["labels"] = {**out["labels"], **v}
        elif k == "volumes" and isinstance(out.get("volumes"), list) and isinstance(v, list):
            out["volumes"] = _merge_volumes(out["volumes"], v)
        else:
            out[k] = v
    return out


def _load_compose(ns: argparse.Namespace) -> tuple[str, Path, dict[str, Any]]:
    project_dir = Path(ns.project_directory).resolve() if ns.project_directory else Path.cwd()
    files = _find_compose_file(project_dir, ns.file)
    env: dict[str, str] = {}
    env.update(load_dotenv(project_dir / ".env"))
    for ef in ns.env_file:
        env.update(load_dotenv(Path(ef)))

    merged: dict[str, Any] = {"services": {}, "volumes": {}, "networks": {}}
    for f in files:
        raw_text = interpolate_env(f.read_text(encoding="utf-8"), env)
        doc = parse_yaml(raw_text) or {}
        if isinstance(doc.get("services"), dict):
            for sname, sdef in doc["services"].items():
                sdict = sdef if isinstance(sdef, dict) else {}
                if sname in merged["services"] and isinstance(merged["services"][sname], dict):
                    merged["services"][sname] = _merge_service(merged["services"][sname], sdict)
                else:
                    merged["services"][sname] = sdict
        for section in ("volumes", "networks"):
            if isinstance(doc.get(section), dict):
                merged[section].update(doc[section])
        if doc.get("name") and not ns.project_name:
            merged["name"] = doc["name"]

    project = ns.project_name or merged.get("name") or project_dir.name.lower().replace(" ", "-")
    return project, project_dir, merged


def _build_args_from_service(
    project_dir: Path,
    svc: dict[str, Any],
    tag: str,
    *,
    no_cache: bool = False,
    extra_build_args: Sequence[str] = (),
) -> list[str]:
    b = svc.get("build")
    ctx = b if isinstance(b, str) else b.get("context", ".")
    ctx_path = str((project_dir / ctx).resolve())
    b_args = ["-t", tag]
    if isinstance(b, dict):
        if b.get("dockerfile"):
            b_args.extend(["-f", str((Path(ctx_path) / b["dockerfile"]).resolve())])
        if b.get("target"):
            b_args.extend(["--target", str(b["target"])])
        platforms = b.get("platforms")
        if isinstance(platforms, str):
            platforms = [platforms]
        for pl in platforms or []:
            b_args.extend(["--platform", str(pl)])
        for k, v in _env_to_dict(b.get("args")).items():
            b_args.extend(["--build-arg", f"{k}={v}"])
        cache_from = b.get("cache_from")
        if isinstance(cache_from, str):
            cache_from = [cache_from]
        for cf in cache_from or []:
            b_args.extend(["--cache-from", str(cf)])
        cache_to = b.get("cache_to")
        if isinstance(cache_to, str):
            cache_to = [cache_to]
        for ct in cache_to or []:
            b_args.extend(["--cache-to", str(ct)])
    if no_cache:
        b_args.append("--no-cache")
    for ba in extra_build_args:
        b_args.extend(["--build-arg", ba])
    b_args.append(ctx_path)
    return b_args


def _format_volume_flag(vol: Any, project: str, project_dir: Path, declared_volumes: dict[str, Any]) -> list[str]:
    if isinstance(vol, dict):
        mtype = str(vol.get("type") or "volume")
        src = str(vol.get("source") or "")
        dst = str(vol.get("target") or "")
        ro = bool(vol.get("read_only"))
        if mtype == "volume" and src in declared_volumes:
            src = f"{project}_{src}"
        elif mtype == "bind" and src and src.startswith("."):
            src = str((project_dir / src).resolve())
        spec = f"type={mtype},source={src},target={dst}" + (",readonly" if ro else "")
        return ["--mount", spec]
    v_str = str(vol)
    src_v, sep, rest_v = v_str.partition(":")
    if sep:
        if src_v in declared_volumes:
            v_str = f"{project}_{src_v}:{rest_v}"
        elif src_v.startswith("."):
            v_str = f"{(project_dir / src_v).resolve()}:{rest_v}"
    return ["-v", v_str]


def _service_container_name(project: str, svc_name: str, svc: dict[str, Any]) -> str:
    return svc.get("container_name") or f"{project}-{svc_name}-1"


def _normalize_command(cmd: Any) -> list[str]:
    if not cmd:
        return []
    if isinstance(cmd, list):
        return [str(x) for x in cmd]
    return shlex.split(str(cmd))


def _normalize_env(env_spec: Any) -> list[str]:
    if not env_spec:
        return []
    if isinstance(env_spec, dict):
        return [f"{k}={'' if v is None else v}" for k, v in env_spec.items()]
    return [str(x) for x in env_spec]


def handle_compose(args: Sequence[str], state: StateStore, backend: ChrootDistroBackend) -> int:
    parser = argparse.ArgumentParser(prog="cdocker compose", add_help=True)
    parser.add_argument("-f", "--file", action="append", default=[])
    parser.add_argument("-p", "--project-name", default=None)
    parser.add_argument("--env-file", action="append", default=[])
    parser.add_argument("--profile", action="append", default=[])
    parser.add_argument("--project-directory", default=None)
    sub = parser.add_subparsers(dest="subcmd")

    p_up = sub.add_parser("up")
    p_up.add_argument("-d", "--detach", action="store_true")
    p_up.add_argument("--build", action="store_true")
    p_up.add_argument("--no-build", action="store_true")
    p_up.add_argument("--force-recreate", action="store_true")
    p_up.add_argument("--no-recreate", action="store_true")
    p_up.add_argument("--remove-orphans", action="store_true")
    p_up.add_argument("--no-deps", action="store_true")
    p_up.add_argument("--wait", action="store_true")
    p_up.add_argument("services", nargs="*")

    p_down = sub.add_parser("down")
    p_down.add_argument("-v", "--volumes", action="store_true")
    p_down.add_argument("--rmi", default=None, choices=["all", "local"])
    p_down.add_argument("--remove-orphans", action="store_true")
    p_down.add_argument("-t", "--time", type=int, default=10)

    p_ps = sub.add_parser("ps")
    p_ps.add_argument("-a", "--all", action="store_true")
    p_ps.add_argument("-q", "--quiet", action="store_true")
    p_ps.add_argument("--services", action="store_true")
    p_ps.add_argument("--format", default=None)

    p_logs = sub.add_parser("logs")
    p_logs.add_argument("-f", "--follow", action="store_true")
    p_logs.add_argument("-n", "--tail", default="all")
    p_logs.add_argument("-t", "--timestamps", action="store_true")
    p_logs.add_argument("services", nargs="*")

    p_exec = sub.add_parser("exec")
    p_exec.add_argument("-d", "--detach", action="store_true")
    p_exec.add_argument("-T", "--no-TTY", action="store_true")
    p_exec.add_argument("-u", "--user", default=None)
    p_exec.add_argument("-w", "--workdir", default=None)
    p_exec.add_argument("-e", "--env", action="append", default=[])
    p_exec.add_argument("service")
    p_exec.add_argument("command", nargs=argparse.REMAINDER)

    p_run = sub.add_parser("run")
    p_run.add_argument("--rm", action="store_true")
    p_run.add_argument("-d", "--detach", action="store_true")
    p_run.add_argument("-e", "--env", action="append", default=[])
    p_run.add_argument("-v", "--volume", action="append", default=[])
    p_run.add_argument("-w", "--workdir", default=None)
    p_run.add_argument("-u", "--user", default=None)
    p_run.add_argument("--entrypoint", default=None)
    p_run.add_argument("--no-deps", action="store_true")
    p_run.add_argument("service")
    p_run.add_argument("command", nargs=argparse.REMAINDER)

    p_build = sub.add_parser("build")
    p_build.add_argument("--no-cache", action="store_true")
    p_build.add_argument("--pull", action="store_true")
    p_build.add_argument("--build-arg", action="append", default=[])
    p_build.add_argument("services", nargs="*")

    p_pull = sub.add_parser("pull")
    p_pull.add_argument("services", nargs="*")

    p_push = sub.add_parser("push")
    p_push.add_argument("services", nargs="*")

    p_start = sub.add_parser("start")
    p_start.add_argument("services", nargs="*")

    p_stop = sub.add_parser("stop")
    p_stop.add_argument("-t", "--time", type=int, default=10)
    p_stop.add_argument("services", nargs="*")

    p_restart = sub.add_parser("restart")
    p_restart.add_argument("-t", "--time", type=int, default=10)
    p_restart.add_argument("services", nargs="*")

    p_rm = sub.add_parser("rm")
    p_rm.add_argument("-f", "--force", action="store_true")
    p_rm.add_argument("-s", "--stop", action="store_true")
    p_rm.add_argument("-v", "--volumes", action="store_true")
    p_rm.add_argument("services", nargs="*")

    p_cfg = sub.add_parser("config")
    p_cfg.add_argument("--services", action="store_true")
    p_cfg.add_argument("--volumes", action="store_true")
    p_cfg.add_argument("-q", "--quiet", action="store_true")

    sub.add_parser("ls")

    ns = parser.parse_args(list(args))
    if not ns.subcmd:
        parser.print_help()
        return 0

    if ns.subcmd == "ls":
        projects = state.list_compose_projects()
        print(f"{'NAME':<24} {'STATUS':<12} {'SERVICES'}")
        for p in projects:
            print(f"{p['name']:<24} {p.get('status', 'running'):<12} {len(p.get('services', {}))}")
        return 0

    try:
        project, project_dir, doc = _load_compose(ns)
    except (FileNotFoundError, ValueError) as exc:
        print(f"cdocker compose: {exc}", file=sys.stderr)
        return 1

    services: dict[str, Any] = doc.get("services", {})

    if ns.subcmd == "config":
        if ns.quiet:
            return 0
        if ns.services:
            for s in services:
                print(s)
            return 0
        if ns.volumes:
            for v in doc.get("volumes", {}):
                print(v)
            return 0
        print(json.dumps(doc, indent=2))
        return 0

    if ns.subcmd == "build":
        targets = ns.services or list(services.keys())
        for sname in targets:
            svc = services.get(sname) or {}
            if not svc.get("build"):
                continue
            tag = svc.get("image") or f"{project}-{sname}:latest"
            b_args = _build_args_from_service(
                project_dir,
                svc,
                tag,
                no_cache=ns.no_cache,
                extra_build_args=ns.build_arg,
            )
            rc = handle_build(b_args, state, backend)
            if rc != 0:
                return rc
        return 0

    if ns.subcmd == "pull":
        targets = ns.services or list(services.keys())
        for sname in targets:
            img = (services.get(sname) or {}).get("image")
            if img:
                rc = handle_pull([img], state, backend)
                if rc != 0:
                    return rc
        return 0

    if ns.subcmd == "push":
        targets = ns.services or list(services.keys())
        for sname in targets:
            img = (services.get(sname) or {}).get("image")
            if img:
                rc = handle_push([img], state, backend)
                if rc != 0:
                    return rc
        return 0

    if ns.subcmd == "up":
        ordered = _topo_sort_services(services)
        if ns.services:
            wanted = set(ns.services)
            ordered = [s for s in ordered if s in wanted]

        # Ensure declared volumes & default project network exist
        for vname in doc.get("volumes", {}):
            state.create_volume(f"{project}_{vname}")
        default_net = f"{project}_default"
        state.create_network(default_net)

        declared_volumes = doc.get("volumes", {}) or {}
        svc_containers: dict[str, str] = {}
        for sname in ordered:
            svc = services.get(sname) or {}
            cname = _service_container_name(project, sname, svc)
            svc_containers[sname] = cname
            img = svc.get("image") or f"{project}-{sname}:latest"
            if svc.get("build") and not ns.no_build and (ns.build or not state.get_images().get(img)):
                b_args = _build_args_from_service(project_dir, svc, img)
                b_rc = handle_build(b_args, state, backend)
                if b_rc != 0:
                    return b_rc

            if ns.force_recreate and state.get_container(cname):
                handle_rm(["-f", cname], state, backend)

            run_args: list[str] = []
            if ns.detach:
                run_args.append("-d")
            run_args.extend(["--name", cname, "--network", default_net])
            for p in svc.get("ports", []) or []:
                run_args.extend(["-p", str(p)])
            for v in svc.get("volumes", []) or []:
                run_args.extend(_format_volume_flag(v, project, project_dir, declared_volumes))
            for e in _normalize_env(svc.get("environment")):
                run_args.extend(["-e", e])
            for ef in ([svc["env_file"]] if isinstance(svc.get("env_file"), str) else (svc.get("env_file") or [])):
                run_args.extend(["--env-file", str((project_dir / ef).resolve())])
            if svc.get("working_dir"):
                run_args.extend(["-w", str(svc["working_dir"])])
            if svc.get("user"):
                run_args.extend(["-u", str(svc["user"])])
            if svc.get("restart"):
                run_args.extend(["--restart", str(svc["restart"])])
            if svc.get("read_only"):
                run_args.append("--read-only")
            for opt in svc.get("security_opt", []) or []:
                run_args.extend(["--security-opt", str(opt)])
            for tfs in svc.get("tmpfs", []) or []:
                run_args.extend(["--tmpfs", str(tfs)])
            if svc.get("shm_size"):
                run_args.extend(["--shm-size", str(svc["shm_size"])])
            if svc.get("pids_limit"):
                run_args.extend(["--pids-limit", str(svc["pids_limit"])])
            if svc.get("entrypoint"):
                ep = _normalize_command(svc["entrypoint"])
                if ep:
                    run_args.extend(["--entrypoint", ep[0]])
            run_args.extend(["-l", f"com.docker.compose.project={project}", "-l", f"com.docker.compose.service={sname}"])
            run_args.append(img)
            run_args.extend(_normalize_command(svc.get("command")))

            rc = handle_run(run_args, state, backend)
            if rc != 0:
                return rc
            state.attach_to_network(default_net, cname, aliases=[cname, sname])
            if not backend.dry_run:
                sync_container_hosts(state, cname)

        state.save_compose_project(
            project,
            {"name": project, "status": "running", "updated": now_iso(), "services": svc_containers, "network": default_net},
        )
        return 0

    if ns.subcmd == "down":
        proj = state.get_compose_project(project)
        cnames = list((proj or {}).get("services", {}).values()) or [
            _service_container_name(project, s, services.get(s) or {}) for s in services
        ]
        for cname in reversed(cnames):
            handle_stop([cname], state, backend)
            rm_args = ["-f", cname]
            if ns.volumes:
                rm_args.insert(0, "-v")
            handle_rm(rm_args, state, backend)
        if ns.volumes:
            for vname in doc.get("volumes", {}):
                state.remove_volume(f"{project}_{vname}")
        state.remove_network(f"{project}_default")
        state.delete_compose_project(project)
        return 0

    if ns.subcmd == "ps":
        if ns.services:
            for s in services:
                print(s)
            return 0
        ps_args = ["-f", f"label=com.docker.compose.project={project}"]
        if ns.all:
            ps_args.append("-a")
        if ns.quiet:
            ps_args.append("-q")
        if ns.format:
            ps_args.extend(["--format", ns.format])
        return handle_ps(ps_args, state, backend)

    if ns.subcmd == "logs":
        targets = ns.services or list(services.keys())
        for sname in targets:
            cname = _service_container_name(project, sname, services.get(sname) or {})
            largs = ["-n", ns.tail]
            if ns.follow and len(targets) == 1:
                largs.append("-f")
            largs.append(cname)
            handle_logs(largs, state, backend)
        return 0

    if ns.subcmd == "exec":
        cname = _service_container_name(project, ns.service, services.get(ns.service) or {})
        eargs: list[str] = []
        if ns.detach:
            eargs.append("-d")
        if ns.user:
            eargs.extend(["-u", ns.user])
        if ns.workdir:
            eargs.extend(["-w", ns.workdir])
        for e in ns.env:
            eargs.extend(["-e", e])
        eargs.append(cname)
        eargs.extend(ns.command)
        return handle_exec(eargs, state, backend)

    if ns.subcmd == "run":
        svc = services.get(ns.service) or {}
        img = svc.get("image") or f"{project}-{ns.service}:latest"
        rargs = ["--name", f"{project}-{ns.service}-run"]
        if ns.rm:
            rargs.append("--rm")
        if ns.detach:
            rargs.append("-d")
        for e in ns.env:
            rargs.extend(["-e", e])
        for v in ns.volume:
            rargs.extend(["-v", v])
        if ns.workdir:
            rargs.extend(["-w", ns.workdir])
        if ns.user:
            rargs.extend(["-u", ns.user])
        if ns.entrypoint:
            rargs.extend(["--entrypoint", ns.entrypoint])
        rargs.append(img)
        rargs.extend(ns.command)
        return handle_run(rargs, state, backend)

    if ns.subcmd in ("start", "stop", "restart", "rm"):
        targets = ns.services or list(services.keys())
        cnames = [_service_container_name(project, s, services.get(s) or {}) for s in targets]
        if ns.subcmd == "start":
            return handle_start(cnames, state, backend)
        if ns.subcmd == "stop":
            return handle_stop(cnames, state, backend)
        if ns.subcmd == "restart":
            return handle_stop(cnames, state, backend) or handle_start(cnames, state, backend)
        if ns.subcmd == "rm":
            rargs = (["-f"] if ns.force else []) + (["-v"] if ns.volumes else []) + cnames
            return handle_rm(rargs, state, backend)

    return 0
