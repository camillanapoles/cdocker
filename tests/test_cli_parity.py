"""1-to-1 CLI parity & dry-run translation tests for Docker + Buildx + Compose."""

import os
import tempfile
import unittest
from pathlib import Path

from cdocker.cli import main


class TestCliParity(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self._old_home = os.environ.get("CDOCKER_HOME")
        self._old_dry = os.environ.get("CDOCKER_DRY_RUN")
        os.environ["CDOCKER_HOME"] = self._td.name
        os.environ["CDOCKER_DRY_RUN"] = "1"

    def tearDown(self) -> None:
        if self._old_home is None:
            os.environ.pop("CDOCKER_HOME", None)
        else:
            os.environ["CDOCKER_HOME"] = self._old_home
        if self._old_dry is None:
            os.environ.pop("CDOCKER_DRY_RUN", None)
        else:
            os.environ["CDOCKER_DRY_RUN"] = self._old_dry
        self._td.cleanup()

    def test_all_primary_commands_dry_run(self) -> None:
        cases = [
            ["--version"],
            ["run", "-d", "--name", "web1", "-p", "8081:80", "-v", "vol1:/data", "-e", "A=1", "alpine:latest", "sleep", "10"],
            ["create", "--name", "c2", "alpine:latest"],
            ["start", "c2"],
            ["exec", "-u", "root", "-w", "/tmp", "-e", "X=2", "web1", "echo", "hi"],
            ["ps", "-a", "--format", "json"],
            ["inspect", "web1"],
            ["port", "web1"],
            ["stats", "--no-stream", "-a"],
            ["top", "web1"],
            ["diff", "web1"],
            ["logs", "-n", "10", "web1"],
            ["cp", "./a.txt", "web1:/tmp/a.txt"],
            ["export", "-o", "/tmp/out.tar", "web1"],
            ["commit", "web1", "myweb:v1"],
            ["tag", "myweb:v1", "myweb:latest"],
            ["images", "--format", "json"],
            ["history", "myweb:v1"],
            ["search", "--limit", "5", "alpine"],
            ["pull", "alpine:latest"],
            ["push", "myweb:v1"],
            ["save", "-o", "/tmp/img.oci.tar", "myweb:v1"],
            ["build", "-t", "app:1.0", "--build-arg", "FOO=bar", "--no-cache", "."],
            ["buildx", "build", "-t", "app:2.0", "--platform", "linux/arm64", "."],
            ["buildx", "ls"],
            ["buildx", "inspect"],
            ["buildx", "prune"],
            ["buildx", "version"],
            ["volume", "create", "vtest"],
            ["volume", "ls"],
            ["volume", "inspect", "vtest"],
            ["volume", "rm", "vtest"],
            ["network", "create", "ntest"],
            ["network", "ls"],
            ["network", "inspect", "ntest"],
            ["network", "connect", "ntest", "web1"],
            ["network", "disconnect", "ntest", "web1"],
            ["network", "rm", "ntest"],
            ["login", "-u", "alice", "-p", "secret"],
            ["logout"],
            ["pause", "web1"],
            ["unpause", "web1"],
            ["update", "--restart", "always", "web1"],
            ["rename", "web1", "web1-new"],
            ["stop", "web1-new"],
            ["kill", "web1-new"],
            ["rm", "-f", "-v", "web1-new"],
            ["rmi", "myweb:v1", "myweb:latest"],
            ["system", "df"],
            ["system", "events"],
            ["system", "prune", "-f"],
            ["version"],
            ["info"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                rc = main(argv)
                self.assertEqual(rc, 0, f"Command failed: {argv}")

    def test_port_conflict_rejected(self) -> None:
        self.assertEqual(main(["run", "-d", "--name", "p1", "-p", "9999:80", "alpine:latest"]), 0)
        self.assertEqual(main(["run", "-d", "--name", "p2", "-p", "9999:80", "alpine:latest"]), 125)

    def test_compose_lifecycle_dry_run(self) -> None:
        compose_file = Path(self._td.name) / "compose.yaml"
        compose_file.write_text(
            """
services:
  db:
    image: alpine:latest
    command: ["sleep", "30"]
  api:
    image: alpine:latest
    depends_on:
      - db
    ports:
      - "8085:8085"
    volumes:
      - appdata:/data
volumes:
  appdata:
""",
            encoding="utf-8",
        )
        for sub in (
            ["compose", "-f", str(compose_file), "config", "--services"],
            ["compose", "-f", str(compose_file), "up", "-d"],
            ["compose", "-f", str(compose_file), "ps"],
            ["compose", "-f", str(compose_file), "logs", "-n", "5"],
            ["compose", "-f", str(compose_file), "exec", "api", "echo", "ok"],
            ["compose", "-f", str(compose_file), "ls"],
            ["compose", "-f", str(compose_file), "down", "-v"],
        ):
            with self.subTest(sub=sub):
                self.assertEqual(main(sub), 0)


if __name__ == "__main__":
    unittest.main()
