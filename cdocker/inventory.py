"""Canonical 1:1 Docker, Buildx, and Compose command & flag compatibility registry."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CommandSpec:
    group: str          # docker | build | compose | volume | network | system
    command: str
    status: str         # DIRECT | EMULATED | COMPAT_WARN | UNSUPPORTED
    chroot_mapping: str
    flags: tuple[str, ...]
    notes: str = ""


INVENTORY: tuple[CommandSpec, ...] = (
    # --- Container Lifecycle ---
    CommandSpec(
        "docker", "run", "EMULATED",
        "chroot-distro install + run/login",
        ("-d", "--detach", "-i", "--interactive", "-t", "--tty", "--rm", "--name",
         "-e", "--env", "--env-file", "-v", "--volume", "--mount", "-p", "--publish",
         "-w", "--workdir", "-u", "--user", "--entrypoint", "--network", "--net",
         "--restart", "-l", "--label", "--hostname", "-h", "--platform",
         "--privileged", "--read-only", "--memory", "-m", "--cpus", "--isolated",
         "--no-new-privs", "--shared-home", "--shared-tmp", "--shared-display"),
        "Auto-installs image if container absent; -p/--network warn on host netns",
    ),
    CommandSpec(
        "docker", "create", "EMULATED",
        "chroot-distro install -n NAME IMAGE",
        ("--name", "-e", "--env", "--env-file", "-v", "--volume", "-p", "--publish",
         "-w", "--workdir", "-u", "--user", "--entrypoint", "--platform", "-l", "--label"),
        "Creates container rootfs and persists runtime config without starting",
    ),
    CommandSpec(
        "docker", "start", "EMULATED",
        "chroot-distro run [-d] NAME",
        ("-a", "--attach", "-i", "--interactive"),
        "Starts container using saved config from create/run",
    ),
    CommandSpec(
        "docker", "stop", "DIRECT",
        "chroot-distro unmount NAME (fallback kill)",
        ("-t", "--time"),
        "Gracefully unmounts active sessions and bindings",
    ),
    CommandSpec(
        "docker", "restart", "EMULATED",
        "chroot-distro unmount + run -d",
        ("-t", "--time"),
    ),
    CommandSpec(
        "docker", "kill", "DIRECT",
        "chroot-distro kill NAME|PID",
        ("-s", "--signal"),
    ),
    CommandSpec(
        "docker", "rm", "DIRECT",
        "chroot-distro remove NAME",
        ("-f", "--force", "-v", "--volumes"),
        "-f unmounts/kills before removing",
    ),
    CommandSpec(
        "docker", "exec", "DIRECT",
        "chroot-distro login [OPTS] NAME -- CMD",
        ("-d", "--detach", "-i", "--interactive", "-t", "--tty", "-u", "--user",
         "-w", "--workdir", "-e", "--env", "--env-file", "--privileged"),
        "Joins active container mounts/namespaces",
    ),
    CommandSpec(
        "docker", "ps", "EMULATED",
        "chroot-distro ps --json + list",
        ("-a", "--all", "-q", "--quiet", "-f", "--filter", "--format", "--no-trunc", "-n", "--last"),
        "Merges live sessions (ps) with installed containers (list)",
    ),
    CommandSpec(
        "docker", "logs", "EMULATED",
        "read $RUNTIME_DIR/data/<name>/run.log",
        ("-f", "--follow", "-n", "--tail", "-t", "--timestamps", "--since", "--until"),
    ),
    CommandSpec(
        "docker", "inspect", "EMULATED",
        "manifest.json + cdocker state + info --json",
        ("-f", "--format", "--type", "-s", "--size"),
    ),
    CommandSpec(
        "docker", "cp", "DIRECT",
        "chroot-distro copy [-r] SRC DEST",
        ("-a", "--archive", "-L", "--follow-link", "-q", "--quiet"),
    ),
    CommandSpec(
        "docker", "diff", "DIRECT",
        "chroot-distro diff NAME",
        ("--json",),
    ),
    CommandSpec(
        "docker", "rename", "DIRECT",
        "chroot-distro rename OLD NEW",
        (),
    ),
    CommandSpec(
        "docker", "top", "EMULATED",
        "chroot-distro ps --json (filtered by container)",
        (),
    ),
    CommandSpec(
        "docker", "stats", "COMPAT_WARN",
        "chroot-distro ps --json + /proc/<pid>/statm",
        ("--no-stream", "--format"),
        "Reports RSS/CPU from host /proc; no cgroup memory limit enforcement",
    ),
    CommandSpec(
        "docker", "wait", "EMULATED",
        "poll chroot-distro ps --json until session exits",
        (),
    ),
    CommandSpec(
        "docker", "attach", "COMPAT_WARN",
        "tail -f run.log (or login)",
        ("--no-stdin", "--sig-proxy"),
    ),
    CommandSpec(
        "docker", "port", "COMPAT_WARN",
        "read saved port metadata",
        (),
        "Host network stack is shared; ports map 1:1 on localhost",
    ),
    CommandSpec(
        "docker", "commit", "EMULATED",
        "chroot-distro backup -o tar (or build --export)",
        ("-a", "--author", "-m", "--message", "-c", "--change", "-p", "--pause"),
    ),
    CommandSpec(
        "docker", "export", "DIRECT",
        "chroot-distro backup [-o FILE] CONTAINER",
        ("-o", "--output"),
    ),
    CommandSpec(
        "docker", "import", "DIRECT",
        "chroot-distro install [-n NAME] FILE|URL",
        ("-c", "--change", "-m", "--message", "--platform"),
    ),
    CommandSpec(
        "docker", "pause", "COMPAT_WARN",
        "kill -STOP on container session PIDs",
        (),
        "Uses SIGSTOP instead of cgroup freezer",
    ),
    CommandSpec(
        "docker", "unpause", "COMPAT_WARN",
        "kill -CONT on container session PIDs",
        (),
    ),
    # --- Image & Registry ---
    CommandSpec(
        "docker", "pull", "EMULATED",
        "chroot-distro install -n <auto> IMAGE",
        ("-a", "--all-tags", "--platform", "-q", "--quiet"),
        "Populates OCI layer/manifest cache and creates staging rootfs if needed",
    ),
    CommandSpec(
        "docker", "push", "DIRECT",
        "chroot-distro push [-a ARCH] IMAGE",
        ("-a", "--all-tags", "-q", "--quiet", "--platform"),
        "Uses CD_DOCKER_AUTH=user:token for private registries",
    ),
    CommandSpec(
        "docker", "images", "EMULATED",
        "scan cache/oci_manifests + tags.json",
        ("-a", "--all", "-q", "--quiet", "--digests", "--no-trunc", "--format", "-f", "--filter"),
        "Also aliased as `docker image ls`",
    ),
    CommandSpec(
        "docker", "rmi", "EMULATED",
        "remove manifest cache entry / tag alias",
        ("-f", "--force", "--no-prune"),
        "Also aliased as `docker image rm`",
    ),
    CommandSpec(
        "docker", "tag", "EMULATED",
        "tags.json alias mapping",
        (),
    ),
    CommandSpec(
        "docker", "save", "EMULATED",
        "chroot-distro backup -o FILE (or build -o)",
        ("-o", "--output"),
    ),
    CommandSpec(
        "docker", "load", "DIRECT",
        "chroot-distro install -n NAME ARCHIVE (or restore)",
        ("-i", "--input", "-q", "--quiet"),
    ),
    CommandSpec(
        "docker", "search", "DIRECT",
        "chroot-distro search [-l N] TERM",
        ("--limit", "-f", "--filter", "--format", "--no-trunc"),
    ),
    CommandSpec(
        "docker", "history", "EMULATED",
        "inspect manifest.json layers",
        ("-H", "--human", "--no-trunc", "-q", "--quiet", "--format"),
    ),
    # --- Build / Buildx Plugin ---
    CommandSpec(
        "build", "build", "DIRECT",
        "chroot-distro build [OPTIONS] PATH",
        ("-f", "--file", "-t", "--tag", "--build-arg", "--build-context",
         "-a", "--architecture", "--platform", "--target", "-o", "--output",
         "--export", "--install-as", "--secret", "--ssh", "--no-cache",
         "--allow-insecure", "--cache-from", "--cache-to", "--progress",
         "-v", "--verbose", "-q", "--quiet", "--pull", "--load", "--push",
         "--label", "--network", "--rm", "--force-rm", "--squash"),
        "Full 1:1 parity for Dockerfile builds; --load/--push mapped to cache/push",
    ),
    CommandSpec(
        "build", "buildx build", "DIRECT",
        "chroot-distro build [OPTIONS] PATH",
        ("-f", "--file", "-t", "--tag", "--build-arg", "--build-context",
         "--platform", "--target", "-o", "--output", "--secret", "--ssh",
         "--no-cache", "--cache-from", "--cache-to", "--progress", "--load", "--push"),
    ),
    CommandSpec(
        "build", "buildx version", "EMULATED",
        "chroot-distro --version",
        (),
    ),
    CommandSpec(
        "build", "buildx ls", "EMULATED",
        "host builder info (chroot-distro build_engine)",
        (),
    ),
    # --- Compose Plugin (docker compose / docker-compose) ---
    CommandSpec(
        "compose", "up", "EMULATED",
        "DAG topo-sort + build/install + chroot-distro run -d + healthcheck",
        ("-d", "--detach", "--build", "--no-build", "--force-recreate",
         "--no-recreate", "--remove-orphans", "-t", "--timeout", "--wait",
         "--exit-code-from", "--abort-on-container-exit", "--pull"),
    ),
    CommandSpec(
        "compose", "down", "EMULATED",
        "reverse DAG unmount/kill + optional remove (-v/--rmi)",
        ("-v", "--volumes", "--rmi", "--remove-orphans", "-t", "--timeout"),
    ),
    CommandSpec(
        "compose", "start", "EMULATED",
        "chroot-distro run -d per service",
        (),
    ),
    CommandSpec(
        "compose", "stop", "EMULATED",
        "chroot-distro unmount per service",
        ("-t", "--timeout"),
    ),
    CommandSpec(
        "compose", "restart", "EMULATED",
        "unmount + run -d per service",
        ("-t", "--timeout"),
    ),
    CommandSpec(
        "compose", "ps", "EMULATED",
        "project containers merged with chroot-distro ps",
        ("-a", "--all", "-q", "--quiet", "--services", "--status", "--format"),
    ),
    CommandSpec(
        "compose", "logs", "EMULATED",
        "aggregate data/<service>/run.log",
        ("-f", "--follow", "-n", "--tail", "-t", "--timestamps", "--no-color"),
    ),
    CommandSpec(
        "compose", "exec", "DIRECT",
        "chroot-distro login SERVICE -- CMD",
        ("-d", "--detach", "-i", "--interactive", "-T", "--no-TTY",
         "-u", "--user", "-w", "--workdir", "-e", "--env"),
    ),
    CommandSpec(
        "compose", "run", "EMULATED",
        "chroot-distro run/login one-off service command",
        ("-d", "--detach", "--rm", "-e", "--env", "-v", "--volume",
         "-u", "--user", "-w", "--workdir", "--entrypoint", "--no-deps", "-T"),
    ),
    CommandSpec(
        "compose", "build", "DIRECT",
        "chroot-distro build per service",
        ("--no-cache", "--pull", "--build-arg", "--progress", "-q", "--quiet"),
    ),
    CommandSpec(
        "compose", "pull", "EMULATED",
        "chroot-distro install per service image",
        ("-q", "--quiet", "--ignore-pull-failures"),
    ),
    CommandSpec(
        "compose", "push", "DIRECT",
        "chroot-distro push per service image",
        ("--ignore-push-failures", "-q", "--quiet"),
    ),
    CommandSpec(
        "compose", "config", "EMULATED",
        "validate & render resolved compose.yaml (YAML/JSON)",
        ("--services", "--volumes", "--images", "--format", "-q", "--quiet"),
    ),
    CommandSpec(
        "compose", "ls", "EMULATED",
        "list tracked compose projects",
        ("-a", "--all", "-q", "--quiet", "--format"),
    ),
    CommandSpec(
        "compose", "rm", "DIRECT",
        "chroot-distro remove per stopped service",
        ("-f", "--force", "-s", "--stop", "-v", "--volumes"),
    ),
    CommandSpec(
        "compose", "kill", "DIRECT",
        "chroot-distro kill per service",
        ("-s", "--signal"),
    ),
    CommandSpec(
        "compose", "cp", "DIRECT",
        "chroot-distro copy SERVICE:PATH",
        ("-a", "--archive", "-L", "--follow-link"),
    ),
    CommandSpec(
        "compose", "images", "EMULATED",
        "list images used by project services",
        ("-q", "--quiet", "--format"),
    ),
    CommandSpec(
        "compose", "version", "EMULATED",
        "cdocker compose plugin version",
        ("--short", "-f", "--format"),
    ),
    # --- Volume / Network / System ---
    CommandSpec(
        "volume", "volume ls", "EMULATED",
        "list $CDOCKER_HOME/volumes",
        ("-q", "--quiet", "-f", "--filter", "--format"),
    ),
    CommandSpec(
        "volume", "volume create", "EMULATED",
        "mkdir $CDOCKER_HOME/volumes/<name>/_data",
        ("-d", "--driver", "-o", "--opt", "-l", "--label"),
    ),
    CommandSpec(
        "volume", "volume rm", "EMULATED",
        "rmtree $CDOCKER_HOME/volumes/<name>",
        ("-f", "--force"),
    ),
    CommandSpec(
        "volume", "volume inspect", "EMULATED",
        "read volume meta.json",
        ("-f", "--format"),
    ),
    CommandSpec(
        "volume", "volume prune", "EMULATED",
        "remove unreferenced volumes",
        ("-f", "--force"),
    ),
    CommandSpec(
        "network", "network ls", "COMPAT_WARN",
        "host/bridge/none + custom metadata",
        ("-q", "--quiet", "--format"),
        "chroot-distro shares host network stack",
    ),
    CommandSpec(
        "network", "network create", "COMPAT_WARN",
        "store network metadata",
        ("-d", "--driver", "--subnet", "--gateway"),
    ),
    CommandSpec(
        "network", "network rm", "COMPAT_WARN",
        "delete network metadata",
        (),
    ),
    CommandSpec(
        "network", "network inspect", "COMPAT_WARN",
        "show network metadata",
        ("-f", "--format"),
    ),
    CommandSpec(
        "system", "info", "DIRECT",
        "chroot-distro info [--json]",
        ("-f", "--format", "--json"),
    ),
    CommandSpec(
        "system", "version", "DIRECT",
        "chroot-distro --version + cdocker version",
        ("-f", "--format", "--short"),
    ),
    CommandSpec(
        "system", "system df", "EMULATED",
        "du on containers, cache, and volumes",
        ("-v", "--verbose", "--format"),
    ),
    CommandSpec(
        "system", "system prune", "EMULATED",
        "chroot-distro clear-cache + remove unused volumes",
        ("-a", "--all", "-f", "--force", "--volumes"),
    ),
    CommandSpec(
        "system", "login", "EMULATED",
        "export CD_DOCKER_AUTH=user:pass guidance",
        ("-u", "--username", "-p", "--password", "--password-stdin"),
    ),
    CommandSpec(
        "system", "swarm", "UNSUPPORTED",
        "N/A",
        (),
        "Multi-node Swarm orchestration is out of scope for single-device chroot",
    ),
)


def render_matrix_markdown() -> str:
    lines = [
        "# `cdocker` 1:1 Docker, Buildx & Compose Compatibility Matrix",
        "",
        "Status legend:",
        "- **DIRECT**: Maps directly to a native `chroot-distro 3.3.0` command.",
        "- **EMULATED**: Implemented by `cdocker` over `chroot-distro` + local state/DAG.",
        "- **COMPAT_WARN**: Accepted for 1:1 CLI parity with Android/chroot kernel caveats (e.g. host netns).",
        "- **UNSUPPORTED**: Explicitly rejected with diagnostic.",
        "",
        "| Group | Command | Status | `chroot-distro` Mapping | Supported Flags / Arguments | Notes |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for spec in INVENTORY:
        flags = ", ".join(f"`{f}`" for f in spec.flags) if spec.flags else "—"
        lines.append(
            f"| `{spec.group}` | `{spec.command}` | **{spec.status}** | `{spec.chroot_mapping}` | {flags} | {spec.notes or '—'} |"
        )
    return "\n".join(lines) + "\n"
