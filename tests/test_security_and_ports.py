"""Unit & integration tests for Android security guardrails, Termux compat, and TCP port forwarding."""

import http.server
import os
import socket
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from cdocker.compat import default_guest_env_flags, sanitize_host_env
from cdocker.port_forward import start_port_forwarders, stop_port_forwarders
from cdocker.security import (
    SecurityError,
    build_shielded_binds,
    validate_guest_bind_dest,
    validate_host_bind_source,
    validate_privileged_allowed,
)
from cdocker.state import StateStore


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class TestSecurityAndCompat(unittest.TestCase):
    def test_forbidden_android_host_paths_blocked(self) -> None:
        dangerous = [
            "/",
            "/system",
            "/system/bin",
            "/vendor",
            "/product",
            "/apex",
            "/data",
            "/data/adb",
            "/data/system",
            "/data/data/com.whatsapp",
            "/data/user/0/com.android.settings",
            "/dev",
            "/proc",
            "/sys",
            "/storage",
            "/sdcard/Android/data",
        ]
        for path in dangerous:
            with self.subTest(path=path):
                with self.assertRaises(SecurityError):
                    validate_host_bind_source(path, allow_unsafe=False)

    def test_safe_termux_paths_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            resolved = validate_host_bind_source(td, allow_unsafe=False)
            self.assertTrue(Path(resolved).is_dir())

    def test_forbidden_guest_targets_blocked(self) -> None:
        for target in ("/", "/proc", "/proc/1", "/sys", "/dev"):
            with self.subTest(target=target):
                with self.assertRaises(SecurityError):
                    validate_guest_bind_dest(target)

    def test_privileged_blocked_by_default(self) -> None:
        old = os.environ.pop("CDOCKER_ALLOW_PRIVILEGED", None)
        try:
            with self.assertRaises(SecurityError):
                validate_privileged_allowed(privileged=True)
            validate_privileged_allowed(privileged=False)
        finally:
            if old is not None:
                os.environ["CDOCKER_ALLOW_PRIVILEGED"] = old

    def test_shielded_binds_deduplicate_and_sandbox_subpaths(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = StateStore(root=Path(td))
            binds = build_shielded_binds(st, "c1", ["/tmp/myvol:/data"])
            dests = [b.split(":")[1] for b in binds]
            self.assertEqual(dests.count("/data"), 1)
            self.assertIn("/tmp/myvol:/data", binds)
            self.assertTrue(any(b.endswith(":/system:ro") for b in binds))

            binds_sub = build_shielded_binds(st, "c2", ["/tmp/myvol:/data/db"])
            dests_sub = [b.split(":")[1] for b in binds_sub]
            self.assertIn("/data", dests_sub)
            self.assertIn("/data/db", dests_sub)
            # Parent /data must be writable sandbox dir (not :ro) when a child mount exists
            data_spec = [b for b in binds_sub if b.split(":")[1] == "/data"][0]
            self.assertFalse(data_spec.endswith(":ro"))

    def test_termux_env_sanitization(self) -> None:
        cleaned = sanitize_host_env({"LD_PRELOAD": "/data/data/com.termux/files/usr/lib/libtermux-exec.so", "HOME": "/root"})
        self.assertNotIn("LD_PRELOAD", cleaned)
        self.assertEqual(cleaned["HOME"], "/root")

        old_term = os.environ.get("TERM")
        os.environ["TERM"] = "dumb"
        try:
            extras = default_guest_env_flags([])
            self.assertIn("TERM=xterm-256color", extras)
            self.assertIn("LANG=C.UTF-8", extras)
        finally:
            if old_term is None:
                os.environ.pop("TERM", None)
            else:
                os.environ["TERM"] = old_term

    def test_live_tcp_port_forwarder(self) -> None:
        backend_port = _free_port()
        host_port = _free_port()

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"CDOCKER_PORT_OK")

            def log_message(self, format: str, *args: object) -> None:
                return

        srv = http.server.HTTPServer(("127.0.0.1", backend_port), _Handler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        with tempfile.TemporaryDirectory() as td:
            pids = start_port_forwarders(
                Path(td),
                "web-fwd",
                [{"HostIp": "127.0.0.1", "HostPort": host_port, "ContainerPort": backend_port, "Protocol": "tcp"}],
            )
            try:
                self.assertEqual(len(pids), 1)
                with urllib.request.urlopen(f"http://127.0.0.1:{host_port}/", timeout=5) as resp:
                    self.assertEqual(resp.read(), b"CDOCKER_PORT_OK")
            finally:
                stop_port_forwarders(Path(td), "web-fwd", pids)
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
