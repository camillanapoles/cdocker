"""Lightweight TCP port forwarder daemon for host_port -> container_port mapping."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any


def _pipe(src: socket.socket, dst: socket.socket) -> None:
    try:
        while True:
            data = src.recv(16384)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def _handle_client(client: socket.socket, target_host: str, target_port: int) -> None:
    try:
        upstream = socket.create_connection((target_host, target_port), timeout=5.0)
    except OSError:
        client.close()
        return
    t1 = threading.Thread(target=_pipe, args=(client, upstream), daemon=True)
    t2 = threading.Thread(target=_pipe, args=(upstream, client), daemon=True)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    client.close()
    upstream.close()


def serve_forever(bind_ip: str, listen_port: int, target_host: str, target_port: int, pidfile: str) -> int:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind((bind_ip, listen_port))
        srv.listen(64)
    except OSError as exc:
        print(f"cdocker-port-forward: failed to bind {bind_ip}:{listen_port}: {exc}", file=sys.stderr)
        return 1

    Path(pidfile).parent.mkdir(parents=True, exist_ok=True)
    Path(pidfile).write_text(str(os.getpid()), encoding="utf-8")

    stop_flag = False

    def _on_term(_signum: int, _frame: Any) -> None:
        nonlocal stop_flag
        stop_flag = True
        try:
            srv.close()
        except OSError:
            pass

    signal.signal(signal.SIGTERM, _on_term)
    signal.signal(signal.SIGINT, _on_term)

    try:
        while not stop_flag:
            try:
                client, _ = srv.accept()
            except OSError:
                break
            threading.Thread(
                target=_handle_client,
                args=(client, target_host, target_port),
                daemon=True,
            ).start()
    finally:
        try:
            Path(pidfile).unlink(missing_ok=True)
        except OSError:
            pass
    return 0


def is_host_port_in_use(bind_ip: str, port: int) -> bool:
    """Return True if bind_ip:port is already bound on the host OS."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((bind_ip, port))
            return False
        except OSError:
            return True


def start_port_forwarders(
    state_root: Path,
    container_name: str,
    port_bindings: list[dict[str, Any]],
    *,
    dry_run: bool = False,
) -> list[int]:
    """Start detached TCP forwarders for every port binding where HostPort != ContainerPort."""
    pids: list[int] = []
    if dry_run:
        return pids

    fwd_dir = state_root / "port_forwarders" / container_name
    fwd_dir.mkdir(parents=True, exist_ok=True)
    project_root = str(Path(__file__).resolve().parent.parent)

    for pb in port_bindings:
        if pb.get("Protocol", "tcp").lower() != "tcp":
            continue
        hport = int(pb["HostPort"])
        cport = int(pb["ContainerPort"])
        hip = pb.get("HostIp") or "0.0.0.0"
        if hport == cport:
            # Shared host network stack: container already listens directly on hport.
            continue
        pidfile = fwd_dir / f"{hport}_{cport}.pid"
        env = os.environ.copy()
        env["PYTHONPATH"] = project_root + (":" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        proc = subprocess.Popen(
            [sys.executable, "-m", "cdocker.port_forward", hip, str(hport), "127.0.0.1", str(cport), str(pidfile)],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        # Brief readiness check
        for _ in range(20):
            if pidfile.exists() or proc.poll() is not None:
                break
            time.sleep(0.05)
        if proc.poll() is None:
            pids.append(proc.pid)
    return pids


def stop_port_forwarders(state_root: Path, container_name: str, recorded_pids: list[int] | None = None) -> None:
    """Terminate all active TCP port forwarders for *container_name*."""
    fwd_dir = state_root / "port_forwarders" / container_name
    pids_to_kill: set[int] = set(recorded_pids or [])
    if fwd_dir.is_dir():
        for pf in fwd_dir.glob("*.pid"):
            try:
                pids_to_kill.add(int(pf.read_text(encoding="utf-8").strip()))
            except (OSError, ValueError):
                pass
            pf.unlink(missing_ok=True)
    for pid in pids_to_kill:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


if __name__ == "__main__":
    if len(sys.argv) != 6:
        print("Usage: python -m cdocker.port_forward BIND_IP LISTEN_PORT TARGET_HOST TARGET_PORT PIDFILE", file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(
        serve_forever(
            sys.argv[1],
            int(sys.argv[2]),
            sys.argv[3],
            int(sys.argv[4]),
            sys.argv[5],
        )
    )
