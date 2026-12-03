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


def send_file_async(path: str):
    """Cho /send <file>. Kiểm tra file tồn tại NGAY (báo lỗi nếu không), rồi tạo thread
    chạy _send_file. Gửi cho state.current_partner; chưa chat -> báo lỗi ngắn."""
    path = path.strip().strip('"').strip("'")
    if not os.path.isfile(path):
        ui.show_message(f"[!] File not found: {path}")
        return

    with state.lock:
        my_name = state.my_name
        partner = state.current_partner
        if not partner:
            ui.show_message("[!] Not chatting with anyone. Use /chat <name|number> first.")
            return
        peer = state.peers.get(partner)
        if not peer:
            ui.show_message(f"[!] Peer '{partner}' is offline.")
            return
        peer_ip, peer_port = peer.ip, peer.tcp_port

    def _worker():
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(10.0)
            sock.connect((peer_ip, peer_port))
            sock.settimeout(15.0)
            # Gửi frame định danh HI|<my_name>|file| để tcp_chat.receiver (Module B) tách riêng kênh file
            protocol.send_hi(sock, my_name or "unknown", "file")
            _send_file(path, sock)
        except OSError as e:
            ui.show_message(f"[!] Cannot send file to {partner}: {e}")
        finally:
            if sock:
                sock.close()

    threading.Thread(target=_worker, daemon=True).start()


def _send_file(path: str, sock: socket.socket):
    """Thread gửi: protocol.send_file_header(...), rồi gửi từng khối config.CHUNK_SIZE byte.
    Tiến độ: tính % = đã gửi / size. Gợi ý: dùng 1 kết nối TCP riêng cho file để
    byte của file không lẫn với frame MSG đang chat (xem phần giải thích trong README)."""
    filename = os.path.basename(path)
    if "|" in filename:
        ui.show_message("[!] Filename cannot contain '|' character.")
        return

    try:
        size = os.path.getsize(path)
        protocol.send_file_header(sock, filename, size)
        ui.show_message(f"[*] Sending '{filename}' ({size} bytes)...")

        sent = 0
        last_percent = -1

        with open(path, "rb") as f:
            while True:
                if not state.running.is_set():
                    raise ConnectionError("application shutting down")
                chunk = f.read(config.CHUNK_SIZE)
                if not chunk:
                    break
                sock.sendall(chunk)
                sent += len(chunk)

                percent = 100 if size == 0 else int(sent * 100 / size)
                if percent != last_percent:
                    ui.show_progress(f"Sending {filename}: {percent}%", done=(percent == 100))
                    last_percent = percent

        if size == 0:
            ui.show_progress(f"Sending {filename}: 100%", done=True)
        ui.show_message(f"[*] Sent '{filename}' successfully.")
    except (OSError, ConnectionError):
        ui.show_message(f"\n[!] File transfer interrupted while sending '{filename}'.")


def receive_file(sock: socket.socket, filename: str, size: int):
    """Nhận đúng `size` byte (protocol.recv_exact hoặc vòng recv) và ghi vào downloads/.
    - Dùng os.path.basename(filename) để chống đường dẫn lạ (ví dụ ../../x).
    - Lỗi giữa chừng -> xóa file dở + ui.show_message báo lỗi."""
    if size < 0:
        ui.show_message(f"[!] Invalid file size ({size}) for '{filename}'.")
        return

    os.makedirs(config.DOWNLOAD_DIR, exist_ok=True)
    safe_name = os.path.basename(filename.replace("\\", "/")) or "unnamed_file"
    save_path = os.path.join(config.DOWNLOAD_DIR, safe_name)

    ui.show_message(f"[*] Receiving '{safe_name}' ({size} bytes)...")

    received = 0
    last_percent = -1
    completed = False
    old_timeout = sock.gettimeout()

    try:
        sock.settimeout(15.0)
        with open(save_path, "wb") as f:
            while received < size:
                if not state.running.is_set():
                    raise ConnectionError("application shutting down")
                to_read = min(config.CHUNK_SIZE, size - received)
                chunk = sock.recv(to_read)
                if not chunk:
                    raise ConnectionError("peer closed connection mid-transfer")
                f.write(chunk)
                received += len(chunk)

                percent = int(received * 100 / size)
                if percent != last_percent:
                    ui.show_progress(f"Receiving {safe_name}: {percent}%", done=(percent == 100))
                    last_percent = percent

        if size == 0:
            ui.show_progress(f"Receiving {safe_name}: 100%", done=True)

        completed = True
        ui.show_message(f"[*] Saved file to: {save_path}")
    except (OSError, ConnectionError):
        ui.show_message(f"\n[!] Failed to receive '{safe_name}'. Partial file deleted.")
    finally:
        try:
            sock.settimeout(old_timeout)
        except OSError:
            pass
        if not completed and os.path.exists(save_path):
            try:
                os.remove(save_path)
            except OSError:
                pass
