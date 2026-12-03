import os
import sys
import unittest
import socket

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import protocol


class TestProtocol(unittest.TestCase):

    def test_pack_hello(self):
        data = protocol.pack_hello(
            "Quan",
            5000,
            "online"
        )

        self.assertEqual(
            data,
            b"HELLO|Quan|5000|online"
        )

    def test_parse_hello_valid(self):
        result = protocol.parse_hello(
            b"HELLO|Quan|5000|online"
        )

        self.assertEqual(
            result,
            ("Quan", 5000, "online")
        )

    def test_parse_hello_invalid_tag(self):
        result = protocol.parse_hello(
            b"PING|Quan|5000|online"
        )

        self.assertIsNone(result)

    def test_parse_hello_invalid_port(self):
        result = protocol.parse_hello(
            b"HELLO|Quan|abc|online"
        )

        self.assertIsNone(result)

    def test_parse_hello_invalid_status(self):
        result = protocol.parse_hello(
            b"HELLO|Quan|5000|busy"
        )

        self.assertIsNone(result)

    def test_recv_exact(self):
        s1, s2 = socket.socketpair()

        try:
            s1.sendall(b"hello")

            data = protocol.recv_exact(
                s2,
                5
            )

            self.assertEqual(
                data,
                b"hello"
            )
        finally:
            s1.close()
            s2.close()

    def test_send_msg_and_recv_frame(self):

        s1, s2 = socket.socketpair()

        try:
            protocol.send_msg(
                s1,
                "hello"
            )

            frame = protocol.recv_frame(s2)

            self.assertEqual(
                frame,
                ("MSG", "hello")
            )

        finally:
            s1.close()
            s2.close()

    def test_send_bye(self):

        s1, s2 = socket.socketpair()

        try:
            protocol.send_bye(s1)

            frame = protocol.recv_frame(s2)

            self.assertEqual(
                frame,
                ("BYE",)
            )

        finally:
            s1.close()
            s2.close()

    def test_file_header(self):

        s1, s2 = socket.socketpair()

        try:

            protocol.send_file_header(
                s1,
                "test.txt",
                123
            )

            frame = protocol.recv_frame(s2)

            self.assertEqual(
                frame,
                ("FILE", "test.txt", 123)
            )

        finally:
            s1.close()
            s2.close()


if __name__ == "__main__":
    unittest.main()