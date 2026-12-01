import os
import socket
import sys
import tempfile
import threading
import types

import config
import state

# --- Giả lập protocol của A trước khi import file_transfer ---
mock_protocol = types.ModuleType("protocol")
mock_protocol.send_file_header = (
    lambda sock, name, size: sock.sendall(f"FILE|{name}|{size}|".encode("utf-8"))
)
sys.modules["protocol"] = mock_protocol

import file_transfer
import ui

# Tắt in ra màn hình khi chạy test cho gọn
ui.show_message = lambda msg: None
ui.show_progress = lambda text, done=False: None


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


def read_header(sock):
    """Đọc 3 trường FILE|<filename>|<size>|."""
    parts = []
    for _ in range(3):
        buf = bytearray()
        while True:
            ch = sock.recv(1)
            if not ch:
                raise ConnectionError("EOF")
            if ch == b"|":
                break
            buf.extend(ch)
        parts.append(buf.decode("utf-8"))
    return parts[0], parts[1], int(parts[2])


def run_all_tests():
    orig_dir = config.DOWNLOAD_DIR
    with tempfile.TemporaryDirectory() as tmp:
        config.DOWNLOAD_DIR = os.path.join(tmp, "downloads")
        state.running.set()

        # TC1: Truyền và nhận file nhị phân (nhiều chunk 4KB)
        src = os.path.join(tmp, "sample.bin")
        data = os.urandom(60 * 1024 + 77)  # kích thước lẻ
        with open(src, "wb") as f:
            f.write(data)

        c, s = make_tcp_pair()
        t = threading.Thread(target=file_transfer._send_file, args=(src, c))
        t.start()
        ftype, fname, fsize = read_header(s)
        assert (ftype, fname, fsize) == ("FILE", "sample.bin", len(data))
        file_transfer.receive_file(s, fname, fsize)
        t.join(timeout=5)
        c.close()
        s.close()

        saved = os.path.join(config.DOWNLOAD_DIR, "sample.bin")
        assert os.path.isfile(saved) and open(saved, "rb").read() == data
        print("[PASS] TC1: Truyền & nhận file nhị phân nhiều chunk đúng 100%")

        # EC1: File không tồn tại hoặc chưa có partner -> không crash
        file_transfer.send_file_async(os.path.join(tmp, "khong_ton_tai.txt"))
        with state.lock:
            state.current_partner = ""
        file_transfer.send_file_async(src)
        print("[PASS] EC1: File không tồn tại / chưa chat không làm crash")

        # EC2: File rỗng 0 byte -> không lỗi chia cho 0
        empty_src = os.path.join(tmp, "empty.txt")
        open(empty_src, "wb").close()
        c, s = make_tcp_pair()
        t = threading.Thread(target=file_transfer._send_file, args=(empty_src, c))
        t.start()
        _, fname, fsize = read_header(s)
        assert fsize == 0
        file_transfer.receive_file(s, fname, fsize)
        t.join(timeout=5)
        c.close()
        s.close()
        assert os.path.getsize(os.path.join(config.DOWNLOAD_DIR, "empty.txt")) == 0
        print("[PASS] EC2: Truyền file rỗng 0 byte thành công")

        # EC3: Chống đường dẫn lạ (Path Traversal ../../)
        c, s = make_tcp_pair()
        c.sendall(b"safe")
        c.close()
        file_transfer.receive_file(s, "../../evil.txt", 4)
        s.close()
        assert os.path.isfile(os.path.join(config.DOWNLOAD_DIR, "evil.txt"))
        print("[PASS] EC3: Chặn Path Traversal (../../), lưu an toàn trong downloads/")

        # EC4: Size âm bị từ chối
        c, s = make_tcp_pair()
        file_transfer.receive_file(s, "bad.bin", -50)
        c.close()
        s.close()
        assert not os.path.exists(os.path.join(config.DOWNLOAD_DIR, "bad.bin"))
        print("[PASS] EC4: Từ chối header có kích thước âm")

        # EC5: Ngắt kết nối giữa chừng -> tự xóa file tải dở
        c, s = make_tcp_pair()
        c.sendall(b"12345")
        c.close()  # đóng sớm khi chưa đủ 5000 byte
        file_transfer.receive_file(s, "broken.bin", 5000)
        s.close()
        assert not os.path.exists(os.path.join(config.DOWNLOAD_DIR, "broken.bin"))
        print("[PASS] EC5: Mất kết nối giữa chừng đã tự xóa file tải dở")

    config.DOWNLOAD_DIR = orig_dir
    print("\nHoàn tất 6/6 test cho file_transfer.py!")


if __name__ == "__main__":
    run_all_tests()
