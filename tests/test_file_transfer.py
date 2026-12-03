import os
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import config
import file_transfer
import protocol
import state
import ui


def make_tcp_pair():
    """Tạo cặp socket TCP thật kết nối qua 127.0.0.1."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    c = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    c.connect(("127.0.0.1", srv.getsockname()[1]))
    s, _ = srv.accept()
    srv.close()
    return c, s


class TestFileTransfer(unittest.TestCase):
    def setUp(self):
        self.orig_dir = config.DOWNLOAD_DIR
        self.tmp = tempfile.TemporaryDirectory()
        config.DOWNLOAD_DIR = os.path.join(self.tmp.name, "downloads")
        state.running.set()

        self.patch_msg = patch.object(ui, "show_message", lambda msg: None)
        self.patch_prog = patch.object(ui, "show_progress", lambda text, done=False: None)
        self.patch_msg.start()
        self.patch_prog.start()

    def tearDown(self):
        self.patch_msg.stop()
        self.patch_prog.stop()
        config.DOWNLOAD_DIR = self.orig_dir
        self.tmp.cleanup()

    def test_tc1_binary_multichunk_transfer(self):
        """TC1: Truyền và nhận file nhị phân (nhiều chunk 4KB)."""
        src = os.path.join(self.tmp.name, "sample.bin")
        data = os.urandom(60 * 1024 + 77)
        with open(src, "wb") as f:
            f.write(data)

        c, s = make_tcp_pair()
        try:
            t = threading.Thread(target=file_transfer._send_file, args=(src, c))
            t.start()
            frame = protocol.recv_frame(s)
            self.assertEqual(frame, ("FILE", "sample.bin", len(data)))
            file_transfer.receive_file(s, frame[1], frame[2])
            t.join(timeout=5)
        finally:
            c.close()
            s.close()

        saved = os.path.join(config.DOWNLOAD_DIR, "sample.bin")
        self.assertTrue(os.path.isfile(saved))
        with open(saved, "rb") as f:
            self.assertEqual(f.read(), data)

    def test_ec1_missing_file_or_no_partner(self):
        """EC1: File không tồn tại hoặc chưa có partner -> không crash."""
        src = os.path.join(self.tmp.name, "exists.txt")
        with open(src, "wb") as f:
            f.write(b"ok")

        file_transfer.send_file_async(os.path.join(self.tmp.name, "khong_ton_tai.txt"))
        with state.lock:
            state.current_partner = ""
        file_transfer.send_file_async(src)

    def test_ec2_empty_file_zero_bytes(self):
        """EC2: File rỗng 0 byte -> không lỗi chia cho 0."""
        empty_src = os.path.join(self.tmp.name, "empty.txt")
        open(empty_src, "wb").close()

        c, s = make_tcp_pair()
        try:
            t = threading.Thread(target=file_transfer._send_file, args=(empty_src, c))
            t.start()
            frame = protocol.recv_frame(s)
            self.assertEqual(frame, ("FILE", "empty.txt", 0))
            file_transfer.receive_file(s, frame[1], frame[2])
            t.join(timeout=5)
        finally:
            c.close()
            s.close()

        self.assertEqual(os.path.getsize(os.path.join(config.DOWNLOAD_DIR, "empty.txt")), 0)

    def test_ec3_path_traversal_protection(self):
        """EC3: Chống đường dẫn lạ (Path Traversal ../../)."""
        c, s = make_tcp_pair()
        try:
            c.sendall(b"safe")
            c.close()
            file_transfer.receive_file(s, "../../evil.txt", 4)
        finally:
            s.close()

        self.assertTrue(os.path.isfile(os.path.join(config.DOWNLOAD_DIR, "evil.txt")))

    def test_ec4_negative_size_rejected(self):
        """EC4: Size âm bị từ chối."""
        c, s = make_tcp_pair()
        try:
            file_transfer.receive_file(s, "bad.bin", -50)
        finally:
            c.close()
            s.close()

        self.assertFalse(os.path.exists(os.path.join(config.DOWNLOAD_DIR, "bad.bin")))

    def test_ec5_interrupted_transfer_deletes_partial_file(self):
        """EC5: Ngắt kết nối giữa chừng -> tự xóa file tải dở."""
        c, s = make_tcp_pair()
        try:
            c.sendall(b"12345")
            c.close()
            file_transfer.receive_file(s, "broken.bin", 5000)
        finally:
            s.close()

        self.assertFalse(os.path.exists(os.path.join(config.DOWNLOAD_DIR, "broken.bin")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
