# Complete 1-to-1 Docker + Buildx + Compose Parity Matrix

Legend:
- **[NATIVE]**: Directly backed 1-to-1 by `chroot-distro 3.3.0`.
- **[EMULATED]**: Implemented by `cdocker` metadata/state layer + `chroot-distro` primitives.
- **[HOST-SHARED]**: Adapted for Android/Termux host-shared network/kernel model.

## 1. Container Lifecycle (`cdocker <cmd>` / `cdocker container <cmd>`)

| Docker Command & Key Arguments | Mode | `chroot-distro` / `cdocker` Mapping |
| :--- | :--- | :--- |
| `run [-d] [-i] [-t] [--name] [--rm] [-p] [-P] [-v] [--mount] [-e] [--env-file] [-w] [-u] [--entrypoint] [--hostname] [--network] [--restart] [-l] [--read-only] [--privileged] [--isolated] [--no-new-privs] [--platform] [--pull] [--add-host] [--cidfile] [-m] [--cpus] IMAGE [CMD...]` | `[NATIVE]` + `[EMULATED]` | `install -n NAME [-a ARCH] IMAGE` + `run [-d] [-u] [-w] [-e] [-b] [--isolated] [--no-new-privs] NAME [-- CMD]`; `-p` checks host port conflicts `[HOST-SHARED]` |
| `create [same flags as run]` | `[NATIVE]` + `[EMULATED]` | `install -n NAME` + saves `containers/<name>.json` |
| `start [-a] [-i] CONTAINER...` | `[NATIVE]` | `run [-d]` or `login` using stored `Config`/`HostConfig` |
| `stop [-t] CONTAINER...` | `[NATIVE]` | `unmount NAME` (fallback `kill NAME`) |
| `restart [-t] CONTAINER...` | `[NATIVE]` | `stop` + `start` |
| `kill [-s] CONTAINER...` | `[NATIVE]` | `kill NAME` (SIGTERM → SIGKILL + unmount) |
| `rm [-f] [-v] [-l] CONTAINER...` | `[NATIVE]` + `[EMULATED]` | `[kill NAME] && remove NAME` + clean state/volumes |
| `exec [-d] [-i] [-t] [-u] [-w] [-e] [--env-file] [--privileged] CONTAINER CMD...` | `[NATIVE]` | `login [-u] [-w] [-e] NAME -- CMD...` |
| `attach [--no-stdin] [--sig-proxy] CONTAINER` | `[NATIVE]` | `login NAME` |
| `wait CONTAINER...` | `[EMULATED]` | Polls `chroot-distro ps --json` until exit, prints `ExitCode` |
| `rename OLD NEW` | `[NATIVE]` | `rename OLD NEW` + updates `cdocker` state |
| `pause` / `unpause CONTAINER...` | `[EMULATED]` | Sends `SIGSTOP`/`SIGCONT` to session PIDs from `ps --json` |
| `update [--restart] [-m] [--cpus] CONTAINER...` | `[EMULATED]` | Updates `HostConfig` metadata |

## 2. Inspection & Monitoring

| Docker Command & Key Arguments | Mode | `chroot-distro` / `cdocker` Mapping |
| :--- | :--- | :--- |
| `ps [-a] [-q] [--no-trunc] [-f] [--format] [-n] [-s]` | `[NATIVE]` + `[EMULATED]` | Combines `chroot-distro ps --json` + `list --json` + `cdocker` metadata |
| `logs [-f] [-n/--tail] [-t] [--since] [--until] CONTAINER` | `[NATIVE]` | Reads/tails `$CD_DATA_DIR/data/<name>/run.log` |
| `inspect [-f] [--type] [-s] OBJECT...` | `[EMULATED]` | Returns Docker-style JSON for container, volume, network, or image |
| `stats [--no-stream] [-a] [--format] [CONTAINER...]` | `[NATIVE]` + `[EMULATED]` | Reports status & rootfs size from `list --json` + `ps --json` |
| `top CONTAINER` | `[NATIVE]` | Lists session PIDs, user, type, and command from `ps --json` |
| `port CONTAINER [PRIVATE_PORT]` | `[HOST-SHARED]` | Prints stored `PortBindings` (`HostIp:HostPort`) |
| `diff CONTAINER` | `[NATIVE]` | `chroot-distro diff CONTAINER` (`A`/`C`/`D` markers) |
| `events [--since] [--until] [-f] [--format]` | `[EMULATED]` | Reads `$CDOCKER_HOME/events.jsonl` |

## 3. Filesystem & Snapshots

| Docker Command & Key Arguments | Mode | `chroot-distro` / `cdocker` Mapping |
| :--- | :--- | :--- |
| `cp [-a] [-L] [-q] SRC DEST` | `[NATIVE]` | `chroot-distro copy -r [-q] SRC DEST` (`O_NOFOLLOW` safe) |
| `export [-o] CONTAINER` | `[NATIVE]` | `chroot-distro backup CONTAINER [--output FILE]` |
| `import [-c] [-m] [--platform] FILE [REPO]` | `[NATIVE]` | `chroot-distro install -n NAME [-a ARCH] FILE` |
| `commit [-a] [-c] [-m] [-p] CONTAINER [REPO]` | `[NATIVE]` | `chroot-distro build -f - -t REPO <rootfs>` |

