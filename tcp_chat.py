"""NGƯỜI PHỤ TRÁCH: B. Chat qua TCP + xử lý lỗi kết nối (mục 3.3, 5.3).

Thread:
  - acceptor        : accept() kết nối mới, mỗi connection tạo 1 receiver thread
  - receiver (mỗi connection, mô hình "one per connection" đề cho phép từ 09/11/2026):
        dùng protocol.recv_frame(sock)
          MSG  -> hiển thị (hoặc lưu + tăng unread nếu không phải partner hiện tại)
          FILE -> giao cho file_transfer.receive_file(sock, filename, size)
          BYE  -> đóng chat, báo "[*] <name> left the chat"
        Mất kết nối giữa chừng -> báo và quay về prompt, KHÔNG crash.
"""
import socket
import threading
import weakref

import config
import file_transfer
import protocol
import state
import udp_discovery
import ui

_listen_sock = None
_send_locks = {}
_send_locks_guard = threading.Lock()

_suppressed_socks = weakref.WeakSet()
_suppressed_lock = threading.Lock()

_pending_outbound = set()
_pending_lock = threading.Lock()


def _get_send_lock(name: str) -> threading.Lock:
    """Trả về send lock riêng cho từng peer name để serialize các lượt send."""
    with _send_locks_guard:
        if name not in _send_locks:
            _send_locks[name] = threading.Lock()
        return _send_locks[name]


def _suppress_sock_lost_message(sock: socket.socket) -> None:
    """Đánh dấu socket này đóng có chủ ý (tránh báo connection lost giả khi đóng do đụng độ, leave hoặc shutdown)."""
    with _suppressed_lock:
        _suppressed_socks.add(sock)


def _is_sock_suppressed(sock: socket.socket) -> bool:
    """Kiểm tra và xóa socket khỏi danh sách suppress."""
    with _suppressed_lock:
        if sock in _suppressed_socks:
            _suppressed_socks.discard(sock)
            return True
        return False


def acceptor(listen_sock):
    """Thread: vòng accept(); mỗi connection -> threading.Thread(target=receiver, ...)."""
    while state.running.is_set():
        try:
            listen_sock.settimeout(1.0)
            conn, addr = listen_sock.accept()
            conn.settimeout(None)
            threading.Thread(target=receiver, args=(conn, addr), daemon=True).start()
        except socket.timeout:
            continue
        except OSError:
            if not state.running.is_set():
                break


def receiver(sock, addr, peer_name=None):
    """Thread của 1 connection.
    - Với kết nối inbound (peer_name is None): nhận diện peer qua frame HI gửi đầu tiên.
    - Với kết nối outbound (peer_name đã xác định khi open_chat): đi thẳng vào vòng lặp nhận tin.
    """
    if peer_name is None:
        try:
            first_frame = protocol.recv_frame(sock)
        except Exception:
            try:
                sock.close()
            except OSError:
                pass
            return

        if first_frame[0] != "HI":
            try:
                sock.close()
            except OSError:
                pass
            return

        peer_name, kind = first_frame[1], first_frame[2]

        # Phân loại kết nối: nếu là kết nối truyền file riêng biệt
        if kind == "file":
            try:
                file_frame = protocol.recv_frame(sock)
                if file_frame[0] == "FILE":
                    file_transfer.receive_file(sock, file_frame[1], file_frame[2])
            except Exception as e:
                ui.show_message(f"[!] Error receiving file from {peer_name}: {e}")
            finally:
                try:
                    sock.close()
                except OSError:
                    pass
            return

        # Kết nối chat inbound
        old_to_close = None
        drop_this = False
        with state.lock:
            existing_sock = state.conns.get(peer_name)
            if existing_sock is not None and existing_sock != sock:
                with _pending_lock:
                    is_pending = peer_name in _pending_outbound
                if is_pending:
                    # Xử lý đụng độ (simultaneous /chat): hai bên kết nối nhau cùng lúc.
                    # Quy tắc: bên có tên nhỏ hơn theo thứ tự chữ cái sẽ giữ kết nối do mình khởi xướng (outbound).
                    if state.my_name < peer_name:
                        drop_this = True
                    else:
                        drop_this = False
                        old_to_close = existing_sock
                        state.conns[peer_name] = sock
                else:
                    # Đã có một connection đang mở: từ chối connection mới, không ghi đè
                    drop_this = True
            else:
                state.conns[peer_name] = sock

            if not drop_this:
                if peer_name not in state.history:
                    state.history[peer_name] = []
                if peer_name not in state.unread:
                    state.unread[peer_name] = 0

        if drop_this:
            _suppress_sock_lost_message(sock)
            try:
                sock.close()
            except OSError:
                pass
            return

        if old_to_close:
            _suppress_sock_lost_message(old_to_close)
            try:
                old_to_close.close()
            except OSError:
                pass

    # Vòng lặp nhận tin nhắn
    clean_leave = False
    try:
        while state.running.is_set():
            try:
                frame = protocol.recv_frame(sock)
            except (ConnectionError, ConnectionResetError, OSError):
                break
            except ValueError as ve:
                ui.show_message(f"[!] Protocol error from {peer_name}: {ve}")
                break

            cmd = frame[0]
            if cmd == "MSG":
                text = frame[1]
                with state.lock:
                    is_current = (state.current_partner == peer_name)
                    state.history[peer_name].append(f"[{peer_name}] {text}")
                    if not is_current:
                        state.unread[peer_name] = state.unread.get(peer_name, 0) + 1
                        unread_count = state.unread[peer_name]

                if is_current:
                    ui.show_message(f"[{peer_name}] {text}")
                else:
                    ui.show_message(f"[!] New message from {peer_name} ({unread_count} unread)")

            elif cmd == "BYE":
                clean_leave = True
                ui.show_message(f"[*] {peer_name} left the chat")
                break

            elif cmd == "FILE":
                filename, size = frame[1], frame[2]
                file_transfer.receive_file(sock, filename, size)

    finally:
        with state.lock:
            if state.conns.get(peer_name) == sock:
                del state.conns[peer_name]
            if state.current_partner == peer_name:
                state.current_partner = ""

        try:
            sock.close()
        except OSError:
            pass

        suppressed = _is_sock_suppressed(sock)
        if not clean_leave and state.running.is_set() and not suppressed:
            ui.show_message(f"[!] Connection to {peer_name} lost")


