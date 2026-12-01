import sys
import types
from unittest.mock import MagicMock, patch

# --- Giả lập các module của A & B trước khi import commands ---
mock_protocol = types.ModuleType("protocol")
mock_udp = types.ModuleType("udp_discovery")
mock_tcp = types.ModuleType("tcp_chat")

mock_udp.list_peers = MagicMock(return_value=[])
mock_udp.set_status = MagicMock(return_value=True)
mock_tcp.open_chat = MagicMock(return_value=True)
mock_tcp.send_text = MagicMock(return_value=True)
mock_tcp.leave_chat = MagicMock(return_value=None)

sys.modules["protocol"] = mock_protocol
sys.modules["udp_discovery"] = mock_udp
sys.modules["tcp_chat"] = mock_tcp

import commands
import file_transfer
import ui


def test_plain_text():
    """TC1: Văn bản thường gửi qua tcp_chat.send_text."""
    mock_tcp.send_text.reset_mock()
    assert commands.dispatch("Xin chao Minh") is True
    mock_tcp.send_text.assert_called_once_with("Xin chao Minh")
    print("[PASS] TC1: Văn bản thường gọi tcp_chat.send_text")


def test_list_peers():
    """TC2: /list hiển thị danh sách peer từ udp_discovery.list_peers()."""
    mock_udp.list_peers.return_value = [
        (1, "Minh", "192.168.1.12", "online"),
        (2, "Lan", "192.168.1.15", "away"),
    ]
    with patch.object(ui, "show_message") as mock_show:
        assert commands.dispatch("/list") is True
    printed = mock_show.call_args[0][0]
    assert "1. Minh" in printed and "192.168.1.12" in printed and "online" in printed
    assert "2. Lan" in printed and "away" in printed
    print("[PASS] TC2: /list in đúng danh sách peer")


def test_standard_commands():
    """TC3: Các lệnh chuẩn /chat, /send, /leave, /status, /help, /quit."""
    mock_tcp.open_chat.reset_mock()
    mock_tcp.leave_chat.reset_mock()
    mock_udp.set_status.reset_mock()

    with patch.object(file_transfer, "send_file_async") as mock_send, \
         patch.object(ui, "show_message") as mock_show:
        assert commands.dispatch("/chat Minh") is True
        mock_tcp.open_chat.assert_called_once_with("Minh")

        assert commands.dispatch("/send demo.bin") is True
        mock_send.assert_called_once_with("demo.bin")

        assert commands.dispatch("/leave") is True
        mock_tcp.leave_chat.assert_called_once()

        assert commands.dispatch("/status away") is True
        mock_udp.set_status.assert_called_once_with("away")

        assert commands.dispatch("/help") is True
        mock_show.assert_called_with(commands.HELP)

        assert commands.dispatch("/quit") is False
    print("[PASS] TC3: /chat, /send, /leave, /status, /help, /quit hoạt động đúng")


def test_list_empty():
    """EC1: /list khi không có ai online."""
    mock_udp.list_peers.return_value = []
    with patch.object(ui, "show_message") as mock_show:
        assert commands.dispatch("/list") is True
    mock_show.assert_called_once_with("[*] No online users.")
    print("[PASS] EC1: /list khi rỗng báo No online users")


def test_invalid_commands():
    """EC2: Lệnh sai, thiếu tham số, trạng thái không hợp lệ -> báo lỗi, không thoát."""
    bad_inputs = ["/abc", "/chat", "/chat   ", "/send", "/status", "/status busy"]
    for line in bad_inputs:
        with patch.object(ui, "show_message") as mock_show:
            assert commands.dispatch(line) is True
        mock_show.assert_called_once_with("[!] Invalid command. Type /help")
    print("[PASS] EC2: Lệnh sai / thiếu tham số báo Invalid command")


if __name__ == "__main__":
    test_plain_text()
    test_list_peers()
    test_standard_commands()
    test_list_empty()
    test_invalid_commands()
    print("\nHoàn tất 5/5 test cho commands.py!")
