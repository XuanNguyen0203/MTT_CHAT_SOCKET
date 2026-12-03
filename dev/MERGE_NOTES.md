# MERGE_NOTES — Hướng dẫn ghép nhóm cho Module B (TCP Chat & Xử lý lỗi)

Tài liệu này được lập bởi thành viên **B** nhằm đảm bảo quá trình tích hợp song song giữa các module của **A** (UDP Discovery & Protocol), **B** (TCP Chat & Error Handling) và **C** (UI, Command Parser & File Transfer) diễn ra mượt mà, không xung đột hợp đồng dữ liệu.

---

## 1. Danh sách các file và hàm B đã code tạm hộ A và C (đánh dấu `[TẠM-B]`)

Các hàm này được B hiện thực tối thiểu nhưng **chạy thật** để test end-to-end độc lập:

### Module của A:
- **`protocol.py`**:
  - `parse_hello(data: bytes)`: Kiểm tra cú pháp `HELLO|<name>|<tcp_port>|<status>`, cổng số nguyên, status hợp lệ trong `config.STATUSES`.
  - `send_msg(sock, text: str)`: Đóng gói và gửi `MSG|<length>|<utf-8 text>` (độ dài tính theo byte).
  - `send_bye(sock)`: Gửi frame `BYE|`.
  - `send_file_header(sock, filename: str, size: int)`: Gửi `FILE|<filename>|<size>|`.
  - `send_hi(sock, name: str, kind: str)`: Gửi frame định danh `HI|<name>|<kind>|` (`kind` là `"chat"` hoặc `"file"`).
  - `recv_frame(sock)`: Đọc frame TCP streaming qua delimiter `|`, bóc tách `MSG`, `FILE`, `BYE`, `HI`.
- **`udp_discovery.py`**:
  - `broadcaster(bcast_addr)`: Vòng lặp gửi gói HELLO định kỳ mỗi `HELLO_INTERVAL` giây, lấy thông tin từ `state` mỗi vòng.
  - `listener()`: Lắng nghe UDP broadcast, bỏ qua gói của chính mình, cập nhật `state.peers` và phát hiện peer offline quá `PEER_TIMEOUT` giây.
  - `start(bcast_addr)`: Khởi tạo 2 thread daemon chạy broadcaster và listener.
  - `list_peers()`: Trả về danh sách `[(số, name, ip, status)]` đã sắp xếp ổn định.
  - `set_status(status: str) -> bool`: Cập nhật trạng thái `online`/`away` vào `state.my_status`.

### Module của C:
- **`commands.py`**:
  - Nhánh lệnh `/list`: In danh sách các peer online theo format chuẩn.
- **`file_transfer.py`**:
  - `receive_file(sock, filename, size)`: Nhận đúng `size` byte từ socket, lưu vào `config.DOWNLOAD_DIR`, dùng `os.path.basename` chống path traversal, xóa file dở nếu gặp lỗi giữa chừng.
  - `send_file_async(path: str)`: Bản tạm in thông báo `[!] /send chưa làm (chờ module C hoàn thiện)`.

### Điểm tích hợp chung:
- **`lanchat.py`**: Đã thêm lệnh gọi `tcp_chat.shutdown()` trong khối `finally:` để đảm bảo đóng sạch mọi socket và gửi `BYE` khi tắt chương trình.

---

## 2. Hướng dẫn ghi đè khi ghép nhóm (Dành cho A và C)

Khi A và C hoàn thiện code của mình:
1. **A và C có thể ghi đè toàn bộ các hàm có đánh dấu `# [TẠM-B]`** bằng code chính thức của mình.
2. **Tuyệt đối tuân thủ hợp đồng dữ liệu chung trong `state.py`**:
   - Mọi thao tác đọc/ghi vào `state.peers`, `state.conns`, `state.history`, `state.unread`, `state.current_partner`, `state.my_status` **bắt buộc phải giữ `state.lock`** (`threading.RLock`).
   - **Quy tắc vàng chống deadlock**: Tuyệt đối **không** gọi `ui.show_message(...)`, `sock.sendall(...)`, hoặc `sock.recv(...)` khi đang giữ `state.lock`.

---

## 3. Những yêu cầu bắt buộc A và C phải giữ để Module B hoạt động

Để TCP Chat của B chạy đúng theo thiết kế đã chốt:

