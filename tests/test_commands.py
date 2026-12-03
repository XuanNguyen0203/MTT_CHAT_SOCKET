import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import commands
import file_transfer
import tcp_chat
import udp_discovery
import ui


class TestCommands(unittest.TestCase):
    def test_plain_text(self):
        """TC1: Văn bản thường gửi qua tcp_chat.send_text."""
        with patch.object(tcp_chat, "send_text", return_value=True) as mock_send:
            self.assertTrue(commands.dispatch("Xin chao Minh"))
            mock_send.assert_called_once_with("Xin chao Minh")

    def test_list_peers(self):
        """TC2: /list hiển thị danh sách peer từ udp_discovery.list_peers()."""
        fake_peers = [
            (1, "Minh", "192.168.1.12", "online"),
            (2, "Lan", "192.168.1.15", "away"),
        ]
        with patch.object(udp_discovery, "list_peers", return_value=fake_peers), \
             patch.object(ui, "show_message") as mock_show:
            self.assertTrue(commands.dispatch("/list"))
        printed = mock_show.call_args[0][0]
        self.assertIn("1. Minh", printed)
        self.assertIn("192.168.1.12", printed)
        self.assertIn("online", printed)
        self.assertIn("2. Lan", printed)
        self.assertIn("away", printed)

    def test_standard_commands(self):
        """TC3: Các lệnh chuẩn /chat, /send, /leave, /status, /help, /quit."""
        with patch.object(tcp_chat, "open_chat", return_value=True) as mock_open, \
             patch.object(tcp_chat, "leave_chat", return_value=None) as mock_leave, \
             patch.object(udp_discovery, "set_status", return_value=True) as mock_status, \
             patch.object(file_transfer, "send_file_async") as mock_send_file, \
             patch.object(ui, "show_message") as mock_show:
            self.assertTrue(commands.dispatch("/chat Minh"))
            mock_open.assert_called_once_with("Minh")

            self.assertTrue(commands.dispatch("/send demo.bin"))
            mock_send_file.assert_called_once_with("demo.bin")

            self.assertTrue(commands.dispatch("/leave"))
            mock_leave.assert_called_once()

            self.assertTrue(commands.dispatch("/status away"))
            mock_status.assert_called_once_with("away")

            self.assertTrue(commands.dispatch("/help"))
            mock_show.assert_called_with(commands.HELP)

            self.assertFalse(commands.dispatch("/quit"))

    def test_list_empty(self):
        """EC1: /list khi không có ai online."""
        with patch.object(udp_discovery, "list_peers", return_value=[]), \
             patch.object(ui, "show_message") as mock_show:
            self.assertTrue(commands.dispatch("/list"))
        mock_show.assert_called_once_with("[*] No online users.")

    def test_invalid_commands(self):
        """EC2: Lệnh sai, thiếu tham số, trạng thái không hợp lệ -> báo lỗi, không thoát."""
        bad_inputs = ["/abc", "/chat", "/chat   ", "/send", "/status", "/status busy"]
        for line in bad_inputs:
            with patch.object(ui, "show_message") as mock_show:
                self.assertTrue(commands.dispatch(line))
            mock_show.assert_called_once_with("[!] Invalid command. Type /help")


if __name__ == "__main__":
    unittest.main(verbosity=2)
