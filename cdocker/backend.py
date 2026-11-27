"""Subprocess bridge to chroot-distro 3.3.0 with dry-run support."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from dataclasses import dataclass
from typing import Sequence


@dataclass
class BackendResult:
    returncode: int
    stdout: str
    stderr: str
    command: list[str]


class ChrootDistroBackend:
    """Executes chroot-distro commands or records them in dry-run mode."""

    def __init__(self, binary: str = "chroot-distro", dry_run: bool | None = None) -> None:
        self.binary = binary
        if dry_run is None:
            dry_run = os.environ.get("CDOCKER_DRY_RUN", "").lower() in ("1", "true", "yes")
        self.dry_run = dry_run
        self.recorded_commands: list[list[str]] = []

    def run(
        self,
        args: Sequence[str],
        *,
        env_overrides: dict[str, str] | None = None,
        capture: bool = False,
        check: bool = False,
        stdin_data: str | None = None,
    ) -> BackendResult:
        cmd = [self.binary, *args]
        self.recorded_commands.append(cmd)
        if self.dry_run:
            return BackendResult(returncode=0, stdout="", stderr="", command=cmd)

        from .compat import sanitize_host_env

        env = sanitize_host_env()
        if env_overrides:
            env.update(env_overrides)

        proc = subprocess.run(
            cmd,
            env=env,
            text=True,
            input=stdin_data,
            capture_output=capture,
        )
        res = BackendResult(
            returncode=proc.returncode,
            stdout=proc.stdout or "" if capture else "",
            stderr=proc.stderr or "" if capture else "",
            command=cmd,
        )
        if check and proc.returncode != 0:
            raise RuntimeError(
                f"Command failed ({proc.returncode}): {shlex.join(cmd)}\n{res.stderr}"
            )
        return res

    def list_containers_json(self) -> list[dict]:
        res = self.run(["list", "--json"], capture=True)
        if res.returncode != 0 or not res.stdout.strip():
            return []
        try:
            data = json.loads(res.stdout)
            return data if isinstance(data, list) else data.get("containers", [])
        except json.JSONDecodeError:
            return []

    def ps_json(self) -> dict:
        res = self.run(["ps", "--json"], capture=True)
        if res.returncode != 0 or not res.stdout.strip():
            return {"sessions": [], "orphans": []}
        try:
            data = json.loads(res.stdout)
            if isinstance(data, list):
                return {"sessions": data, "orphans": []}
            return data
        except json.JSONDecodeError:
            return {"sessions": [], "orphans": []}

    def container_exists(self, name: str) -> bool:
        if self.dry_run:
            return False
        res = self.run(["list", "-q"], capture=True)
        if res.returncode != 0:
            return False
        return name in [line.strip() for line in res.stdout.splitlines() if line.strip()]
