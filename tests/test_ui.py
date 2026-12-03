import io
import os
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import ui


class TestUI(unittest.TestCase):
    def setUp(self):
        ui.buffer = ""

    def tearDown(self):
        ui.buffer = ""

    def test_show_message_keeps_buffer(self):
        """TC1: Tin nhắn mới in lên trên và giữ nguyên chữ đang gõ dở."""
        ui.buffer = "dang go do"
        fake_out = io.StringIO()
        with patch.object(sys, "stdout", fake_out):
            ui.show_message("[Minh]: Xin chao")

        out = fake_out.getvalue()
        self.assertIn(ui.CLEAR_LINE, out)
        self.assertIn("[Minh]: Xin chao\n", out)
        self.assertTrue(out.endswith(ui.PROMPT + "dang go do"))

    def test_show_progress_inline_and_done(self):
        """TC2: show_progress(done=False) cập nhật tại chỗ; done=True xuống dòng vẽ lại prompt."""
        ui.buffer = "abc"
        fake_out = io.StringIO()
        with patch.object(sys, "stdout", fake_out):
            ui.show_progress("Sending a.bin: 50%", done=False)
            mid = fake_out.getvalue()
            ui.show_progress("Sending a.bin: 100%", done=True)
            end = fake_out.getvalue()

        self.assertNotIn("\n", mid)
        self.assertIn("Sending a.bin: 50%", mid)
        self.assertTrue(end.endswith("Sending a.bin: 100%\n" + ui.PROMPT + "abc"))

    def test_multithread_show_message(self):
        """EC1: Nhiều luồng gọi show_message đồng thời không lỗi, không mất tin."""
        fake_out = io.StringIO()
        errors = []

        def worker(tid):
            try:
                for i in range(10):
                    ui.show_message(f"T{tid}-M{i}")
            except Exception as e:
                errors.append(e)

        with patch.object(sys, "stdout", fake_out):
            threads = [threading.Thread(target=worker, args=(t,)) for t in range(5)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        self.assertFalse(errors)
        out = fake_out.getvalue()
        for tid in range(5):
            for i in range(10):
                self.assertIn(f"T{tid}-M{i}\n", out)

    def test_input_loop_basic_and_edge_keys(self):
        """EC2: Backspace lúc rỗng, phím None, tiếng Việt có dấu, Enter trống, Ctrl+C."""
        keys = iter([
            "\b", None,                          # Backspace khi rỗng + phím đặc biệt -> bỏ qua
            " ", "\r",                           # Enter trống -> không gọi on_line
            "C", "h", "à", "o", "x", "\b", "\n", # Gõ "Chào" + xóa 'x' + Enter
            "\x03",                              # Ctrl+C -> thoát
        ])
        lines = []
        restored = []

        with patch.object(sys, "stdout", io.StringIO()), \
             patch.object(ui, "get_key", side_effect=lambda: next(keys)), \
             patch.object(ui, "setup_terminal", return_value="OLD"), \
             patch.object(ui, "restore_terminal", side_effect=lambda s: restored.append(s)):
            ui.input_loop(lambda line: lines.append(line) or True)

        self.assertEqual(lines, ["Chào"])
        self.assertEqual(restored, ["OLD"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