def start(tcp_port: int):
    """Tạo socket lắng nghe + chạy acceptor. Trả về listen socket."""
    global _listen_sock
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind(("", tcp_port))
    except OSError as e:
        srv.close()
        raise OSError(f"Cannot bind TCP port {tcp_port}: {e}") from None
    srv.listen()
    _listen_sock = srv
    threading.Thread(target=acceptor, args=(srv,), daemon=True).start()
    return srv


def open_chat(target: str) -> bool:
    """Cho /chat <name|number>: tra peer (tên hoặc số trong /list), connect() TCP,
    đặt state.current_partner, in các tin chưa đọc rồi reset unread.
    Peer offline / từ chối kết nối -> show_message lỗi, trả False, không crash.
    """
    target_name = target
    if target.isdigit():
        target_num = int(target)
        peers_list = udp_discovery.list_peers()
        matched = [p for p in peers_list if p[0] == target_num]
        if not matched:
            ui.show_message(f"[!] User not found: #{target}")
            return False
        target_name = matched[0][1]

    with state.lock:
        if target_name == state.my_name:
            ui.show_message("[!] Cannot chat with yourself")
            return False
        peer = state.peers.get(target_name)

    if not peer:
        ui.show_message(f"[!] User not found: {target_name}")
        return False

    with state.lock:
        sock = state.conns.get(target_name)
        if sock is not None:
            # Đã có kết nối trước đó, chỉ chuyển partner và hiển thị unread
            state.current_partner = target_name
            unread_count = state.unread.get(target_name, 0)
            state.unread[target_name] = 0
            history_lines = state.history.get(target_name, [])
            unread_lines = history_lines[-unread_count:] if unread_count > 0 else []

            for line in unread_lines:
                ui.show_message(line)
            ui.show_message(f"[*] Chatting with {target_name}")
            return True

    # Đánh dấu đang mở kết nối để xử lý simultaneous collision
    with _pending_lock:
        _pending_outbound.add(target_name)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(3.0)
    try:
        sock.connect((peer.ip, peer.tcp_port))
        sock.settimeout(None)
        # Gửi frame định danh HI
        with state.lock:
            my_name = state.my_name
        protocol.send_hi(sock, my_name, "chat")
    except (socket.timeout, OSError) as e:
        with _pending_lock:
            _pending_outbound.discard(target_name)
        try:
            sock.close()
        except OSError:
            pass
        ui.show_message(f"[!] Cannot connect to {target_name} (offline?)")
        return False

    # Đăng ký connection và kiểm tra đụng độ kết nối đồng thời
    old_to_close = None
    drop_outbound = False
    start_rx = False
    with state.lock:
        existing_sock = state.conns.get(target_name)
        if existing_sock is not None and existing_sock != sock:
            if state.my_name < target_name:
                # my_name nhỏ hơn -> giữ kết nối outbound vừa tạo
                old_to_close = existing_sock
                state.conns[target_name] = sock
                start_rx = True
            else:
                # target_name nhỏ hơn -> giữ kết nối inbound đã có, hủy outbound này
                drop_outbound = True
                start_rx = False
        else:
            state.conns[target_name] = sock
            start_rx = True

        if target_name not in state.history:
            state.history[target_name] = []
        if target_name not in state.unread:
            state.unread[target_name] = 0

        state.current_partner = target_name
        unread_count = state.unread.get(target_name, 0)
        state.unread[target_name] = 0
        history_lines = state.history.get(target_name, [])
        unread_lines = history_lines[-unread_count:] if unread_count > 0 else []

    with _pending_lock:
        _pending_outbound.discard(target_name)

    if drop_outbound:
        _suppress_sock_lost_message(sock)
        try:
            sock.close()
        except OSError:
            pass
    elif old_to_close:
        _suppress_sock_lost_message(old_to_close)
        try:
            old_to_close.close()
        except OSError:
            pass

    if start_rx:
        threading.Thread(
            target=receiver,
            args=(sock, (peer.ip, peer.tcp_port), target_name),
            daemon=True,
        ).start()

    for line in unread_lines:
        ui.show_message(line)
    ui.show_message(f"[*] Chatting with {target_name}")
    return True


