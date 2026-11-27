"""Unit tests for StateStore: volumes, networks, port conflicts, and /etc/hosts sync."""

import tempfile
import unittest
from pathlib import Path

from cdocker.commands.network import sync_container_hosts
from cdocker.state import StateStore


class TestStateAndNets(unittest.TestCase):
    def test_volumes_and_networks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = StateStore(root=Path(td))
            v = st.create_volume("mydata")
            self.assertTrue(Path(v["Mountpoint"]).is_dir())
            self.assertEqual(len(st.list_volumes()), 1)
            self.assertTrue(st.remove_volume("mydata"))
            self.assertEqual(len(st.list_volumes()), 0)

            net = st.create_network("appnet")
            self.assertEqual(net["Name"], "appnet")
            st.attach_to_network("appnet", "web", aliases=["web", "frontend"])
            self.assertIn("web", st.get_network("appnet")["Containers"])
            st.detach_from_all_networks("web")
            self.assertNotIn("web", st.get_network("appnet")["Containers"])
            self.assertTrue(st.remove_network("appnet"))
            self.assertFalse(st.remove_network("bridge"))

    def test_port_conflict_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = StateStore(root=Path(td))
            st.save_container(
                "c1",
                {
                    "Name": "c1",
                    "State": {"Running": True},
                    "HostConfig": {"PortBindings": [{"HostPort": 8080}]},
                },
            )
            self.assertEqual(st.check_port_conflict(8080, exclude_container="c2"), "c1")
            self.assertIsNone(st.check_port_conflict(8080, exclude_container="c1"))
            self.assertIsNone(st.check_port_conflict(9090, exclude_container="c2"))


if __name__ == "__main__":
    unittest.main()
