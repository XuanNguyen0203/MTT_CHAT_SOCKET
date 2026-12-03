"""NGƯỜI PHỤ TRÁCH: A. Giao thức dùng chung (B và C đều import file này).

UDP : HELLO|<name>|<tcp_port>|<status>
TCP : MSG|<length>|<utf-8 text>
      FILE|<filename>|<size_in_bytes>|<raw file bytes>
      BYE|
      HI|<name>|<kind>|  (mở rộng tương thích Module B: nhận diện peer và phân loại chat/file)

TCP là byte stream, không có ranh giới message => luôn đọc đúng <length>/<size> byte.
Đề cho phép tự thiết kế giao thức; nếu đổi định dạng thì ghi vào báo cáo.
"""
import config


MAX_MSG_SIZE = 10 * 1024 * 1024  # Giới hạn kích thước tin nhắn tối đa (10 MB) chống OOM DoS


# ---------------------------------------------------------------- UDP
def pack_hello(name: str, tcp_port: int, status: str) -> bytes:
    """Tạo gói presence: b'HELLO|Quan|5000|online'."""
    return f"HELLO|{name}|{tcp_port}|{status}".encode("utf-8")


def parse_hello(data: bytes):
    """Trả về (name, tcp_port, status) hoặc None nếu gói sai định dạng."""
    if not isinstance(data, (bytes, bytearray)):
        return None

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None

    parts = text.split("|")
    if len(parts) != 4:
        return None

    tag, name, port_str, status = parts
    if tag != "HELLO" or not name:
        return None

    try:
        tcp_port = int(port_str)
    except ValueError:
        return None

    if not (1 <= tcp_port <= 65535):
        return None

    if status not in config.STATUSES:
        return None

    return name, tcp_port, status


# ---------------------------------------------------------------- TCP
def recv_exact(sock, n: int) -> bytes:
    """Đọc đúng n byte (lặp recv đến khi đủ). Peer đóng kết nối giữa chừng -> ConnectionError."""
    chunks = []
    remaining = n
    while remaining > 0:
        chunk = sock.recv(remaining)
        if not chunk:
            raise ConnectionError("peer closed the connection")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def send_msg(sock, text: str) -> None:
    """Gửi MSG|<length>|<utf-8 text>. length tính theo BYTE sau khi encode utf-8."""
    payload = text.encode("utf-8")
    header = f"MSG|{len(payload)}|".encode("utf-8")
    sock.sendall(header + payload)


def send_bye(sock) -> None:
    """Gửi BYE| trước khi đóng chat (/leave, /quit)."""
    sock.sendall(b"BYE|")


def send_file_header(sock, filename: str, size: int) -> None:
    """Gửi FILE|<filename>|<size>| (phần byte nội dung do file_transfer.py gửi tiếp)."""
    if size < 0:
        raise ValueError("file size must be non-negative")
    header = f"FILE|{filename}|{size}|".encode("utf-8")
    sock.sendall(header)


def send_hi(sock, name: str, kind: str) -> None:
    """Gửi HI|<name>|<kind>| ngay sau khi kết nối TCP (tương thích Module B). kind = 'chat' hoặc 'file'."""
    header = f"HI|{name}|{kind}|".encode("utf-8")
    sock.sendall(header)


def _read_until_pipe(sock, max_len: int = 1024) -> bytes:
    """Đọc từng byte cho tới khi gặp dấu '|' (không trả về dấu '|')."""
    buf = bytearray()
    while True:
        b = recv_exact(sock, 1)
        if b == b"|":
            return bytes(buf)
        buf.extend(b)
        if len(buf) > max_len:
            raise ValueError(f"header field exceeded maximum length of {max_len} bytes")


def recv_frame(sock):
    """Đọc 1 frame từ socket. Trả về một trong:
        ("MSG", text)
        ("FILE", filename, size)   # header đã đọc xong; C đọc tiếp đúng `size` byte
        ("BYE",)
        ("HI", name, kind)         # mở rộng tương thích Module B
    Raise ConnectionError nếu peer đóng; ValueError nếu frame sai định dạng.
    """
    try:
        frame_type = _read_until_pipe(sock, max_len=8).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"invalid frame type encoding: {exc}") from exc

    if frame_type == "BYE":
        return ("BYE",)

    if frame_type == "MSG":
        try:
            length_str = _read_until_pipe(sock, max_len=16).decode("utf-8")
            length = int(length_str)
        except (UnicodeDecodeError, ValueError) as exc:
            raise ValueError(f"invalid MSG length: {exc}") from exc
        if length < 0:
            raise ValueError(f"negative MSG length: {length}")
        if length > MAX_MSG_SIZE:
            raise ValueError(f"MSG length exceeds maximum limit of {MAX_MSG_SIZE} bytes")
        raw_text = recv_exact(sock, length)
        try:
            return ("MSG", raw_text.decode("utf-8"))
        except UnicodeDecodeError as exc:
            raise ValueError(f"invalid UTF-8 in MSG payload: {exc}") from exc

    if frame_type == "FILE":
        try:
            filename = _read_until_pipe(sock, max_len=512).decode("utf-8")
            size_str = _read_until_pipe(sock, max_len=20).decode("utf-8")
            size = int(size_str)
        except (UnicodeDecodeError, ValueError) as exc:
            raise ValueError(f"invalid FILE header: {exc}") from exc
        if not filename or size < 0:
            raise ValueError("invalid FILE header fields")
        return ("FILE", filename, size)

    if frame_type == "HI":
        try:
            name = _read_until_pipe(sock, max_len=64).decode("utf-8")
            kind = _read_until_pipe(sock, max_len=16).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"invalid UTF-8 in HI frame: {exc}") from exc
        if not name.strip():
            raise ValueError("empty peer name in HI frame")
        if kind not in ("chat", "file"):
            raise ValueError(f"invalid kind in HI frame: {kind!r}")
        return ("HI", name, kind)

    raise ValueError(f"Unknown frame type: {frame_type}")
