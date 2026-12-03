import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import udp_discovery
import state
import config


class TestUDPDiscovery(unittest.TestCase):

    def setUp(self):

        state.peers.clear()

    def test_set_status_valid(self):

        ok = udp_discovery.set_status(
            "online"
        )

        self.assertTrue(ok)

    def test_set_status_invalid(self):

        ok = udp_discovery.set_status(
            "busy"
        )

        self.assertFalse(ok)

    def test_list_peers_sorted(self):

        state.peers["Lan"] = state.Peer(
            "Lan",
            "1.1.1.1",
            5001,
            "online",
            0
        )

        state.peers["An"] = state.Peer(
            "An",
            "1.1.1.2",
            5002,
            "online",
            0
        )

        peers = udp_discovery.list_peers()

        self.assertEqual(
            peers[0][1],
            "An"
        )

        self.assertEqual(
            peers[1][1],
            "Lan"
        )


if __name__ == "__main__":
    unittest.main()