## 4. Images & Registry (`cdocker <cmd>` / `cdocker image <cmd>`)

| Docker Command & Key Arguments | Mode | `chroot-distro` / `cdocker` Mapping |
| :--- | :--- | :--- |
| `images [-a] [--digests] [-f] [--format] [--no-trunc] [-q] [REPO]` | `[EMULATED]` | Lists `cdocker` image tags + `cache/oci_manifests/` |
| `pull [-a] [--platform] [-q] IMAGE` | `[NATIVE]` | `chroot-distro install` (populates OCI cache) + removes staging rootfs |
| `push [-a] [--platform] [-q] IMAGE` | `[NATIVE]` | `chroot-distro push [-a ARCH] [-q] IMAGE` |
| `tag SOURCE TARGET` | `[EMULATED]` | Registers alias in `images.json` |
| `rmi [-f] [--no-prune] IMAGE...` | `[EMULATED]` | Untags from `images.json` |
| `search [-f] [--limit] [--no-trunc] [--format] TERM` | `[NATIVE]` | `chroot-distro search [--limit N] TERM` |
| `history [-H] [--no-trunc] [-q] [--format] IMAGE` | `[EMULATED]` | Prints image metadata from `images.json` |
| `save -o FILE IMAGE...` | `[NATIVE]` | `chroot-distro build -f - -o FILE .` (`FROM IMAGE`) |
| `load -i FILE [-q]` | `[NATIVE]` | `chroot-distro install -n NAME FILE` |
| `login [-u] [-p] [--password-stdin] [SERVER]` | `[EMULATED]` | Saves `user:pass` to `$CDOCKER_HOME/auth.json` (exported as `CD_DOCKER_AUTH`) |
| `logout [SERVER]` | `[EMULATED]` | Removes credentials from `auth.json` |

## 5. Build & Buildx Plugin (`cdocker build` / `cdocker buildx <cmd>`)

| Docker Command & Key Arguments | Mode | `chroot-distro` / `cdocker` Mapping |
| :--- | :--- | :--- |
| `build [-f] [-t] [--build-arg] [--build-context] [--platform] [--target] [-o/--output] [--no-cache] [--cache-from] [--cache-to] [--secret] [--ssh] [--progress] [--pull] [--load] [--push] [--label] [--network] [--install-as] [-q] [CONTEXT]` | `[NATIVE]` | Direct passthrough to `chroot-distro build` + optional `push` |
| `buildx build` | `[NATIVE]` | Alias to `cdocker build` |
| `buildx ls` / `inspect` / `version` | `[EMULATED]` | Reports `chroot-distro` `build_engine` driver & platforms |
| `buildx prune` | `[NATIVE]` | `chroot-distro clear-cache --build-cache` |

## 6. Compose Plugin (`cdocker compose` / `cdocker-compose`)

| Compose Global & Subcommand Arguments | Mode | `cdocker` Orchestration Behavior |
| :--- | :--- | :--- |
| Global: `[-f/--file] [-p/--project-name] [--env-file] [--profile] [--project-directory]` | `[EMULATED]` | Loads `.env` + YAML 1.2 + `${VAR:-default}` interpolation |
| `up [-d] [--build] [--force-recreate] [--no-recreate] [--remove-orphans] [--no-deps] [--wait] [SERVICE...]` | `[EMULATED]` | Topological `depends_on` sort, auto-volumes, `/etc/hosts` sync, `handle_run` |
| `down [-v] [--rmi] [--remove-orphans] [-t]` | `[EMULATED]` | Reverse-order `stop` + `rm [-v]` + network cleanup |
| `ps [-a] [-q] [--services] [--format]` | `[EMULATED]` | Lists project containers or service names |
| `logs [-f] [-n/--tail] [-t] [SERVICE...]` | `[NATIVE]` | Streams `run.log` for project services |
| `exec [-d] [-T] [-u] [-w] [-e] SERVICE CMD...` | `[NATIVE]` | `chroot-distro login` into service container |
| `run [--rm] [-d] [-e] [-v] [-w] [-u] [--entrypoint] [--no-deps] SERVICE [CMD...]` | `[NATIVE]` | One-off service run |
| `build` / `pull` / `push` / `start` / `stop` / `restart` / `rm` | `[NATIVE]` + `[EMULATED]` | Per-service lifecycle delegation |
| `config [--services] [--volumes] [-q]` / `ls` | `[EMULATED]` | Validates/prints merged Compose config or active projects |

## 7. Volume, Network, System

| Docker Command & Key Arguments | Mode | `chroot-distro` / `cdocker` Mapping |
| :--- | :--- | :--- |
| `volume {create, ls, inspect, rm, prune}` | `[EMULATED]` | Real host directories in `$CDOCKER_HOME/volumes/<name>/_data` bound via `-b` |
| `network {create, ls, inspect, rm, prune, connect, disconnect}` | `[HOST-SHARED]` | Tracks peer aliases & syncs `<rootfs>/etc/hosts` (`127.0.0.1 <alias>`) |
| `info` / `version` / `system {df, prune, info, events}` | `[NATIVE]` + `[EMULATED]` | Combines `cdocker` state counts with `chroot-distro info` |
