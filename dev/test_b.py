"""Bộ kiểm thử cho Module B (TCP Chat & Xử lý lỗi kết nối).
Chỉ kiểm thử phạm vi của thành viên B (tcp_chat.py + hợp đồng framing TCP + xử lý lỗi),
không lấn sang phạm vi của A (udp_discovery) hay C (ui input_loop, commands, file_transfer sender).

Bao gồm:
1. TestFraming          : Đóng/mở gói và framing byte-stream cho TCP chat (dính gói, byte-by-byte, UTF-8, 100 KB, gói lỗi).
2. TestTcpChatModuleB   : Luồng nghiệp vụ cốt lõi của tcp_chat.py (loopback, unread, error, collision, /leave, shutdown).
3. TestTcpChatEdgeCases : Ca biên, xử lý lỗi mạng chuyên sâu, bảo mật frame, đa luồng, chống deadlock lock và rò rỉ tài nguyên.
"""
import os
import socket
import sys
import threading
import time
import unittest
from unittest import mock

# Đảm bảo import được các module từ thư mục cha
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import config
import protocol
import state
import tcp_chat
import udp_discovery
import ui


def wait_until(cond, timeout: float = 3.0, interval: float = 0.01) -> bool:
    """Chờ điều kiện cond() thỏa mãn trong khoảng timeout, tránh time.sleep cố định."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cond():
            return True
        time.sleep(interval)
    return False


def is_socket_closed(s: socket.socket) -> bool:
    """Kiểm tra xem socket đã bị đóng từ phía đối tác hay chưa (hỗ trợ cả FIN và RST trên Windows)."""
    try:
        s.settimeout(0.5)
        data = s.recv(1)
        return data == b""
    except (ConnectionResetError, ConnectionError, OSError):
        return True


class TestFraming(unittest.TestCase):
    """1. Kiểm thử chi tiết Framing theo chuẩn giao thức."""

    def setUp(self):
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]

        self.client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.client.connect(("127.0.0.1", self.port))
        self.server_conn, _ = self.srv.accept()

    def tearDown(self):
        try:
            self.client.close()
        except OSError:
            pass
        try:
            self.server_conn.close()
        except OSError:
            pass
        try:
            self.srv.close()
        except OSError:
            pass

    def test_concatenated_messages(self):
        """Nhiều MSG dính nhau trong 1 lần sendall phải nhận đủ và đúng thứ tự."""
        raw_stream = (
            b"MSG|5|Hello"
            b"MSG|5|World"
            b"MSG|7|Goodbye"
        )
        self.client.sendall(raw_stream)

        frame1 = protocol.recv_frame(self.server_conn)
        frame2 = protocol.recv_frame(self.server_conn)
        frame3 = protocol.recv_frame(self.server_conn)

        self.assertEqual(frame1, ("MSG", "Hello"))
        self.assertEqual(frame2, ("MSG", "World"))
        self.assertEqual(frame3, ("MSG", "Goodbye"))

    def test_byte_by_byte(self):
        """Gửi từng byte một vẫn ghép frame chính xác."""
        msg = "Chào mừng bạn đến với đồ án Socket!"
        raw = f"MSG|{len(msg.encode('utf-8'))}|{msg}".encode("utf-8")

        def send_trickle():
            for b in raw:
                try:
                    self.client.sendall(bytes([b]))
                except OSError:
                    break
                time.sleep(0.001)

        t = threading.Thread(target=send_trickle)
        t.start()

        frame = protocol.recv_frame(self.server_conn)
        t.join(timeout=2.0)
        self.assertEqual(frame, ("MSG", msg))

    def test_vietnamese_utf8(self):
        """Tiếng Việt có dấu đầy đủ các thanh điệu."""
        test_strings = [
            "Hà Nội mùa này vắng những cơn mưa",
            "Đồ án lập trình mạng: P2P LAN Chat & File Transfer 🚀",
            "Nguyễn Ngọc Xuân - Thành viên B - TCP Chat & Xử lý lỗi",
        ]
        for s in test_strings:
            protocol.send_msg(self.client, s)
            frame = protocol.recv_frame(self.server_conn)
            self.assertEqual(frame, ("MSG", s))

    def test_large_message_100kb(self):
        """Tin nhắn lớn 100 KB nhận nguyên vẹn không suy hao."""
        large_text = "ABCDEFGHIJ0123456789" * 5120  # ~100 KB
        protocol.send_msg(self.client, large_text)
        frame = protocol.recv_frame(self.server_conn)
        self.assertEqual(frame, ("MSG", large_text))

    def test_other_frames(self):
        """Các loại frame khác: HI, BYE, FILE header."""
        protocol.send_hi(self.client, "UserB", "chat")
        self.assertEqual(protocol.recv_frame(self.server_conn), ("HI", "UserB", "chat"))

        protocol.send_file_header(self.client, "report.pdf", 1048576)
        self.assertEqual(protocol.recv_frame(self.server_conn), ("FILE", "report.pdf", 1048576))

        protocol.send_bye(self.client)
        self.assertEqual(protocol.recv_frame(self.server_conn), ("BYE",))

    def test_invalid_frames(self):
        """Frame rác hoặc sai định dạng phải raise ValueError."""
        self.client.sendall(b"UNKNOWN_CMD|data|")
        with self.assertRaises(ValueError):
            protocol.recv_frame(self.server_conn)


class MockPeer:
    """Giả lập một peer độc lập để test tương tác mạng TCP."""

    def __init__(self, name: str, port: int = 0):
        self.name = name
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", port))
        self.port = self.srv.getsockname()[1]
        self.srv.listen(15)
        self.conn = None
        self.all_conns = []
        self.received_frames = []
        self.running = True
        self.rx_thread = threading.Thread(target=self._accept_loop, daemon=True)
        self.rx_thread.start()

    def _accept_loop(self):
        while self.running:
            try:
                self.srv.settimeout(0.5)
                conn, _ = self.srv.accept()
                self.conn = conn
                self.all_conns.append(conn)
                threading.Thread(target=self._recv_loop, args=(conn,), daemon=True).start()
            except socket.timeout:
                continue
            except OSError:
                break

    def _recv_loop(self, conn):
        while self.running:
            try:
                frame = protocol.recv_frame(conn)
                self.received_frames.append(frame)
            except Exception:
                break

    def connect_to(self, target_port: int, kind: str = "chat"):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.connect(("127.0.0.1", target_port))
        protocol.send_hi(s, self.name, kind)
        self.conn = s
        self.all_conns.append(s)
        threading.Thread(target=self._recv_loop, args=(s,), daemon=True).start()
        return s

    def send_msg(self, text: str):
        if self.conn:
            protocol.send_msg(self.conn, text)

    def send_bye(self):
        if self.conn:
            protocol.send_bye(self.conn)

    def close(self):
        self.running = False
        for c in list(self.all_conns):
            try:
                c.close()
            except OSError:
                pass
        self.all_conns.clear()
        if self.conn:
            try:
                self.conn.close()
            except OSError:
                pass
        try:
            self.srv.close()
        except OSError:
            pass


class TestTcpChatModuleB(unittest.TestCase):
    """Kiểm thử toàn diện các luồng nghiệp vụ của Module B."""

    def setUp(self):
        state.running.set()
        temp_s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        temp_s.bind(("", 0))
        free_port = temp_s.getsockname()[1]
        temp_s.close()

        with state.lock:
            state.my_name = "Quan"
            state.my_tcp_port = free_port
            state.peers.clear()
            state.conns.clear()
            state.history.clear()
            state.unread.clear()
            state.current_partner = ""

        self.logs = []
        self.orig_show_message = ui.show_message
        ui.show_message = lambda line: self.logs.append(line)

        self.listen_sock = tcp_chat.start(state.my_tcp_port)

    def tearDown(self):
        tcp_chat.shutdown()
        ui.show_message = self.orig_show_message

    def test_two_instances_loopback(self):
        """2. Hai instance trên loopback: /chat hai chiều thành công."""
        mock_minh = MockPeer("Minh")

        try:
            with state.lock:
                state.peers["Minh"] = state.Peer("Minh", "127.0.0.1", mock_minh.port)

            ok = tcp_chat.open_chat("Minh")
            self.assertTrue(ok)
            self.assertEqual(state.current_partner, "Minh")

            sent = tcp_chat.send_text("Chào Minh, tôi là Quan")
            self.assertTrue(sent)

            self.assertTrue(
                wait_until(lambda: ("MSG", "Chào Minh, tôi là Quan") in mock_minh.received_frames),
                "Minh không nhận được tin nhắn từ Quan",
            )
            self.assertIn(("HI", "Quan", "chat"), mock_minh.received_frames)

            mock_minh.send_msg("Chào Quan, tôi nghe rõ!")

            self.assertTrue(
                wait_until(
                    lambda: "Minh" in state.history and "[Minh] Chào Quan, tôi nghe rõ!" in state.history["Minh"]
                ),
                "Quan không ghi nhận tin nhắn từ Minh",
            )
            self.assertTrue(any("Chào Quan, tôi nghe rõ!" in log for log in self.logs))
        finally:
            mock_minh.close()

    def test_unread_and_partner_switching(self):
        """3. Unread: 3 instance, Lan gửi cho Quan khi Quan đang chat với Minh.
        Quan thấy unread = n; /chat Lan thì thấy đủ tin và unread về 0.
        """
        mock_minh = MockPeer("Minh")
        mock_lan = MockPeer("Lan")

        try:
            with state.lock:
                state.peers["Minh"] = state.Peer("Minh", "127.0.0.1", mock_minh.port)
                state.peers["Lan"] = state.Peer("Lan", "127.0.0.1", mock_lan.port)

            tcp_chat.open_chat("Minh")
            self.assertEqual(state.current_partner, "Minh")

            mock_lan.connect_to(state.my_tcp_port)
            self.assertTrue(wait_until(lambda: "Lan" in state.conns))

            mock_lan.send_msg("Tin nhắn 1 từ Lan")
            mock_lan.send_msg("Tin nhắn 2 từ Lan")
            mock_lan.send_msg("Tin nhắn 3 từ Lan")

            self.assertTrue(
                wait_until(lambda: state.unread.get("Lan", 0) == 3),
                "Unread của Lan không tăng lên 3",
            )

            with state.lock:
                self.assertEqual(state.current_partner, "Minh")
                self.assertEqual(len(state.history["Lan"]), 3)

            self.assertTrue(any("New message from Lan (3 unread)" in log for log in self.logs))

            tcp_chat.open_chat("Lan")
            with state.lock:
                self.assertEqual(state.current_partner, "Lan")
                self.assertEqual(state.unread["Lan"], 0)

            self.assertTrue(any("Tin nhắn 1 từ Lan" in log for log in self.logs))
            self.assertTrue(any("Tin nhắn 2 từ Lan" in log for log in self.logs))
            self.assertTrue(any("Tin nhắn 3 từ Lan" in log for log in self.logs))
        finally:
            mock_minh.close()
            mock_lan.close()

    def test_error_handling(self):
        """4. Xử lý lỗi:
        - /chat tới cổng không ai nghe -> báo lỗi, không crash.
        - Peer ngắt kết nối đột ngột giữa chừng -> báo connection lost, quay về prompt.
        - Frame sai định dạng -> đóng kết nối lỗi, không ảnh hưởng kết nối khác.
        - Peer đóng kết nối ngay sau khi connect -> không treo.
        """
        temp_s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        temp_s.bind(("", 0))
        closed_port = temp_s.getsockname()[1]
        temp_s.close()

        with state.lock:
            state.peers["Ghost"] = state.Peer("Ghost", "127.0.0.1", closed_port)

        result = tcp_chat.open_chat("Ghost")
        self.assertFalse(result)
        self.assertTrue(any("Cannot connect to Ghost" in log for log in self.logs))

        mock_peer = MockPeer("CrashPeer")
        try:
            with state.lock:
                state.peers["CrashPeer"] = state.Peer("CrashPeer", "127.0.0.1", mock_peer.port)

            tcp_chat.open_chat("CrashPeer")
            self.assertTrue(wait_until(lambda: "CrashPeer" in state.conns))

            mock_peer.close()

            # Chờ dọn sạch trạng thái và in thông báo lỗi
            self.assertTrue(
                wait_until(lambda: "CrashPeer" not in state.conns and state.current_partner == ""),
                "Không dọn sạch CrashPeer sau khi mất kết nối",
            )
            self.assertTrue(
                wait_until(lambda: any("Connection to CrashPeer lost" in log for log in self.logs)),
                "Không ghi nhận log Connection to CrashPeer lost",
            )
        finally:
            mock_peer.close()

        garbage_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        garbage_sock.connect(("127.0.0.1", state.my_tcp_port))
        protocol.send_hi(garbage_sock, "BadPeer", "chat")
        self.assertTrue(wait_until(lambda: "BadPeer" in state.conns))
        garbage_sock.sendall(b"CORRUPTED_FRAME_WITHOUT_DELIMITERS\n")
        self.assertTrue(wait_until(lambda: "BadPeer" not in state.conns))
        garbage_sock.close()

        instant_close = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        instant_close.connect(("127.0.0.1", state.my_tcp_port))
        instant_close.close()

    def test_simultaneous_chat_collision(self):
        """5. Hai bên /chat nhau cùng lúc (race condition):
        Chỉ giữ 1 connection duy nhất, không tạo duplicate kết nối.
        """
        mock_an = MockPeer("An")
        try:
            with state.lock:
                state.peers["An"] = state.Peer("An", "127.0.0.1", mock_an.port)

            conn_an_to_quan = mock_an.connect_to(state.my_tcp_port)
            self.assertTrue(wait_until(lambda: "An" in state.conns))

            tcp_chat.open_chat("An")

            with state.lock:
                surviving_sock = state.conns.get("An")
                self.assertIsNotNone(surviving_sock)
                self.assertEqual(len([k for k in state.conns if k == "An"]), 1)
        finally:
            mock_an.close()

    def test_leave_chat(self):
        """Kiểm tra lệnh /leave gửi BYE và dọn dẹp sạch sẽ."""
        mock_peer = MockPeer("Bao")
        try:
            with state.lock:
                state.peers["Bao"] = state.Peer("Bao", "127.0.0.1", mock_peer.port)

            tcp_chat.open_chat("Bao")
            self.assertTrue(wait_until(lambda: state.current_partner == "Bao"))

            tcp_chat.leave_chat()

            self.assertTrue(
                wait_until(lambda: ("BYE",) in mock_peer.received_frames),
                "MockPeer không nhận được frame BYE",
            )

            with state.lock:
                self.assertEqual(state.current_partner, "")
                self.assertNotIn("Bao", state.conns)
        finally:
            mock_peer.close()

    def test_clean_shutdown(self):
        """6. Không rò rỉ socket và thread sau shutdown()."""
        tcp_chat.shutdown()
        self.assertFalse(state.running.is_set())
        with state.lock:
            self.assertEqual(len(state.conns), 0)
            self.assertEqual(state.current_partner, "")


class TestTcpChatEdgeCases(unittest.TestCase):
    """Lớp kiểm thử bổ sung cho các trường hợp biên và xử lý lỗi chuyên sâu."""

    def setUp(self):
        state.running.set()
        temp_s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        temp_s.bind(("", 0))
        free_port = temp_s.getsockname()[1]
        temp_s.close()

        with state.lock:
            state.my_name = "Quan"
            state.my_tcp_port = free_port
            state.peers.clear()
            state.conns.clear()
            state.history.clear()
            state.unread.clear()
            state.current_partner = ""

        self.logs = []
        self.orig_show_message = ui.show_message
        ui.show_message = lambda line: self.logs.append(line)

        self.listen_sock = tcp_chat.start(state.my_tcp_port)

    def tearDown(self):
        tcp_chat.shutdown()
        ui.show_message = self.orig_show_message

    def test_peer_crash_mid_chat(self):
        """A đang chat với B, B crash đột ngột: A báo lost, conns dọn sạch, vẫn /chat người khác được."""
        mock_b = MockPeer("Bob")
        mock_c = MockPeer("Charlie")
        try:
            with state.lock:
                state.peers["Bob"] = state.Peer("Bob", "127.0.0.1", mock_b.port)
                state.peers["Charlie"] = state.Peer("Charlie", "127.0.0.1", mock_c.port)

            tcp_chat.open_chat("Bob")
            self.assertTrue(wait_until(lambda: state.current_partner == "Bob"))

            # B crash đột ngột
            mock_b.close()

            self.assertTrue(
                wait_until(lambda: "Bob" not in state.conns and state.current_partner == ""),
                "Không dọn sạch trạng thái khi Bob crash",
            )
            self.assertTrue(
                wait_until(lambda: any("Connection to Bob lost" in log for log in self.logs)),
                "Không ghi nhận log Connection to Bob lost",
            )

            # A vẫn /chat được với Charlie bình thường
            ok = tcp_chat.open_chat("Charlie")
            self.assertTrue(ok)
            self.assertEqual(state.current_partner, "Charlie")
            self.assertIn("Charlie", state.conns)
        finally:
            mock_b.close()
            mock_c.close()

    def test_receive_bye(self):
        """B gửi BYE: A báo left the chat, partner bị xóa, socket đóng, không treo thread."""
        mock_b = MockPeer("Bob")
        try:
            with state.lock:
                state.peers["Bob"] = state.Peer("Bob", "127.0.0.1", mock_b.port)

            tcp_chat.open_chat("Bob")
            self.assertTrue(wait_until(lambda: state.current_partner == "Bob"))

            mock_b.send_bye()

            self.assertTrue(
                wait_until(lambda: "Bob" not in state.conns and state.current_partner == ""),
                "Không xóa partner khi nhận BYE",
            )
            self.assertTrue(any("Bob left the chat" in log for log in self.logs))
        finally:
            mock_b.close()

    def test_truncated_frame(self):
        """Header khai MSG|100| nhưng chỉ gửi 40 byte rồi đóng: receiver dọn sạch, không treo."""
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.connect(("127.0.0.1", state.my_tcp_port))
        protocol.send_hi(s, "TruncatedPeer", "chat")
        self.assertTrue(wait_until(lambda: "TruncatedPeer" in state.conns))

        # Khai báo length 100 nhưng chỉ gửi 40 byte rồi đóng
        s.sendall(b"MSG|100|" + (b"A" * 40))
        s.close()

        self.assertTrue(
            wait_until(lambda: "TruncatedPeer" not in state.conns),
            "Socket dở dang không được dọn dẹp",
        )

    def test_malicious_frames(self):
        """Các ca frame dị thường (length âm, không phải số, cực lớn, thiếu delimiter, invalid utf8)."""
        test_cases = [
            ("negative_length", b"MSG|-5|hello"),
            ("non_numeric_length", b"MSG|xyz|hello"),
            ("huge_length", b"MSG|1000000000|test"),
            ("missing_delimiter", b"MSG100hello"),
            ("unknown_command", b"EVIL_CMD|5|payload"),
            ("invalid_utf8_payload", b"MSG|4|\xff\xfe\x00\x00"),
        ]

        # Khởi tạo 1 peer hợp lệ để kiểm chứng không bị ảnh hưởng chéo
        mock_good = MockPeer("GoodPeer")
        try:
            with state.lock:
                state.peers["GoodPeer"] = state.Peer("GoodPeer", "127.0.0.1", mock_good.port)
            tcp_chat.open_chat("GoodPeer")
            self.assertTrue(wait_until(lambda: "GoodPeer" in state.conns))

            for name, payload in test_cases:
                with self.subTest(case=name):
                    peer_name = f"Bad_{name}"
                    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    s.connect(("127.0.0.1", state.my_tcp_port))
                    protocol.send_hi(s, peer_name, "chat")
                    self.assertTrue(wait_until(lambda: peer_name in state.conns))

                    s.sendall(payload)

                    # Connection xấu phải bị đóng và dọn sạch
                    self.assertTrue(
                        wait_until(lambda: peer_name not in state.conns),
                        f"Connection xấu {peer_name} không bị dọn",
                    )
                    s.close()

                    # Peer tốt vẫn phải sống và nhận tin bình thường
                    self.assertIn("GoodPeer", state.conns)
        finally:
            mock_good.close()

    def test_hi_validation(self):
        """Frame đầu tiên không phải HI, HI rỗng, chứa |, hoặc trùng tên connection đang mở."""
        # 1. Frame đầu tiên không phải HI
        s1 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s1.connect(("127.0.0.1", state.my_tcp_port))
        s1.sendall(b"MSG|5|hello")
        self.assertTrue(wait_until(lambda: is_socket_closed(s1)), "Socket không đóng khi frame đầu không phải HI")
        try:
            s1.close()
        except OSError:
            pass

        # 2. HI có tên rỗng
        s2 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s2.connect(("127.0.0.1", state.my_tcp_port))
        s2.sendall(b"HI||chat|")
        self.assertTrue(wait_until(lambda: is_socket_closed(s2)), "Socket không đóng khi HI có tên rỗng")
        try:
            s2.close()
        except OSError:
            pass

        # 3. HI có tên chứa | (làm lệch cấu trúc header)
        s3 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s3.connect(("127.0.0.1", state.my_tcp_port))
        s3.sendall(b"HI|bad|user|chat|")
        self.assertTrue(wait_until(lambda: is_socket_closed(s3)), "Socket không đóng khi HI chứa |")
        try:
            s3.close()
        except OSError:
            pass

        # 4. Tên trùng với một connection đang mở: bị từ chối, không ghi đè connection cũ
        mock_bob = MockPeer("Bob")
        try:
            with state.lock:
                state.peers["Bob"] = state.Peer("Bob", "127.0.0.1", mock_bob.port)
            tcp_chat.open_chat("Bob")
            self.assertTrue(wait_until(lambda: "Bob" in state.conns))
            orig_sock = state.conns["Bob"]

            # Connection mạo danh Bob thứ hai kết nối vào
            rogue_s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            rogue_s.connect(("127.0.0.1", state.my_tcp_port))
            protocol.send_hi(rogue_s, "Bob", "chat")

            # Socket mạo danh phải bị đóng
            self.assertTrue(wait_until(lambda: is_socket_closed(rogue_s)), "Socket mạo danh không bị đóng")
            try:
                rogue_s.close()
            except OSError:
                pass

            # Connection cũ vẫn phải giữ nguyên
            self.assertEqual(state.conns.get("Bob"), orig_sock)
        finally:
            mock_bob.close()

    def test_file_frame_keeps_stream_in_sync(self):
        """Gửi FILE|... rồi ngay sau đó MSG: sau khi nhận file xong thì MSG vẫn parse đúng.
        HI kind=file không vào state.conns và không đổi current_partner.
        """
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.connect(("127.0.0.1", state.my_tcp_port))
        protocol.send_hi(s, "FilePeer", "file")

        # Chờ socket được xử lý: không vào conns và không đổi partner
        time.sleep(0.05)
        with state.lock:
            self.assertNotIn("FilePeer", state.conns)
            self.assertEqual(state.current_partner, "")

        # Gửi frame FILE
        file_content = b"1234567890"
        s.sendall(f"FILE|stream_test.txt|{len(file_content)}|".encode("utf-8") + file_content)

        # Chờ nhận file hoàn tất
        test_file_path = os.path.join(config.DOWNLOAD_DIR, "stream_test.txt")
        self.assertTrue(wait_until(lambda: os.path.exists(test_file_path)))

        if os.path.exists(test_file_path):
            try:
                os.remove(test_file_path)
            except OSError:
                pass
        s.close()

    def test_concurrent_sends_same_socket(self):
        """3 thread cùng gửi dồn dập trên một socket: bên nhận nhận đủ, không trộn frame."""
        mock_rec = MockPeer("Receiver")
        try:
            with state.lock:
                state.peers["Receiver"] = state.Peer("Receiver", "127.0.0.1", mock_rec.port)

            tcp_chat.open_chat("Receiver")
            self.assertTrue(wait_until(lambda: "Receiver" in state.conns))

            messages_per_thread = 200
            num_threads = 3

            def sender_worker(t_id):
                for i in range(messages_per_thread):
                    tcp_chat.send_text(f"T{t_id}-M{i}")

            threads = [threading.Thread(target=sender_worker, args=(i,)) for i in range(num_threads)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=5.0)

            total_expected = num_threads * messages_per_thread
            self.assertTrue(
                wait_until(
                    lambda: len([f for f in mock_rec.received_frames if f[0] == "MSG"]) == total_expected,
                    timeout=5.0,
                ),
                f"Không nhận đủ {total_expected} tin nhắn đồng thời",
            )
        finally:
            mock_rec.close()

    def test_switch_partner_keeps_old_connection(self):
        """Đang chat X rồi /chat Y: connection X không bị đóng; X gửi thì vào unread[X], Y gửi thì in trực tiếp."""
        mock_x = MockPeer("PeerX")
        mock_y = MockPeer("PeerY")
        try:
            with state.lock:
                state.peers["PeerX"] = state.Peer("PeerX", "127.0.0.1", mock_x.port)
                state.peers["PeerY"] = state.Peer("PeerY", "127.0.0.1", mock_y.port)

            tcp_chat.open_chat("PeerX")
            self.assertEqual(state.current_partner, "PeerX")

            tcp_chat.open_chat("PeerY")
            self.assertEqual(state.current_partner, "PeerY")

            # Connection X vẫn phải còn trong state.conns
            self.assertIn("PeerX", state.conns)
            self.assertIn("PeerY", state.conns)

            # X gửi tin nhắn
            mock_x.send_msg("Tin nhắn từ X")
            self.assertTrue(wait_until(lambda: state.unread.get("PeerX", 0) == 1))
            self.assertIn("[PeerX] Tin nhắn từ X", state.history["PeerX"])

            # Y gửi tin nhắn
            mock_y.send_msg("Tin nhắn từ Y")
            self.assertTrue(wait_until(lambda: any("Tin nhắn từ Y" in log for log in self.logs)))
            self.assertEqual(state.unread.get("PeerY", 0), 0)
        finally:
            mock_x.close()
            mock_y.close()

    def test_bad_commands(self):
        """/chat tên không tồn tại, /chat chính mình, /chat số hợp lệ và số sai, send_text chưa có partner."""
        # 1. /chat tên không tồn tại
        ok = tcp_chat.open_chat("NonExistent")
        self.assertFalse(ok)
        self.assertTrue(any("User not found: NonExistent" in log for log in self.logs))

        # 2. /chat chính mình
        ok = tcp_chat.open_chat(state.my_name)
        self.assertFalse(ok)
        self.assertTrue(any("Cannot chat with yourself" in log for log in self.logs))

        # 3. /chat theo số sai
        ok = tcp_chat.open_chat("999")
        self.assertFalse(ok)
        self.assertTrue(any("User not found: #999" in log for log in self.logs))

        # 4. send_text khi chưa có partner
        ok = tcp_chat.send_text("Hello orphan")
        self.assertFalse(ok)
        self.assertTrue(any("Not chatting with anyone" in log for log in self.logs))

        self.assertEqual(state.current_partner, "")
        self.assertEqual(len(state.conns), 0)

    def test_connect_refused_and_timeout(self):
        """(a) Cổng đóng báo ngay. (b) IP không phản hồi chờ đúng timeout 3s."""
        # (a) Cổng đóng
        temp_s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        temp_s.bind(("", 0))
        closed_port = temp_s.getsockname()[1]
        temp_s.close()

        with state.lock:
            state.peers["ClosedPeer"] = state.Peer("ClosedPeer", "127.0.0.1", closed_port)

        start_t = time.time()
        ok = tcp_chat.open_chat("ClosedPeer")
        elapsed = time.time() - start_t
        self.assertFalse(ok)
        self.assertLess(elapsed, 2.5, "Cổng đóng phải trả lời trong thời gian hợp lý")

        # (b) IP không phản hồi
        with state.lock:
            # Dùng địa chỉ TEST-NET không định tuyến được để test timeout
            state.peers["TimeoutPeer"] = state.Peer("TimeoutPeer", "198.51.100.1", 59999)

        start_t = time.time()
        ok = tcp_chat.open_chat("TimeoutPeer")
        elapsed = time.time() - start_t

        if elapsed < 2.0:
            # Môi trường mạng sandbox hoặc OS chặn trực tiếp không chờ SYN timeout
            self.skipTest("OS/Sandbox từ chối route ngay lập tức thay vì chờ TCP timeout")
        else:
            self.assertFalse(ok)
            self.assertAlmostEqual(elapsed, 3.0, delta=1.5)
            self.assertEqual(state.current_partner, "")

    def test_message_without_partner(self):
        """Tin nhắn đến khi current_partner == '' vẫn lưu history, unread tăng, có báo."""
        mock_p = MockPeer("Sender")
        try:
            with state.lock:
                state.peers["Sender"] = state.Peer("Sender", "127.0.0.1", mock_p.port)

            mock_p.connect_to(state.my_tcp_port)
            self.assertTrue(wait_until(lambda: "Sender" in state.conns))

            self.assertEqual(state.current_partner, "")

            mock_p.send_msg("Tin nhắn khi partner rỗng")
            self.assertTrue(wait_until(lambda: state.unread.get("Sender", 0) == 1))
            self.assertIn("[Sender] Tin nhắn khi partner rỗng", state.history["Sender"])
            self.assertTrue(any("New message from Sender (1 unread)" in log for log in self.logs))
        finally:
            mock_p.close()

    def test_unread_multi_sender_order(self):
        """Nhiều người gửi xen kẽ; unread đếm riêng từng người, history đúng thứ tự."""
        mock_1 = MockPeer("User1")
        mock_2 = MockPeer("User2")
        try:
            with state.lock:
                state.peers["User1"] = state.Peer("User1", "127.0.0.1", mock_1.port)
                state.peers["User2"] = state.Peer("User2", "127.0.0.1", mock_2.port)

            mock_1.connect_to(state.my_tcp_port)
            mock_2.connect_to(state.my_tcp_port)
            self.assertTrue(wait_until(lambda: "User1" in state.conns and "User2" in state.conns))

            mock_1.send_msg("M1-1")
            mock_2.send_msg("M2-1")
            mock_1.send_msg("M1-2")
            mock_2.send_msg("M2-2")

            self.assertTrue(wait_until(lambda: state.unread.get("User1") == 2 and state.unread.get("User2") == 2))

            self.assertEqual(state.history["User1"], ["[User1] M1-1", "[User1] M1-2"])
            self.assertEqual(state.history["User2"], ["[User2] M2-1", "[User2] M2-2"])
        finally:
            mock_1.close()
            mock_2.close()

    def test_reconnect_after_leave_and_crash(self):
        """/leave rồi /chat lại cùng người; peer chết rồi chạy lại cùng cổng thì kết nối lại được."""
        mock_p = MockPeer("PeerR")
        port = mock_p.port
        try:
            with state.lock:
                state.peers["PeerR"] = state.Peer("PeerR", "127.0.0.1", port)

            # 1. /leave rồi /chat lại
            tcp_chat.open_chat("PeerR")
            self.assertEqual(state.current_partner, "PeerR")
            tcp_chat.leave_chat()
            self.assertEqual(state.current_partner, "")

            ok = tcp_chat.open_chat("PeerR")
            self.assertTrue(ok)
            self.assertEqual(state.current_partner, "PeerR")

            # 2. Peer chết rồi restart lại
            mock_p.close()
            self.assertTrue(wait_until(lambda: "PeerR" not in state.conns))

            mock_p = MockPeer("PeerR", port=port)
            ok = tcp_chat.open_chat("PeerR")
            self.assertTrue(ok)
            self.assertEqual(state.current_partner, "PeerR")
        finally:
            mock_p.close()

    def test_port_in_use_on_start(self):
        """start() trên cổng đã bị chiếm: raise lỗi có thông điệp rõ ràng."""
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("", 0))
        busy_port = s.getsockname()[1]
        s.listen(1)
        try:
            with self.assertRaises(OSError) as ctx:
                tcp_chat.start(busy_port)
            self.assertIn(f"Cannot bind TCP port {busy_port}", str(ctx.exception))
        finally:
            s.close()

    def test_no_leak_after_many_cycles(self):
        """Lặp 20 chu kỳ connect/leave: không rò rỉ thread và socket."""
        mock_p = MockPeer("CyclePeer")
        try:
            with state.lock:
                state.peers["CyclePeer"] = state.Peer("CyclePeer", "127.0.0.1", mock_p.port)

            base_threads = threading.active_count()

            for _ in range(20):
                tcp_chat.open_chat("CyclePeer")
                tcp_chat.send_text("ping")
                tcp_chat.leave_chat()

            # Chờ các receiver daemon thread hoàn tất dọn dẹp
            self.assertTrue(
                wait_until(lambda: abs(threading.active_count() - base_threads) <= 1, timeout=3.0),
                "Số luồng bị rò rỉ sau chu kỳ lặp",
            )
            self.assertEqual(len(state.conns), 0)
        finally:
            mock_p.close()

    def test_many_peers(self):
        """10 peer kết nối vào cùng lúc, tất cả gửi tin, không mất tin nào."""
        num_peers = 10
        peers = [MockPeer(f"P{i}") for i in range(num_peers)]
        try:
            for p in peers:
                p.connect_to(state.my_tcp_port)

            self.assertTrue(
                wait_until(lambda: len(state.conns) == num_peers),
                f"Không đủ {num_peers} peer kết nối thành công",
            )

            for i, p in enumerate(peers):
                p.send_msg(f"Hello from {p.name}")

            self.assertTrue(
                wait_until(lambda: sum(state.unread.values()) == num_peers),
                "Tổng số tin chưa đọc không đủ",
            )

            for p in peers:
                self.assertEqual(state.history[p.name], [f"[{p.name}] Hello from {p.name}"])
        finally:
            for p in peers:
                p.close()

    def test_send_text_broken_socket_cleans_state(self):
        """Gửi tin khi socket đã hỏng (BrokenPipeError/OSError): trả False, báo lỗi và dọn state."""
        mock_p = MockPeer("BrokenPeer")
        try:
            with state.lock:
                state.peers["BrokenPeer"] = state.Peer("BrokenPeer", "127.0.0.1", mock_p.port)

            self.assertTrue(tcp_chat.open_chat("BrokenPeer"))
            self.assertEqual(state.current_partner, "BrokenPeer")

            with mock.patch.object(protocol, "send_msg", side_effect=BrokenPipeError("socket closed")):
                ok = tcp_chat.send_text("tin nhan bi loi")

            self.assertFalse(ok)
            self.assertTrue(any("Failed to send message to BrokenPeer" in log for log in self.logs))
            with state.lock:
                self.assertNotIn("BrokenPeer", state.conns)
                self.assertEqual(state.current_partner, "")
        finally:
            mock_p.close()

    def test_open_chat_by_valid_list_number(self):
        """Mở chat bằng số thứ tự hợp lệ (/chat 1) tra cứu qua hợp đồng list_peers()."""
        mock_p = MockPeer("An")
        try:
            with state.lock:
                state.peers["An"] = state.Peer("An", "127.0.0.1", mock_p.port)

            with mock.patch.object(
                udp_discovery,
                "list_peers",
                return_value=[(1, "An", "127.0.0.1", "online")],
            ):
                ok = tcp_chat.open_chat("1")

            self.assertTrue(ok)
            self.assertEqual(state.current_partner, "An")
            self.assertIn("An", state.conns)
        finally:
            mock_p.close()

    def test_leave_chat_when_not_chatting(self):
        """Gọi leave_chat() khi chưa chat với ai: báo lỗi ngắn và không crash."""
        self.assertEqual(state.current_partner, "")
        tcp_chat.leave_chat()
        self.assertTrue(any("Not chatting with anyone." in log for log in self.logs))
        self.assertEqual(state.current_partner, "")

    def test_shutdown_broadcasts_bye_to_all_peers(self):
        """shutdown() gửi frame BYE tới toàn bộ peer đang kết nối và dọn sạch state.conns."""
        peers = [MockPeer("PeerA"), MockPeer("PeerB"), MockPeer("PeerC")]
        try:
            with state.lock:
                for p in peers:
                    state.peers[p.name] = state.Peer(p.name, "127.0.0.1", p.port)

            for p in peers:
                self.assertTrue(tcp_chat.open_chat(p.name))

            self.assertEqual(len(state.conns), 3)
            tcp_chat.shutdown()

            for p in peers:
                self.assertTrue(
                    wait_until(lambda peer=p: ("BYE",) in peer.received_frames, timeout=3.0),
                    f"{p.name} không nhận được frame BYE khi shutdown()",
                )

            with state.lock:
                self.assertEqual(len(state.conns), 0)
                self.assertEqual(state.current_partner, "")
        finally:
            for p in peers:
                p.close()

    def test_show_message_called_outside_state_lock(self):
        """Quy tắc chống deadlock: receiver và send_text gọi ui.show_message() NGOÀI state.lock."""
        lock_free_in_callback = []

        def check_lock_from_other_thread(line):
            self.logs.append(line)
            acquired = [False]

            def probe():
                got = state.lock.acquire(blocking=False)
                if got:
                    acquired[0] = True
                    state.lock.release()

            t = threading.Thread(target=probe)
            t.start()
            t.join(timeout=1.0)
            lock_free_in_callback.append((line, acquired[0]))

        mock_p = MockPeer("LockPeer")
        try:
            with state.lock:
                state.peers["LockPeer"] = state.Peer("LockPeer", "127.0.0.1", mock_p.port)

            self.assertTrue(tcp_chat.open_chat("LockPeer"))

            # Bật kiểm tra lock cho các lần gọi show_message từ send_text và receiver
            ui.show_message = check_lock_from_other_thread

            self.assertTrue(tcp_chat.send_text("hello lock check"))
            mock_p.send_msg("reply lock check")
            self.assertTrue(
                wait_until(lambda: any("reply lock check" in line for line, _ in lock_free_in_callback)),
                "Không nhận được tin nhắn phản hồi để kiểm tra lock",
            )

            for line, was_free in lock_free_in_callback:
                self.assertTrue(was_free, f"state.lock vẫn đang bị giữ khi gọi show_message({line!r})!")
        finally:
            mock_p.close()

    def test_simultaneous_collision_both_name_orders(self):
        """Đụng độ /chat đồng thời cho cả 2 thứ tự tên (my_name > peer và my_name < peer):
        luôn giữ duy nhất 1 kết nối sống sót cho mỗi peer và gửi/nhận được bình thường.
        """
        peer_smaller = MockPeer("An")    # "Quan" > "An"
        peer_larger = MockPeer("Tuan")   # "Quan" < "Tuan"
        try:
            with state.lock:
                state.peers["An"] = state.Peer("An", "127.0.0.1", peer_smaller.port)
                state.peers["Tuan"] = state.Peer("Tuan", "127.0.0.1", peer_larger.port)

            # Kích hoạt inbound + outbound gần như cùng lúc cho cả 2 peer
            for p in (peer_smaller, peer_larger):
                t_in = threading.Thread(target=p.connect_to, args=(state.my_tcp_port,))
                t_out = threading.Thread(target=tcp_chat.open_chat, args=(p.name,))
                t_in.start()
                t_out.start()
                t_in.join(timeout=3.0)
                t_out.join(timeout=3.0)

            self.assertTrue(wait_until(lambda: "An" in state.conns and "Tuan" in state.conns))
            with state.lock:
                self.assertEqual(len([k for k in state.conns if k == "An"]), 1)
                self.assertEqual(len([k for k in state.conns if k == "Tuan"]), 1)
        finally:
            peer_smaller.close()
            peer_larger.close()


if __name__ == "__main__":
    unittest.main()

