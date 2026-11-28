"""Persistent JSON state store for cdocker (containers, images, volumes, networks, compose)."""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any


def get_cdocker_root() -> Path:
    """Return the root directory for cdocker metadata and volumes."""
    override = os.environ.get("CDOCKER_HOME")
    if override:
        return Path(override)
    prefix = os.environ.get("PREFIX")
    if prefix and Path(prefix).is_dir():
        return Path(prefix) / "var" / "lib" / "cdocker"
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        return Path(xdg) / "cdocker"
    return Path.home() / ".local" / "share" / "cdocker"


def get_chroot_distro_root() -> Path:
    """Return the runtime data root used by chroot-distro."""
    override = os.environ.get("CD_DATA_DIR")
    if override:
        return Path(override)
    prefix = os.environ.get("PREFIX")
    if prefix and Path(prefix).is_dir():
        return Path(prefix) / "var" / "lib" / "chroot-distro"
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        return Path(xdg) / "chroot-distro"
    return Path.home() / ".local" / "share" / "chroot-distro"


def make_id(seed: str) -> str:
    """Generate a deterministic-length 64-char hex Docker-style ID."""
    return hashlib.sha256(f"{seed}:{time.time_ns()}".encode()).hexdigest()


def now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class StateStore:
    """Manages cdocker JSON state on disk."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or get_cdocker_root()
        self.containers_dir = self.root / "containers"
        self.volumes_dir = self.root / "volumes"
        self.networks_dir = self.root / "networks"
        self.compose_dir = self.root / "compose"
        self.images_file = self.root / "images.json"
        self.auth_file = self.root / "auth.json"
        self.events_file = self.root / "events.jsonl"
        for d in (
            self.root,
            self.containers_dir,
            self.volumes_dir,
            self.networks_dir,
            self.compose_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)
        self._ensure_default_networks()

    def _read_json(self, path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return default

    def _write_json(self, path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=False) + "\n", encoding="utf-8")
        tmp.replace(path)

    def _ensure_default_networks(self) -> None:
        for name, driver in (("bridge", "bridge"), ("host", "host"), ("none", "null")):
            p = self.networks_dir / f"{name}.json"
            if not p.exists():
                self._write_json(
                    p,
                    {
                        "Name": name,
                        "Id": make_id(f"net:{name}")[:12],
                        "Driver": driver,
                        "Scope": "local",
                        "Created": now_iso(),
                        "Containers": {},
                        "Labels": {},
                    },
                )

    def record_event(self, event_type: str, action: str, actor_id: str, attrs: dict[str, Any] | None = None) -> None:
        """Append a Docker-style event record."""
        ev = {
            "Type": event_type,
            "Action": action,
            "Actor": {"ID": actor_id, "Attributes": attrs or {}},
            "time": int(time.time()),
            "timeNano": time.time_ns(),
        }
        with self.events_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev) + "\n")

    def read_events(self, limit: int = 100) -> list[dict[str, Any]]:
        if not self.events_file.exists():
            return []
        lines = self.events_file.read_text(encoding="utf-8").splitlines()[-limit:]
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        return out

    # --- Containers ---
    def save_container(self, name: str, meta: dict[str, Any]) -> None:
        self._write_json(self.containers_dir / f"{name}.json", meta)

    def get_container(self, name_or_id: str) -> dict[str, Any] | None:
        direct = self.containers_dir / f"{name_or_id}.json"
        if direct.exists():
            return self._read_json(direct, None)
        for p in sorted(self.containers_dir.glob("*.json")):
            data = self._read_json(p, None)
            if data and (data.get("Name") == name_or_id or data.get("Id", "").startswith(name_or_id)):
                return data
        return None

    def list_containers(self) -> list[dict[str, Any]]:
        items = []
        for p in sorted(self.containers_dir.glob("*.json")):
            data = self._read_json(p, None)
            if data:
                items.append(data)
        return items

    def delete_container(self, name: str) -> None:
        p = self.containers_dir / f"{name}.json"
        if p.exists():
            p.unlink()

    def rename_container(self, old_name: str, new_name: str) -> bool:
        meta = self.get_container(old_name)
        if not meta:
            return False
        meta["Name"] = new_name
        self.save_container(new_name, meta)
        self.delete_container(meta.get("_file_name", old_name) if "_file_name" in meta else old_name)
        return True

    def check_port_conflict(self, host_port: int, exclude_container: str | None = None) -> str | None:
        """Return conflicting container name if host_port is already bound by an active container."""
        for c in self.list_containers():
            if exclude_container and c.get("Name") == exclude_container:
                continue
            if not c.get("State", {}).get("Running"):
                continue
            for pb in c.get("HostConfig", {}).get("PortBindings", []):
                if pb.get("HostPort") == host_port:
                    return c.get("Name")
        return None

    # --- Images & Tags ---
    def get_images(self) -> dict[str, dict[str, Any]]:
        return self._read_json(self.images_file, {})

    def save_image_tag(self, ref: str, info: dict[str, Any]) -> None:
        imgs = self.get_images()
        imgs[ref] = info
        self._write_json(self.images_file, imgs)

    def remove_image_tag(self, ref: str) -> bool:
        imgs = self.get_images()
        if ref in imgs:
            del imgs[ref]
            self._write_json(self.images_file, imgs)
            return True
        return False

    def resolve_image_ref(self, ref: str) -> str:
        """Resolve a cdocker tag alias to its underlying OCI source ref if aliased."""
        imgs = self.get_images()
        entry = imgs.get(ref)
        if entry and entry.get("SourceRef"):
            return entry["SourceRef"]
        return ref

    # --- Volumes ---
    def _ensure_volume_perms(self, vol_dir: Path, data_dir: Path) -> None:
        # Allow non-root container UIDs (e.g. node UID 1000) to access named volumes
        # under Termux's private $PREFIX (which defaults to umask 0077).
        for parent in (self.root, self.volumes_dir, vol_dir):
            try:
                if (os.stat(parent).st_mode & 0o777) == 0o700:
                    os.chmod(parent, 0o755)
            except OSError:
                pass
        try:
            if (os.stat(data_dir).st_mode & 0o777) == 0o700:
                os.chmod(data_dir, 0o777)
        except OSError:
            pass

    def create_volume(self, name: str, driver: str = "local", labels: dict[str, str] | None = None) -> dict[str, Any]:
        vol_dir = self.volumes_dir / name
        data_dir = vol_dir / "_data"
        data_dir.mkdir(parents=True, exist_ok=True)
        self._ensure_volume_perms(vol_dir, data_dir)
        meta_path = vol_dir / "metadata.json"
        if meta_path.exists():
            return self._read_json(meta_path, {})
        meta = {
            "Name": name,
            "Driver": driver,
            "Mountpoint": str(data_dir),
            "CreatedAt": now_iso(),
            "Labels": labels or {},
            "Scope": "local",
        }
        self._write_json(meta_path, meta)
        self.record_event("volume", "create", name, labels)
        return meta

    def get_volume(self, name: str) -> dict[str, Any] | None:
        vol_dir = self.volumes_dir / name
        meta_path = vol_dir / "metadata.json"
        if not meta_path.exists():
            return None
        data_dir = vol_dir / "_data"
        if data_dir.exists():
            self._ensure_volume_perms(vol_dir, data_dir)
        return self._read_json(meta_path, None)

    def list_volumes(self) -> list[dict[str, Any]]:
        vols = []
        for p in sorted(self.volumes_dir.glob("*/metadata.json")):
            v = self._read_json(p, None)
            if v:
                vols.append(v)
        return vols

    def remove_volume(self, name: str) -> bool:
        import shutil
        vol_dir = self.volumes_dir / name
        if not vol_dir.exists():
            return False
        shutil.rmtree(vol_dir)
        self.record_event("volume", "destroy", name)
        return True

    # --- Networks ---
    def create_network(self, name: str, driver: str = "bridge", labels: dict[str, str] | None = None) -> dict[str, Any]:
        p = self.networks_dir / f"{name}.json"
        if p.exists():
            return self._read_json(p, {})
        meta = {
            "Name": name,
            "Id": make_id(f"net:{name}")[:12],
            "Driver": driver,
            "Scope": "local",
            "Created": now_iso(),
            "Containers": {},
            "Labels": labels or {},
        }
        self._write_json(p, meta)
        self.record_event("network", "create", meta["Id"], {"name": name})
        return meta

    def get_network(self, name: str) -> dict[str, Any] | None:
        p = self.networks_dir / f"{name}.json"
        return self._read_json(p, None) if p.exists() else None

    def list_networks(self) -> list[dict[str, Any]]:
        nets = []
        for p in sorted(self.networks_dir.glob("*.json")):
            n = self._read_json(p, None)
            if n:
                nets.append(n)
        return nets

    def remove_network(self, name: str) -> bool:
        if name in ("bridge", "host", "none"):
            return False
        p = self.networks_dir / f"{name}.json"
        if not p.exists():
            return False
        p.unlink()
        self.record_event("network", "destroy", name)
        return True

    def attach_to_network(self, net_name: str, container_name: str, aliases: list[str] | None = None) -> None:
        net = self.get_network(net_name) or self.create_network(net_name)
        net.setdefault("Containers", {})[container_name] = {
            "Name": container_name,
            "IPv4Address": "127.0.0.1/8",
            "Aliases": aliases or [container_name],
        }
        self._write_json(self.networks_dir / f"{net_name}.json", net)

    def detach_from_all_networks(self, container_name: str) -> None:
        for p in sorted(self.networks_dir.glob("*.json")):
            net = self._read_json(p, None)
            if net and container_name in net.get("Containers", {}):
                del net["Containers"][container_name]
                self._write_json(p, net)

    # --- Compose ---
    def save_compose_project(self, project: str, meta: dict[str, Any]) -> None:
        self._write_json(self.compose_dir / f"{project}.json", meta)

    def get_compose_project(self, project: str) -> dict[str, Any] | None:
        p = self.compose_dir / f"{project}.json"
        return self._read_json(p, None) if p.exists() else None

    def list_compose_projects(self) -> list[dict[str, Any]]:
        out = []
        for p in sorted(self.compose_dir.glob("*.json")):
            data = self._read_json(p, None)
            if data:
                out.append(data)
        return out

    def delete_compose_project(self, project: str) -> None:
        p = self.compose_dir / f"{project}.json"
        if p.exists():
            p.unlink()

    # --- Auth ---
    def save_auth(self, registry: str, auth_pair: str) -> None:
        data = self._read_json(self.auth_file, {})
        data[registry] = auth_pair
        self._write_json(self.auth_file, data)

    def get_auth(self, registry: str = "docker.io") -> str | None:
        data = self._read_json(self.auth_file, {})
        return data.get(registry) or data.get("https://index.docker.io/v1/")

    def remove_auth(self, registry: str = "docker.io") -> bool:
        data = self._read_json(self.auth_file, {})
        if registry in data:
            del data[registry]
            self._write_json(self.auth_file, data)
            return True
        return False
