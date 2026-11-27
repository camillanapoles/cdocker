# cdocker

**1-to-1 Docker, Buildx, and Docker Compose CLI framework backed by [`chroot-distro`](https://github.com/sabamdarif/chroot-distro) 3.3.0 — engineered for rooted Android (Termux) and Linux.**

Run standard `docker`, `docker buildx`, and `docker-compose` / `docker compose` workflows at native kernel speed without a heavy Docker daemon, with built-in **Android root security guardrails**, **real TCP port forwarding (`-p HOST:CONTAINER`)**, **named volumes**, **service discovery (`/etc/hosts`)**, and **automatic Termux ↔ Linux compatibility fixes**.

---

## Why `cdocker`?

`chroot-distro` brings native Linux `chroot`, bind mounts, OCI image pulls/builds, and Linux namespaces (`unshare`/`nsenter`) to rooted Android/Termux. `cdocker` layers a complete, zero-dependency Python 3 Docker-compatible framework on top of it:

- **1-to-1 CLI & Plugin Parity**: Supports Docker container lifecycle, inspection, filesystem snapshots, images/registries, `build`/`buildx`, `volume`, `network`, `system`, and `compose` (`cdocker compose` / `cdocker-compose`).
- **Real Port Exposure (`-p HOST:CONTAINER`)**: Automatically checks host port conflicts against both `cdocker` containers and host OS sockets, and spawns a lightweight detached TCP forwarder whenever `HOST_PORT != CONTAINER_PORT` (cleaned up automatically on `stop`/`kill`/`rm`/`down`).
- **Android Root Safety by Default**:
  - Containers **without** custom binds run with `chroot-distro --isolated` (maximum kernel isolation: zero host paths mounted, PID 1 chrooted, `hidepid=2` procfs, fresh tmpfs `/dev`, read-only `/sys`).
  - Containers **with** user binds (`-v` / `--mount`) run with `CD_USE_NS=1` **plus automatic empty read-only shield mounts** overriding all of `chroot-distro`'s default Android mounts (`/data`, `/system`, `/system_ext`, `/vendor`, `/product`, `/odm`, `/apex`, `/storage`, `/sdcard`, `/mnt/sdcard`, `/linkerconfig`, `/dev/binderfs`) so Android OS partitions are never exposed.
  - **Host Bind Guardrails**: Hard-blocks binding `/`, `/system`, `/vendor`, `/product`, `/apex`, `/data`, `/data/adb`, `/data/system`, other apps' `/data/data/<pkg>`, `/dev`, `/proc`, `/sys`, `/storage`, and `/sdcard/Android/data` (override only via `CDOCKER_ALLOW_UNSAFE_HOST_PATHS=1`).
  - **`--privileged` Guardrail**: Blocked by default on rooted Android unless `CDOCKER_ALLOW_PRIVILEGED=1` is explicitly set.
- **Automatic Termux ↔ Linux Fixes**:
  - Strips Termux `LD_PRELOAD` / `LD_LIBRARY_PATH` shims before entering Linux containers.
  - Normalizes `TERM` (`dumb` → `xterm-256color`) and `LANG=C.UTF-8`.
  - Auto-creates missing safe host bind directories (matching Docker `-v ./dir:/app` semantics).
  - Auto-falls back `bash` → `/bin/sh` with a clear notice when running `cdocker exec <alpine> bash`.
  - Scopes `cdocker system prune` strictly to `cdocker`-managed containers (never touching standalone `chroot-distro` distros).

---

## Requirements

- **Python 3.10+** (zero mandatory third-party dependencies; built-in YAML 1.2 + `.env` parser for Compose)
- **[`chroot-distro`](https://github.com/sabamdarif/chroot-distro) 3.3.0+**
- Root access (`su` via Magisk / KernelSU / APatch on Termux, or `sudo` on Linux)

---

## Installation

```bash
git clone https://github.com/camillanapoles/cdocker.git
cd cdocker
chmod +x bin/cdocker bin/cdocker-compose
mkdir -p ~/.local/bin
ln -sf "$PWD/bin/cdocker" ~/.local/bin/cdocker
ln -sf "$PWD/bin/cdocker-compose" ~/.local/bin/cdocker-compose
cdocker --version
```

*(Ensure `~/.local/bin` is in your `$PATH`.)*

---

## Quick Start & Command Reference

### Containers & Lifecycle
```bash
cdocker run -d -p 8080:80 --name web -v ./www:/www alpine:latest
cdocker ps
cdocker ps -a
cdocker start web
cdocker stop web
cdocker restart web
cdocker rm -f web
```

### Inspection & Access
```bash
cdocker exec -it web bash     # Auto-falls back to /bin/sh on Alpine
cdocker logs -f web
cdocker inspect web
cdocker stats --no-stream
cdocker port web
cdocker diff web
```

### Images, Build & Cleanup
```bash
cdocker build -t myapp:1.0 ./examples/hello
cdocker buildx build -t myapp:1.0 --platform linux/arm64 .
cdocker pull alpine:latest
cdocker images
cdocker rmi myapp:1.0
cdocker system prune -a
```

### Docker Compose (`cdocker compose` / `cdocker-compose`)
```bash
cdocker-compose -f examples/compose-example.yaml up -d
cdocker-compose -f examples/compose-example.yaml up -d --build
cdocker-compose -f examples/compose-example.yaml up -d --force-recreate
cdocker-compose -f examples/compose-example.yaml ps
cdocker-compose -f examples/compose-example.yaml logs -f
cdocker-compose -f examples/compose-example.yaml logs -f web
cdocker-compose -f examples/compose-example.yaml exec web sh
cdocker-compose -f examples/compose-example.yaml run --rm db echo "migration ok"
cdocker-compose -f examples/compose-example.yaml restart web
cdocker-compose -f examples/compose-example.yaml config
cdocker-compose -f examples/compose-example.yaml down -v
```

See [docs/COMMAND_PARITY.md](docs/COMMAND_PARITY.md) for the complete 1-to-1 Docker + Buildx + Compose parity matrix (`[NATIVE]`, `[EMULATED]`, `[HOST-SHARED]`).

---

## Architecture

```text
cdocker / cdocker-compose (CLI)
 ├── Security Guardrails (host bind validation, --privileged block, Android empty-ro shields)
 ├── Termux <-> Linux Compat (LD_PRELOAD strip, TERM/LANG normalization, bash->sh fallback)
 ├── State Store ($PREFIX/var/lib/cdocker or ~/.local/share/cdocker)
 │    ├── containers/*.json   (Docker-compatible metadata & HostConfig)
 │    ├── volumes/*/_data     (Named persistent volumes)
 │    ├── networks/*.json     (Peer aliases synced into container /etc/hosts)
 │    ├── compose/*.json      (Project stack tracking & depends_on DAG)
 │    └── images.json         (Local image tag index)
 ├── TCP Port Forwarder       (Detached proxy for HostPort != ContainerPort)
 └── chroot-distro 3.3.0      (Native chroot, bind mounts, namespaces, OCI pull/build/push)
```

---

## Testing & Verification

Run unit, security, YAML, CLI parity, and live TCP forwarder tests (no root required):
```bash
python3 -m unittest discover -s tests -p "test_*.py" -v
```

Run full live E2E verification on rooted Termux/Linux (tests security guardrails, bidirectional bind mounts, live HTTP port forwarding, Android `/system` & `/data` shielding, `bash` → `sh` fallback, container lifecycle, build/pull/images/prune, and full `cdocker-compose` workflow):
```bash
bash tests/verify_all_live.sh
```

---

## Agent Skill

This repository bundles an Agent Skill at [`skills/cdocker/SKILL.md`](skills/cdocker/SKILL.md) so AI coding agents can operate `cdocker` and `cdocker-compose` safely on rooted Android/Termux and Linux.

---

## Security Policy & Environment Overrides

| Environment Variable | Default | Purpose |
| :--- | :--- | :--- |
| `CDOCKER_HOME` | `$PREFIX/var/lib/cdocker` or `~/.local/share/cdocker` | Override state/volume storage directory |
| `CDOCKER_DRY_RUN` | `0` | Record translated `chroot-distro` calls without executing |
| `CDOCKER_AUTO_SH_FALLBACK` | `1` | Fall back `bash` → `/bin/sh` in `exec` on minimal images like Alpine |
| `CDOCKER_ALLOW_UNSAFE_HOST_PATHS` | `0` | Opt-in override for blocked Android system bind paths (not recommended) |
| `CDOCKER_ALLOW_PRIVILEGED` | `0` | Opt-in override for `--privileged` containers on rooted Android (not recommended) |

Never commit `.env`, `auth.json`, or `CD_DOCKER_AUTH` tokens. Credentials are stored locally outside git repositories.

## License

MIT — see [LICENSE](LICENSE).
