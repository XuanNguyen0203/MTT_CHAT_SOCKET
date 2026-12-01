"""NGƯỜI PHỤ TRÁCH: A. Giao thức dùng chung (B và C đều import file này).

UDP : HELLO|<name>|<tcp_port>|<status>
TCP : MSG|<length>|<utf-8 text>
      FILE|<filename>|<size_in_bytes>|<raw file bytes>
      BYE|
      HI|<name>|<kind>|  (đề xuất của B: nhận diện peer và phân loại chat/file)

TCP là byte stream, không có ranh giới message => luôn đọc đúng <length>/<size> byte.
"""
import config


MAX_MSG_SIZE = 10 * 1024 * 1024  # Giới hạn kích thước tin nhắn tối đa (10 MB) để chống tràn bộ nhớ


# ---------------------------------------------------------------- UDP
def pack_hello(name: str, tcp_port: int, status: str) -> bytes:
    """Tạo gói presence: b'HELLO|Quan|5000|online'."""
    return f"HELLO|{name}|{tcp_port}|{status}".encode("utf-8")


# [TẠM-B]
def parse_hello(data: bytes):
    """Trả về (name, tcp_port, status) hoặc None nếu gói sai định dạng."""
    try:
        text = data.decode("utf-8")
        parts = text.split("|")
        if len(parts) != 4 or parts[0] != "HELLO":
            return None
        name = parts[1].strip()
        if not name:
            return None
        port = int(parts[2])
        if not (1 <= port <= 65535):
            return None
        status = parts[3].strip()
        if status not in config.STATUSES:
            return None
        return (name, port, status)
    except Exception:
        return None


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


# [TẠM-B]
def send_msg(sock, text: str) -> None:
    """Gửi MSG|<length>|<utf-8 text>. length tính theo BYTE sau khi encode utf-8."""
    encoded = text.encode("utf-8")
    header = f"MSG|{len(encoded)}|".encode("utf-8")
    sock.sendall(header + encoded)


# [TẠM-B]
def send_bye(sock) -> None:
    """Gửi BYE| trước khi đóng chat (/leave, /quit)."""
    sock.sendall(b"BYE|")


# [TẠM-B]
def send_file_header(sock, filename: str, size: int) -> None:
    """Gửi FILE|<filename>|<size>| (phần byte nội dung do file_transfer.py gửi tiếp)."""
    header = f"FILE|{filename}|{size}|".encode("utf-8")
    sock.sendall(header)


# [TẠM-B]
def send_hi(sock, name: str, kind: str) -> None:
    """Gửi HI|<name>|<kind>| ngay sau khi kết nối TCP. kind = 'chat' hoặc 'file'."""
    header = f"HI|{name}|{kind}|".encode("utf-8")
    sock.sendall(header)


# [TẠM-B]
def _read_until_delimiter(sock, delimiter: bytes = b"|", max_len: int = 1024) -> bytes:
    """Đọc từng byte từ socket cho đến khi gặp delimiter."""
    buf = bytearray()
    while True:
        b = sock.recv(1)
        if not b:
            raise ConnectionError("peer closed the connection")
        if b == delimiter:
            return bytes(buf)
        buf.extend(b)
        if len(buf) > max_len:
            raise ValueError(f"Header field exceeded maximum length of {max_len} bytes")


# [TẠM-B]
def recv_frame(sock):
    """Đọc 1 frame từ socket. Trả về một trong:
        ("MSG", text)
        ("FILE", filename, size)   # header đã đọc xong; C đọc tiếp đúng `size` byte
        ("BYE",)
        ("HI", name, kind)
    Raise ConnectionError nếu peer đóng; ValueError nếu frame sai định dạng.
    """
    cmd_bytes = _read_until_delimiter(sock, max_len=8)
    try:
        cmd = cmd_bytes.decode("utf-8")
    except UnicodeDecodeError as e:
        raise ValueError(f"Invalid frame command encoding: {e}")

    if cmd == "BYE":
        return ("BYE",)

    if cmd == "MSG":
        length_bytes = _read_until_delimiter(sock, max_len=16)
        try:
            length = int(length_bytes.decode("utf-8"))
            if length < 0:
                raise ValueError("Negative message length")
            if length > MAX_MSG_SIZE:
                raise ValueError(f"Message length exceeds maximum limit of {MAX_MSG_SIZE} bytes")
        except ValueError as e:
            raise ValueError(f"Invalid length in MSG header: {e}")

        payload_bytes = recv_exact(sock, length)
        try:
            text = payload_bytes.decode("utf-8")
        except UnicodeDecodeError as e:
            raise ValueError(f"Invalid UTF-8 in message payload: {e}")
        return ("MSG", text)

    if cmd == "FILE":
        fname_bytes = _read_until_delimiter(sock, max_len=512)
        try:
            filename = fname_bytes.decode("utf-8")
        except UnicodeDecodeError as e:
            raise ValueError(f"Invalid UTF-8 in FILE filename: {e}")

        size_bytes = _read_until_delimiter(sock, max_len=20)
        try:
            size = int(size_bytes.decode("utf-8"))
            if size < 0:
                raise ValueError("Negative file size")
        except ValueError as e:
            raise ValueError(f"Invalid size in FILE header: {e}")

        return ("FILE", filename, size)

    if cmd == "HI":
        name_bytes = _read_until_delimiter(sock, max_len=64)
        try:
            name = name_bytes.decode("utf-8")
        except UnicodeDecodeError as e:
            raise ValueError(f"Invalid UTF-8 in HI name: {e}")
        if not name.strip():
            raise ValueError("Empty peer name in HI frame")

        kind_bytes = _read_until_delimiter(sock, max_len=16)
        try:
            kind = kind_bytes.decode("utf-8")
        except UnicodeDecodeError as e:
            raise ValueError(f"Invalid UTF-8 in HI kind: {e}")
        if kind not in ("chat", "file"):
            raise ValueError(f"Invalid kind in HI frame: {kind}")

        return ("HI", name, kind)

    raise ValueError(f"Unknown frame command: {cmd}")
