"""NGƯỜI PHỤ TRÁCH: C. Truyền file qua TCP (mục 3.4).

Gửi : /send <file> -> mỗi lần gửi chạy 1 thread riêng (không chặn chat), hiện % tiến độ.
Nhận: được tcp_chat.receiver gọi khi gặp frame FILE; lưu vào config.DOWNLOAD_DIR.
Lỗi : file không tồn tại, truyền bị gián đoạn -> báo lỗi và XÓA file dở (mục 5.3).
"""
import os
import socket
import threading

import config
import protocol
import state
import ui


# [TẠM-B]
def send_file_async(path: str):
    """Cho /send <file>. Bản tạm của B để chương trình không crash khi gõ /send."""
    ui.show_message("[!] /send chưa làm (chờ module C hoàn thiện)")


def _send_file(path: str, sock: socket.socket):
    """Thread gửi: protocol.send_file_header(...), rồi gửi từng khối config.CHUNK_SIZE byte.
    Tiến độ: tính % = đã gửi / size. Gợi ý: dùng 1 kết nối TCP riêng cho file để
    byte của file không lẫn với frame MSG đang chat (xem phần giải thích trong README)."""
    # TODO(C)
    raise NotImplementedError


# [TẠM-B]
def receive_file(sock: socket.socket, filename: str, size: int):
    """Nhận đúng `size` byte (protocol.recv_exact hoặc vòng recv) và ghi vào downloads/.
    - Dùng os.path.basename(filename) để chống đường dẫn lạ (ví dụ ../../x).
    - Lỗi giữa chừng -> xóa file dở + ui.show_message báo lỗi.
    """
    clean_filename = os.path.basename(filename)
    os.makedirs(config.DOWNLOAD_DIR, exist_ok=True)
    filepath = os.path.join(config.DOWNLOAD_DIR, clean_filename)

    remaining = size
    try:
        with open(filepath, "wb") as f:
            while remaining > 0:
                chunk_len = min(config.CHUNK_SIZE, remaining)
                chunk = sock.recv(chunk_len)
                if not chunk:
                    raise ConnectionError("Kết nối bị ngắt khi đang nhận file")
                f.write(chunk)
                remaining -= len(chunk)
        ui.show_message(f"[*] Đã nhận xong file {clean_filename} ({size} bytes) -> {filepath}")
    except Exception as e:
        if os.path.exists(filepath):
            try:
                os.remove(filepath)
            except OSError:
                pass
        ui.show_message(f"[!] Lỗi khi nhận file {clean_filename}: {e}")
        raise
