---
name: cdocker
description: >-
  Run 1-to-1 Docker, Buildx, and Docker Compose workflows on rooted Android (Termux) or Linux
  using the cdocker / cdocker-compose framework backed by chroot-distro 3.3.0. Use when running
  Docker containers, exposing ports (-p), mounting volumes (-v), building Dockerfiles, or
  orchestrating compose.yaml stacks safely on rooted Android without touching host OS partitions.
---

# cdocker

1-to-1 Docker, Buildx, and Docker Compose CLI backed by `chroot-distro 3.3.0`, engineered for safe root execution on Termux/Android and Linux.

## Core Commands

1. **Containers**:
   - `cdocker run -d -p HOST:CONT -v SRC:DEST --name NAME IMAGE [CMD...]`
   - `cdocker ps [-a]`, `cdocker start|stop|restart|kill|rm [-f] NAME`
   - `cdocker exec -it NAME bash` (auto-falls back to `/bin/sh` on Alpine if `bash` is absent)
   - `cdocker logs [-f] [-n N] NAME`, `cdocker inspect NAME`, `cdocker stats --no-stream`, `cdocker port NAME`, `cdocker diff NAME`
2. **Images & Build**:
   - `cdocker build -t TAG [PATH]`, `cdocker buildx build --platform linux/arm64 -t TAG [PATH]`
   - `cdocker pull|push|tag|rmi|images|search|save|load|login|logout`
   - `cdocker system prune [-a]` (only prunes `cdocker`-managed resources; leaves standalone `chroot-distro` distros untouched)
3. **Compose (`cdocker compose` / `cdocker-compose`)**:
   - `cdocker-compose [-f FILE] [-p PROJECT] up -d [--build] [--force-recreate]`
   - `cdocker-compose ps`, `logs [-f] [SVC]`, `exec SVC sh`, `run --rm SVC CMD`, `restart SVC`, `config`, `down [-v]`
4. **Volumes & Networks**:
   - `cdocker volume create|ls|inspect|rm|prune`
   - `cdocker network create|ls|inspect|rm|prune|connect|disconnect` (syncs service/container aliases to `<rootfs>/etc/hosts`)

## Android Root Safety Rules

- **No-bind containers** automatically run under `chroot-distro --isolated` (zero host mounts, PID 1 chrooted, `hidepid=2`).
- **Bind-mount containers** run under `CD_USE_NS=1` with automatic empty read-only shields over `/data`, `/system`, `/system_ext`, `/vendor`, `/product`, `/odm`, `/apex`, `/storage`, `/sdcard`, `/mnt/sdcard`, `/linkerconfig`, and `/dev/binderfs`.
- **Blocked host paths**: Never bind `/`, `/system`, `/vendor`, `/product`, `/apex`, `/data`, `/data/adb`, `/data/system`, other apps' `/data/data/<pkg>`, `/dev`, `/proc`, `/sys`, `/storage`, or `/sdcard/Android/data` (`cdocker` rejects these by default).
- **Blocked flags**: `--privileged` is refused by default on rooted Android (`CDOCKER_ALLOW_PRIVILEGED=1` only for explicit opt-in).
- **Port forwarding**: When `HOST_PORT != CONTAINER_PORT`, `cdocker` checks host port availability and launches a detached TCP proxy cleaned up automatically on `stop`/`kill`/`rm`/`down`.

## Reference

- **[`references/command-parity.md`](references/command-parity.md)**: Complete 1-to-1 Docker, Buildx, and Compose command/flag parity matrix (`[NATIVE]`, `[EMULATED]`, `[HOST-SHARED]`).

## Verification Checklist

- Confirm binary availability: `cdocker --version && cdocker-compose --help`
- Dry-run translation check without root: `cdocker --dry-run run -d -p 8080:80 alpine:latest`
- Verify unit & security tests: `python3 -m unittest discover -s tests -p "test_*.py" -v`
- Verify live container isolation: `cdocker exec <name> sh -c "ls -A /system /data"` returns empty unless explicitly mounted by the user.
