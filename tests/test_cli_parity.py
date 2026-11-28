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

    def test_compose_deep_merge_build_args_and_no_build(self) -> None:
        import io
        import json
        from contextlib import redirect_stdout
        from cdocker.backend import ChrootDistroBackend
        from cdocker.commands.compose import handle_compose
        from cdocker.commands.container import handle_run
        from cdocker.state import StateStore

        base = Path(self._td.name) / "compose.yaml"
        over = Path(self._td.name) / "compose.cdocker.yaml"
        base.write_text(
            """
services:
  app:
    build:
      context: .
      args:
        A: "1"
        B: "2"
    image: repo/app:base
    ports:
      - "127.0.0.1:3080:3080"
    environment:
      BASE_ONLY: "yes"
      EMPTY_VAL: ${UNSET_VAR:-}
      OVERRIDE_ME: "old"
    volumes:
      - dsh-home:/home/node/.dsh
      - dsh-ws:/workspace
    read_only: true
    security_opt:
      - no-new-privileges:true
    tmpfs:
      - /tmp:rw,noexec,nosuid,nodev,size=512m
    shm_size: "1gb"
    pids_limit: 512
volumes:
  dsh-home:
  dsh-ws:
""",
            encoding="utf-8",
        )
        over.write_text(
            """
services:
  app:
    build:
      dockerfile: Dockerfile.cdocker
      target: runtime-slim
      args:
        B: "20"
        C: "3"
    image: localhost/app:cdocker
    environment:
      OVERRIDE_ME: "new"
      DSH_WEB_RELAY_DISABLED: "1"
""",
            encoding="utf-8",
        )
        state = StateStore(Path(self._td.name))
        backend = ChrootDistroBackend(dry_run=True)

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = handle_compose(["-f", str(base), "-f", str(over), "config"], state, backend)
        self.assertEqual(rc, 0)
        cfg = json.loads(buf.getvalue())
        svc = cfg["services"]["app"]
        self.assertEqual(svc["image"], "localhost/app:cdocker")
        self.assertEqual(svc["environment"]["BASE_ONLY"], "yes")
        self.assertEqual(svc["environment"]["EMPTY_VAL"], "")
        self.assertEqual(svc["environment"]["OVERRIDE_ME"], "new")
        self.assertEqual(svc["environment"]["DSH_WEB_RELAY_DISABLED"], "1")
        self.assertEqual(svc["build"]["dockerfile"], "Dockerfile.cdocker")
        self.assertEqual(svc["build"]["target"], "runtime-slim")
        self.assertEqual(svc["build"]["args"], {"A": "1", "B": "20", "C": "3"})
        self.assertEqual(len(svc["volumes"]), 2)

        rc = handle_compose(["-f", str(base), "-f", str(over), "build"], state, backend)
        self.assertEqual(rc, 0)
        build_cmds = [c for c in backend.recorded_commands if len(c) > 1 and c[1] == "build"]
        self.assertEqual(len(build_cmds), 1)
        self.assertIn("--target", build_cmds[0])
        self.assertIn("runtime-slim", build_cmds[0])
        self.assertIn("B=20", build_cmds[0])

        backend.recorded_commands.clear()
        rc = handle_compose(["-f", str(base), "-f", str(over), "up", "-d", "--no-build"], state, backend)
        self.assertEqual(rc, 0)
        self.assertFalse(any(len(c) > 1 and c[1] == "build" for c in backend.recorded_commands))

        # Non-detached run with trailing args must use `chroot-distro run` so ENTRYPOINT is preserved
        backend.recorded_commands.clear()
        rc = handle_run(["--rm", "--name", "ep-test", "localhost/app:cdocker", "--version"], state, backend)
        self.assertEqual(rc, 0)
        run_cmds = [c for c in backend.recorded_commands if len(c) > 1 and c[1] == "run"]
        self.assertEqual(len(run_cmds), 1)
        self.assertIn("--version", run_cmds[0])


if __name__ == "__main__":
    unittest.main()