### Đối với A (`protocol.py` & `udp_discovery.py`):
1. **Frame `HI`**:
   - Do giao thức mặc định trong đề không có tên peer ở kết nối mới và khi chạy trên cùng 1 máy (`127.0.0.1`) không thể tra tên qua IP, A bắt buộc phải hỗ trợ frame:
     ```
     HI|<name>|<kind>|
     ```
     - `<name>`: Tên peer gửi kết nối (không được để rỗng, không chứa ký tự `|`).
     - `<kind>`: Chuỗi `"chat"` (kết nối chat bình thường) hoặc `"file"` (kết nối truyền file riêng).
   - `protocol.recv_frame(sock)` phải trả về tuple `("HI", name, kind)` khi gặp frame này.
   - `protocol.send_hi(sock, name, kind)` phải được giữ nguyên.
2. **Framing TCP & Giới hạn an toàn (Security Limit)**:
   - Chiều dài `<length>` trong frame `MSG` và `<size>` trong `FILE` phải tính theo **số byte sau khi encode UTF-8**, không tính theo độ dài chuỗi ký tự (tránh sai lệch khi có tiếng Việt có dấu).
   - **Giới hạn kích thước**: Thống nhất thêm `MAX_MSG_SIZE = 10 * 1024 * 1024` (10 MB). Nếu header `MSG` khai báo vượt quá ngưỡng này, `recv_frame` phải ném `ValueError` ngay để chống tấn công cạn kiệt bộ nhớ (OOM DoS).
   - Đọc tên lệnh `cmd` trong header: Giới hạn tối đa 8 byte (vì các lệnh chỉ gồm `HI`, `MSG`, `FILE`, `BYE`), nếu quá 8 byte không thấy `|` phải ném `ValueError` ngay.
   - Hàm `recv_frame(sock)` phải raise `ConnectionError` khi peer đóng kết nối, raise `ValueError` khi gặp frame sai định dạng.
3. **Discovery**:
   - `udp_discovery.list_peers()` phải trả về danh sách các tuple `[(số_thứ_tự, name, ip, status)]` để lệnh `/chat <số>` của B tra cứu được.

### Đối với C (`file_transfer.py` & `commands.py`):
1. **Kênh truyền file riêng biệt**:
   - Khi C tạo kết nối TCP mới để gửi file (`/send`), C **bắt buộc phải gửi frame `HI|<my_name>|file|` đầu tiên** trước khi gửi frame `FILE|<filename>|<size>|`.
   - Nhờ vậy, TCP Acceptor của B sẽ chuyển ngay socket này cho `file_transfer.receive_file` xử lý mà **không đưa vào `state.conns` và không làm gián đoạn cuộc chat hiện tại**.
2. **Nhận file**:
   - `receive_file(sock, filename, size)` phải đọc đủ đúng `size` byte rồi đóng socket. Nếu ngắt quãng phải xóa file dở để tránh rác đĩa.

---

## 4. Cách kiểm tra lại sau khi ghép nhóm

Sau khi A và C ghi đè code thật vào repository, hãy chạy bộ kiểm thử tự động của B để xác nhận toàn bộ hệ thống vẫn tương thích 100%:

```bash
# Di chuyển vào thư mục dự án
cd c:\NAM3_HK1\SOCKET\MemB\MTT_CHAT_SOCKET

# Chạy test suite
python tests/test_b.py
# Hoặc chạy toàn bộ thư mục tests/:
python -m unittest discover -s tests -v
```

### Các kịch bản test suite kiểm tra:
1. **Framing**: Ghép nhiều tin nhắn dính nhau trong 1 lần `sendall`, truyền byte-by-byte, tiếng Việt có dấu, tin nhắn lớn 100 KB, kiểm tra frame rác.
2. **Loopback Chat**: Khởi tạo kết nối hai chiều giữa 2 peer, gửi và nhận tin nhắn chính xác.
3. **Unread Counter**: Kiểm tra tính năng nhận tin từ người khác khi đang chat: lưu lịch sử, tăng biến đếm unread; khi `/chat` chuyển sang người đó thì hiển thị tin chưa đọc và reset unread về 0.
4. **Error Handling**: Ngắt kết nối đột ngột giữa chừng, `/chat` đến cổng không tồn tại, peer đóng kết nối ngay sau handshake, frame sai định dạng -> Không crash, dọn dẹp sạch state, quay về prompt.
5. **Race Condition Collision**: Hai peer đồng thời gõ `/chat` tới nhau -> Tự động giải quyết xung đột bằng so sánh từ điển tên peer, duy trì duy nhất 1 kết nối hợp lệ.
6. **Graceful Shutdown**: Lệnh `/quit` gọi `tcp_chat.shutdown()`, gửi `BYE`, đóng mọi socket, giải phóng luồng sạch sẽ.