def send_text(text: str) -> bool:
    """Gửi 1 dòng cho partner hiện tại. Chưa chat với ai -> báo lỗi ngắn."""
    with state.lock:
        partner = state.current_partner
        sock = state.conns.get(partner) if partner else None
        my_name = state.my_name

    if not partner or sock is None:
        ui.show_message("[!] Not chatting with anyone. Use /chat <name>")
        return False

    send_lock = _get_send_lock(partner)
    try:
        with send_lock:
            protocol.send_msg(sock, text)
    except (BrokenPipeError, ConnectionError, OSError) as e:
        ui.show_message(f"[!] Failed to send message to {partner}: {e}")
        with state.lock:
            if state.conns.get(partner) == sock:
                del state.conns[partner]
            if state.current_partner == partner:
                state.current_partner = ""
        try:
            sock.close()
        except OSError:
            pass
        return False

    with state.lock:
        if partner not in state.history:
            state.history[partner] = []
        state.history[partner].append(f"[{my_name}] {text}")

    ui.show_message(f"[{my_name}] {text}")
    return True


def leave_chat():
    """Cho /leave: gửi BYE, đóng socket, state.current_partner = ""."""
    with state.lock:
        partner = state.current_partner
        sock = state.conns.get(partner) if partner else None
        state.current_partner = ""
        if partner and partner in state.conns:
            del state.conns[partner]

    if not partner:
        ui.show_message("[!] Not chatting with anyone.")
        return

    if sock is not None:
        _suppress_sock_lost_message(sock)
        try:
            send_lock = _get_send_lock(partner)
            with send_lock:
                protocol.send_bye(sock)
            try:
                sock.shutdown(socket.SHUT_WR)
            except OSError:
                pass
        except OSError:
            pass
        finally:
            try:
                sock.close()
            except OSError:
                pass

    ui.show_message(f"[*] Left chat with {partner}")


def shutdown():
    """Gửi BYE cho mọi connection, đóng hết socket và listen socket khi thoát."""
    state.running.clear()
    with state.lock:
        conns_copy = dict(state.conns)
        state.conns.clear()
        state.current_partner = ""

    with _pending_lock:
        _pending_outbound.clear()

    with _send_locks_guard:
        _send_locks.clear()

    for name, sock in conns_copy.items():
        _suppress_sock_lost_message(sock)
        try:
            send_lock = _get_send_lock(name)
            with send_lock:
                protocol.send_bye(sock)
            try:
                sock.shutdown(socket.SHUT_WR)
            except OSError:
                pass
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

    global _listen_sock
    if _listen_sock is not None:
        try:
            _listen_sock.close()
        except OSError:
            pass
        _listen_sock = None
