"""Subprocess runner for chroot-distro with dry-run and env forwarding."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from dataclasses import dataclass

from cdocker import CHROOT_DISTRO_BIN


@dataclass
class RunResult:
    returncode: int
    stdout: str
    stderr: str
    argv: list[str]


class ChrootRunner:
    """Executes or dry-runs chroot-distro commands."""

    def __init__(self, *, dry_run: bool = False, quiet: bool = False) -> None:
        self.dry_run = dry_run
        self.quiet = quiet
        self.recorded: list[list[str]] = []

    def build_argv(self, args: list[str]) -> list[str]:
        return [CHROOT_DISTRO_BIN, *args]

    def run(
        self,
        args: list[str],
        *,
        env_extra: dict[str, str] | None = None,
        capture: bool = False,
        check: bool = False,
        interactive: bool = False,
    ) -> RunResult:
        argv = self.build_argv(args)
        self.recorded.append(argv)
        if self.dry_run:
            if not self.quiet:
                print(f"[dry-run] {shlex.join(argv)}", file=sys.stderr)
            return RunResult(0, "", "", argv)

        env = os.environ.copy()
        if env_extra:
            env.update(env_extra)

        if interactive:
            proc = subprocess.run(argv, env=env, check=False)
            res = RunResult(proc.returncode, "", "", argv)
        elif capture:
            proc = subprocess.run(argv, env=env, text=True, capture_output=True, check=False)
            res = RunResult(proc.returncode, proc.stdout, proc.stderr, argv)
        else:
            proc = subprocess.run(argv, env=env, text=True, check=False)
            res = RunResult(proc.returncode, "", "", argv)

        if check and res.returncode != 0:
            raise subprocess.CalledProcessError(res.returncode, argv, res.stdout, res.stderr)
        return res
