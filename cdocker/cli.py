"""Top-level Docker-compatible CLI router for cdocker."""

from __future__ import annotations

import sys
from typing import Sequence

from . import __version__
from .backend import ChrootDistroBackend
from .commands.build import handle_build, handle_buildx
from .commands.compose import handle_compose
from .commands.container import (
    handle_attach,
    handle_create,
    handle_exec,
    handle_kill,
    handle_pause_unpause,
    handle_rename,
    handle_restart,
    handle_rm,
    handle_run,
    handle_start,
    handle_stop,
    handle_update,
    handle_wait,
)
from .commands.fs import handle_commit, handle_cp, handle_export, handle_import
from .commands.image import (
    handle_history,
    handle_images,
    handle_load,
    handle_login,
    handle_logout,
    handle_pull,
    handle_push,
    handle_rmi,
    handle_save,
    handle_search,
    handle_tag,
)
from .commands.inspect import (
    handle_diff,
    handle_events,
    handle_inspect,
    handle_logs,
    handle_port,
    handle_ps,
    handle_stats,
    handle_top,
)
from .commands.network import handle_network
from .commands.system import handle_info, handle_system, handle_version
from .commands.volume import handle_volume
from .state import StateStore

HELP_TEXT = """Usage:  cdocker [OPTIONS] COMMAND

A 1-to-1 Docker + Buildx + Compose CLI backed by chroot-distro 3.3.0

Options:
      --dry-run   Print/record translated chroot-distro commands without executing
  -v, --version   Print version information and quit

Management Commands:
  buildx*     Docker Buildx (chroot-distro build_engine)
  compose*    Docker Compose (multi-container YAML orchestrator)
  container   Manage containers
  image       Manage images
  network     Manage networks
  system      Manage cdocker
  volume      Manage volumes

Commands:
  attach      Attach local standard input, output, and error streams to a running container
  build       Build an image from a Dockerfile
  commit      Create a new image from a container's changes
  cp          Copy files/folders between a container and the local filesystem
  create      Create a new container
  diff        Inspect changes to files or directories on a container's filesystem
  events      Get real time events from the server
  exec        Execute a command in a running container
  export      Export a container's filesystem as a tar archive
  history     Show the history of an image
  images      List images
  import      Import the contents from a tarball to create a filesystem image
  info        Display system-wide information
  inspect     Return low-level information on cdocker objects
  kill        Kill one or more running containers
  load        Load an image from a tar archive or STDIN
  login       Log in to a registry
  logout      Log out from a registry
  logs        Fetch the logs of a container
  pause       Pause all processes within one or more containers
  port        List port mappings or a specific mapping for the container
  ps          List containers
  pull        Download an image from a registry
  push        Upload an image to a registry
  rename      Rename a container
  restart     Restart one or more containers
  rm          Remove one or more containers
  rmi         Remove one or more images
  run         Create and run a new container from an image
  save        Save one or more images to a tar archive
  search      Search Docker Hub for images
  start       Start one or more stopped containers
  stats       Display a live stream of container(s) resource usage statistics
  stop        Stop one or more running containers
  tag         Create a tag TARGET_IMAGE that refers to SOURCE_IMAGE
  top         Display the running processes of a container
  unpause     Unpause all processes within one or more containers
  update      Update configuration of one or more containers
  version     Show the cdocker version information
  wait        Block until one or more containers stop, then print their exit codes
"""


def main(argv: Sequence[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    dry_run = False
    while raw and raw[0] in ("--dry-run", "-v", "--version", "-h", "--help"):
        flag = raw.pop(0)
        if flag == "--dry-run":
            dry_run = True
        elif flag in ("-v", "--version"):
            print(f"cdocker version {__version__}")
            return 0
        elif flag in ("-h", "--help"):
            print(HELP_TEXT)
            return 0

    if not raw:
        print(HELP_TEXT)
        return 0

    cmd = raw[0]
    rest = raw[1:]

    # Flatten `cdocker container <subcmd>` and `cdocker image <subcmd>`
    if cmd == "container":
        if not rest:
            print("Usage: cdocker container COMMAND", file=sys.stderr)
            return 1
        sub_map = {"ls": "ps", "list": "ps", "prune": "prune"}
        cmd = sub_map.get(rest[0], rest[0])
        rest = rest[1:]
    elif cmd == "image":
        if not rest:
            print("Usage: cdocker image COMMAND", file=sys.stderr)
            return 1
        sub_map = {"ls": "images", "list": "images", "rm": "rmi"}
        cmd = sub_map.get(rest[0], rest[0])
        rest = rest[1:]

    state = StateStore()
    backend = ChrootDistroBackend(dry_run=dry_run or None)

    dispatch = {
        "run": lambda: handle_run(rest, state, backend),
        "create": lambda: handle_create(rest, state, backend),
        "start": lambda: handle_start(rest, state, backend),
        "stop": lambda: handle_stop(rest, state, backend),
        "restart": lambda: handle_restart(rest, state, backend),
        "kill": lambda: handle_kill(rest, state, backend),
        "rm": lambda: handle_rm(rest, state, backend),
        "exec": lambda: handle_exec(rest, state, backend),
        "attach": lambda: handle_attach(rest, state, backend),
        "wait": lambda: handle_wait(rest, state, backend),
        "rename": lambda: handle_rename(rest, state, backend),
        "pause": lambda: handle_pause_unpause(rest, state, backend, pause=True),
        "unpause": lambda: handle_pause_unpause(rest, state, backend, pause=False),
        "update": lambda: handle_update(rest, state),
        "ps": lambda: handle_ps(rest, state, backend),
        "logs": lambda: handle_logs(rest, state, backend),
        "inspect": lambda: handle_inspect(rest, state, backend),
        "stats": lambda: handle_stats(rest, state, backend),
        "top": lambda: handle_top(rest, state, backend),
        "port": lambda: handle_port(rest, state),
        "diff": lambda: handle_diff(rest, state, backend),
        "events": lambda: handle_events(rest, state),
        "cp": lambda: handle_cp(rest, state, backend),
        "export": lambda: handle_export(rest, state, backend),
        "import": lambda: handle_import(rest, state, backend),
        "commit": lambda: handle_commit(rest, state, backend),
        "images": lambda: handle_images(rest, state, backend),
        "pull": lambda: handle_pull(rest, state, backend),
        "push": lambda: handle_push(rest, state, backend),
        "tag": lambda: handle_tag(rest, state),
        "rmi": lambda: handle_rmi(rest, state, backend),
        "search": lambda: handle_search(rest, backend),
        "history": lambda: handle_history(rest, state),
        "save": lambda: handle_save(rest, state, backend),
        "load": lambda: handle_load(rest, state, backend),
        "login": lambda: handle_login(rest, state),
        "logout": lambda: handle_logout(rest, state),
        "build": lambda: handle_build(rest, state, backend),
        "buildx": lambda: handle_buildx(rest, state, backend),
        "compose": lambda: handle_compose(rest, state, backend),
        "volume": lambda: handle_volume(rest, state),
        "network": lambda: handle_network(rest, state),
        "info": lambda: handle_info(rest, state, backend),
        "version": lambda: handle_version(rest, backend),
        "system": lambda: handle_system(rest, state, backend),
    }

    handler = dispatch.get(cmd)
    if not handler:
        print(f"cdocker: '{cmd}' is not a cdocker command.\nSee 'cdocker --help'", file=sys.stderr)
        return 1
    return handler()


def main_compose(argv: Sequence[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    return main(["compose", *raw])


if __name__ == "__main__":
    raise SystemExit(main())
