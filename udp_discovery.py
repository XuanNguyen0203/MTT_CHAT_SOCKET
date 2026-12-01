"""NGƯỜI PHỤ TRÁCH: A. UDP discovery + trạng thái (mục 3.1, 3.2).

Thread:
  - broadcaster : mỗi HELLO_INTERVAL giây gửi HELLO|<name>|<tcp_port>|<status>
  - listener    : nhận gói, cập nhật state.peers, xóa peer quá PEER_TIMEOUT giây,
                  báo online/offline bằng ui.show_message(...)
"""
import socket
import threading
import time

import config
import protocol
import state
import ui


def make_socket():
    """Lấy nguyên từ udp_broadcast_demo.py: nhiều tiến trình dùng chung cổng UDP."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    # Phải đặt TRƯỚC bind
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):          # cần cho macOS/BSD
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except OSError:
            pass
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.bind(("", config.UDP_PORT))                # "" = mọi interface
    return s


# [TẠM-B]
def broadcaster(bcast_addr: str = config.BROADCAST_ADDR):
    """Thread: gửi presence định kỳ. Đọc state.my_name/my_tcp_port/my_status MỖI VÒNG
    (có lock) để /status đổi được ngay."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        while state.running.is_set():
            with state.lock:
                name = state.my_name
                port = state.my_tcp_port
                status = state.my_status

            if name and port:
                packet = protocol.pack_hello(name, port, status)
                try:
                    s.sendto(packet, (bcast_addr, config.UDP_PORT))
                except OSError:
                    pass

            # Ngủ ngắt quãng để tắt nhanh khi shutdown
            for _ in range(int(config.HELLO_INTERVAL * 10)):
                if not state.running.is_set():
                    break
                time.sleep(0.1)
    finally:
        try:
            s.close()
        except OSError:
            pass


# [TẠM-B]
def listener():
    """Thread: nhận HELLO từ người khác (bỏ qua gói của chính mình).
    - Peer mới -> thêm vào state.peers + ui.show_message("[*] <name> is online")
    - Peer cũ  -> cập nhật last_seen, status
    - Peer im lặng quá config.PEER_TIMEOUT giây -> xóa + ui.show_message("[*] <name> went offline")
    """
    try:
        s = make_socket()
    except OSError as e:
        ui.show_message(f"[!] Cannot bind UDP discovery socket: {e}")
        return

    s.settimeout(1.0)
    try:
        while state.running.is_set():
            # 1. Nhận gói tin UDP nếu có
            try:
                data, addr = s.recvfrom(1024)
                parsed = protocol.parse_hello(data)
                if parsed is not None:
                    name, tcp_port, status = parsed
                    new_peer_name = None
                    with state.lock:
                        if name != state.my_name:
                            is_new = name not in state.peers
                            state.peers[name] = state.Peer(
                                name=name,
                                ip=addr[0],
                                tcp_port=tcp_port,
                                status=status,
                                last_seen=time.time(),
                            )
                            if is_new:
                                new_peer_name = name

                    if new_peer_name:
                        ui.show_message(f"[*] {new_peer_name} is online")
            except (socket.timeout, BlockingIOError):
                pass
            except OSError:
                if not state.running.is_set():
                    break

            # 2. Quét timeout các peer
            now = time.time()
            timed_out_peers = []
            with state.lock:
                for pname, peer_obj in list(state.peers.items()):
                    if now - peer_obj.last_seen > config.PEER_TIMEOUT:
                        timed_out_peers.append(pname)
                        del state.peers[pname]

            for pname in timed_out_peers:
                ui.show_message(f"[*] {pname} went offline")
    finally:
        try:
            s.close()
        except OSError:
            pass


# [TẠM-B]
def start(bcast_addr: str = config.BROADCAST_ADDR):
    """Khởi động 2 thread (daemon). Gọi từ lanchat.py."""
    threading.Thread(target=broadcaster, args=(bcast_addr,), daemon=True).start()
    threading.Thread(target=listener, daemon=True).start()


# [TẠM-B]
def list_peers():
    """Cho lệnh /list: trả về danh sách [(số, name, ip, status)], đã sắp xếp ổn định."""
    with state.lock:
        sorted_names = sorted(state.peers.keys())
        return [
            (i + 1, name, state.peers[name].ip, state.peers[name].status)
            for i, name in enumerate(sorted_names)
        ]


# [TẠM-B]
def set_status(status: str) -> bool:
    """Cho lệnh /status <online|away>. Trả False nếu status không hợp lệ."""
    if status not in config.STATUSES:
        return False
    with state.lock:
        state.my_status = status
    ui.show_message(f"[*] Status set to {status}")
    return True
