"""NGƯỜI PHỤ TRÁCH: A. Giao thức dùng chung (B và C đều import file này).

UDP : HELLO|<name>|<tcp_port>|<status>
TCP : MSG|<length>|<utf-8 text>
      FILE|<filename>|<size_in_bytes>|<raw file bytes>
      BYE|

TCP là byte stream, không có ranh giới message => luôn đọc đúng <length>/<size> byte.
Đề cho phép tự thiết kế giao thức; nếu đổi định dạng thì ghi vào báo cáo.
"""


# ---------------------------------------------------------------- UDP
import config


def pack_hello(name: str, tcp_port: int, status: str) -> bytes:
    """Tạo gói presence: b'HELLO|Quan|5000|online'."""
    return f"HELLO|{name}|{tcp_port}|{status}".encode("utf-8")


def parse_hello(data: bytes):
    """Trả về (name, tcp_port, status) hoặc None nếu gói sai định dạng."""
    # TODO(A): split("|"), kiểm tra đủ 4 phần, parts[0] == "HELLO", port là số,
    #          status thuộc config.STATUSES. Gói lạ -> trả None, KHÔNG raise.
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
    raise NotImplementedError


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
    # TODO(A): encode text, ghép header, sock.sendall(...)
    payload = text.encode("utf-8")
    header = f"MSG|{len(payload)}|".encode("utf-8")
    sock.sendall(header + payload)
    


def send_bye(sock) -> None:
    """Gửi BYE| trước khi đóng chat (/leave, /quit)."""
    # TODO(A)
    sock.sendall(b"BYE|")
    


def send_file_header(sock, filename: str, size: int) -> None:
    """Gửi FILE|<filename>|<size>| (phần byte nội dung do file_transfer.py gửi tiếp)."""
    # TODO(A)
    if size < 0:
        raise ValueError("file size must be non-negative")
    header = f"FILE|{filename}|{size}|".encode("utf-8")
    sock.sendall(header)
    


def _read_until_pipe(sock) -> bytes:
    """Đọc từng byte cho tới khi gặp dấu '|' (không trả về dấu '|')."""
    buf = bytearray()
    while True:
        b = recv_exact(sock, 1)
        if b == b"|":
            return bytes(buf)
        buf.extend(b)
        

def recv_frame(sock):
    """Đọc 1 frame từ socket. Trả về một trong:
        ("MSG", text)
        ("FILE", filename, size)   # header đã đọc xong; C đọc tiếp đúng `size` byte
        ("BYE",)
    Raise ConnectionError nếu peer đóng; ValueError nếu frame sai định dạng.
    Gợi ý: đọc từng byte đến khi gặp '|' để lấy type, rồi đọc tiếp theo từng loại.
    """
    # TODO(A)
    frame_type = _read_until_pipe(sock).decode("utf-8")

    if frame_type == "BYE":
        return ("BYE",)

    if frame_type == "MSG":
        length_str = _read_until_pipe(sock).decode("utf-8")
        try:
            length = int(length_str)
        except ValueError as exc:
            raise ValueError(f"invalid MSG length: {length_str!r}") from exc
        if length < 0:
            raise ValueError(f"negative MSG length: {length}")
        raw_text = recv_exact(sock, length)
        return ("MSG", raw_text.decode("utf-8"))

    if frame_type == "FILE":
        filename = _read_until_pipe(sock).decode("utf-8")
        size_str = _read_until_pipe(sock).decode("utf-8")
        try:
            size = int(size_str)
        except ValueError as exc:
            raise ValueError(f"invalid FILE size: {size_str!r}") from exc
        if not filename or size < 0:
            raise ValueError("invalid FILE header fields")
        return ("FILE", filename, size)
    raise ValueError(f"Unknown frame type: {frame_type}")
