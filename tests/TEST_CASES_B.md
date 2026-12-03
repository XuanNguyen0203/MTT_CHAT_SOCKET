# Tài Liệu Đặc Tả Test Case — Module B (TCP Chat & Xử Lý Lỗi)

Tài liệu này chỉ đặc tả các ca kiểm thử thuộc phạm vi của **thành viên B** (`tcp_chat.py`, hợp đồng framing TCP và xử lý lỗi kết nối) trong file duy nhất [`tests/test_b.py`](test_b.py) — **không lấn sang phần A** (`udp_discovery.py`) hay **phần C** (`ui.py`, `commands.py`, `file_transfer.py`).

Tổng cộng: **34 test cases** chia thành 3 nhóm.

## Cách chạy kiểm thử

```powershell
# Chạy toàn bộ 34 test cases của Module B
python tests/test_b.py

# Chạy chi tiết từng test case
python -m unittest tests/test_b.py -v

# Chạy toàn bộ test cả nhóm trong thư mục tests/
python -m unittest discover -s tests -v

# Chạy lặp 30 lần để phát hiện lỗi chập chờn (flaky / race condition)
python tests/run_tests_repeat.py
```

---

## Mục lục nhanh

- [Nhóm 1: Framing Giao thức TCP (`TestFraming` — 6 test)](#nhóm-1-framing-giao-thức-tcp-testframing--6-test)
- [Nhóm 2: Luồng nghiệp vụ TCP Chat (`TestTcpChatModuleB` — 6 test)](#nhóm-2-luồng-nghiệp-vụ-tcp-chat-testtcpchatmoduleb--6-test)
- [Nhóm 3: Ca biên, Xử lý lỗi & Đa luồng TCP (`TestTcpChatEdgeCases` — 22 test)](#nhóm-3-ca-biên-xử-lý-lỗi--đa-luồng-tcp-testtcpchatedgecases--22-test)

---

## Nhóm 1: Framing Giao thức TCP (`TestFraming` — 6 test)

Kiểm thử lớp framing trên TCP byte-stream mà `tcp_chat.py` phụ thuộc trực tiếp khi gửi/nhận tin nhắn và tín hiệu điều khiển.

### TC-B1.1: Nhiều frame dính nhau trong một lần gửi
- **Hàm test:** `TestFraming.test_concatenated_messages`
- **Thực hiện:** Gửi gộp 3 frame `MSG|5|HelloMSG|5|WorldMSG|7|Goodbye` trong duy nhất 1 lệnh `sendall()`.
- **Mong đợi:** Gọi `protocol.recv_frame()` 3 lần tách chính xác lần lượt `("MSG", "Hello")`, `("MSG", "World")`, `("MSG", "Goodbye")`.

### TC-B1.2: Truyền nhỏ giọt từng byte một
- **Hàm test:** `TestFraming.test_byte_by_byte`
- **Thực hiện:** Gửi từng 1 byte của frame `MSG` tiếng Việt có dấu, cách nhau 1ms mỗi byte.
- **Mong đợi:** `recv_frame()` đợi và ghép đủ hoàn chỉnh chuỗi gốc mà không bị cắt cụt.

### TC-B1.3: Tiếng Việt có dấu & Emoji UTF-8
- **Hàm test:** `TestFraming.test_vietnamese_utf8`
- **Thực hiện:** Gửi qua `protocol.send_msg()` các chuỗi chứa đủ thanh điệu tiếng Việt và emoji.
- **Mong đợi:** Độ dài `<length>` tính đúng theo số byte UTF-8, bên nhận decode nguyên vẹn 100%.

### TC-B1.4: Tin nhắn dung lượng lớn 100 KB
- **Hàm test:** `TestFraming.test_large_message_100kb`
- **Thực hiện:** Gửi một tin nhắn dài ~100 KB (vượt xa 1 gói TCP MSS).
- **Mong đợi:** Nhận đủ 100% nội dung, không suy hao hay mất byte.

### TC-B1.5: Đóng/mở các loại frame HI, FILE, BYE
- **Hàm test:** `TestFraming.test_other_frames`
- **Thực hiện:** Gửi lần lượt `send_hi("UserB", "chat")`, `send_file_header("report.pdf", 1048576)`, `send_bye()`.
- **Mong đợi:** Parse ra đúng tuple `("HI", "UserB", "chat")`, `("FILE", "report.pdf", 1048576)`, `("BYE",)`.

### TC-B1.6: Frame rác / sai định dạng
- **Hàm test:** `TestFraming.test_invalid_frames`
- **Thực hiện:** Gửi chuỗi không hợp lệ `UNKNOWN_CMD|data|`.
- **Mong đợi:** `recv_frame()` ném ra `ValueError` ngay lập tức.

---

## Nhóm 2: Luồng nghiệp vụ TCP Chat (`TestTcpChatModuleB` — 6 test)

### TC-B2.1: Chat 2 chiều trên loopback
- **Hàm test:** `TestTcpChatModuleB.test_two_instances_loopback`
- **Thực hiện:** Quan mở `open_chat("Minh")`, gửi tin nhắn cho Minh, sau đó Minh gửi trả lời lại cho Quan.
- **Mong đợi:** Minh nhận đủ `("HI", "Quan", "chat")` và nội dung tin; Quan lưu đúng lịch sử `state.history["Minh"]` và hiển thị tin nhắn.

### TC-B2.2: Tin chưa đọc (Unread) và chuyển đổi người chat
- **Hàm test:** `TestTcpChatModuleB.test_unread_and_partner_switching`
- **Thực hiện:** Quan đang chat với Minh. Lan kết nối và gửi 3 tin nhắn tới Quan. Sau đó Quan gọi `open_chat("Lan")`.
- **Mong đợi:** Khi đang chat với Minh, `state.unread["Lan"] == 3` và báo `New message from Lan (3 unread)`. Khi chuyển sang Lan, in đủ 3 tin chưa đọc và reset `state.unread["Lan"]` về `0`.

### TC-B2.3: Xử lý các lỗi kết nối cơ bản
- **Hàm test:** `TestTcpChatModuleB.test_error_handling`
- **Thực hiện:**
  1. `open_chat` tới cổng đóng (`Ghost`).
  2. Peer (`CrashPeer`) ngắt kết nối đột ngột giữa chừng.
  3. Peer (`BadPeer`) gửi frame rác không có delimiter.
  4. Peer kết nối tới rồi đóng socket ngay lập tức.
- **Mong đợi:** Không crash, không treo thread, báo lỗi rõ ràng (`Cannot connect`, `Connection ... lost`), dọn sạch `state.conns` và `current_partner`.

### TC-B2.4: Tranh chấp khi hai bên `/chat` nhau cùng lúc (Collision)
- **Hàm test:** `TestTcpChatModuleB.test_simultaneous_chat_collision`
- **Thực hiện:** An kết nối tới Quan đồng thời Quan gọi `open_chat("An")`.
- **Mong đợi:** Tự động phân giải xung đột, chỉ giữ lại đúng 1 kết nối duy nhất cho `"An"` trong `state.conns`, không tạo duplicate.

### TC-B2.5: Rời phòng chat (`/leave`)
- **Hàm test:** `TestTcpChatModuleB.test_leave_chat`
- **Thực hiện:** Mở chat với Bao rồi gọi `tcp_chat.leave_chat()`.
- **Mong đợi:** Gửi frame `("BYE",)` tới Bao, xóa Bao khỏi `state.conns` và đặt `state.current_partner = ""`.

### TC-B2.6: Đóng sạch tài nguyên khi `shutdown()`
- **Hàm test:** `TestTcpChatModuleB.test_clean_shutdown`
- **Thực hiện:** Gọi `tcp_chat.shutdown()`.
- **Mong đợi:** `state.running` bị clear, `state.conns` rỗng, `state.current_partner == ""`, không rò rỉ socket.

---

## Nhóm 3: Ca biên, Xử lý lỗi & Đa luồng TCP (`TestTcpChatEdgeCases` — 22 test)

### TC-B3.1: Peer crash đột ngột giữa lúc chat, vẫn chat người khác được
- **Hàm test:** `TestTcpChatEdgeCases.test_peer_crash_mid_chat`
- **Thực hiện:** Đang chat với Bob, Bob đóng socket đột ngột. Sau đó mở chat với Charlie.
- **Mong đợi:** Báo `Connection to Bob lost`, dọn sạch Bob, và kết nối chat với Charlie thành công bình thường.

### TC-B3.2: Nhận frame `BYE` từ partner
- **Hàm test:** `TestTcpChatEdgeCases.test_receive_bye`
- **Thực hiện:** Đang chat với Bob, Bob gửi frame `BYE|`.
- **Mong đợi:** Báo `Bob left the chat`, xóa Bob khỏi `conns` và `current_partner`, đóng socket sạch không treo thread.

### TC-B3.3: Frame bị cắt cụt giữa chừng (Truncated frame)
- **Hàm test:** `TestTcpChatEdgeCases.test_truncated_frame`
- **Thực hiện:** Peer gửi header `MSG|100|` nhưng chỉ gửi 40 byte rồi đóng socket.
- **Mong đợi:** Receiver thoát sạch và xóa peer khỏi `state.conns`, không bị block vĩnh viễn.

### TC-B3.4: Tấn công bằng các frame dị thường / độc hại (Security)
- **Hàm test:** `TestTcpChatEdgeCases.test_malicious_frames`
- **Thực hiện:** Gửi 6 mẫu tấn công (`MSG|-5|...`, `MSG|xyz|...`, `MSG|1000000000|...`, thiếu delimiter, lệnh lạ `EVIL_CMD`, UTF-8 lỗi `\xff\xfe`) trong khi đang có 1 `GoodPeer` hợp lệ.
- **Mong đợi:** Toàn bộ kết nối xấu bị từ chối và dọn sạch (chống OOM DoS); `GoodPeer` vẫn sống và hoạt động bình thường.

### TC-B3.5: Xác thực frame `HI` bắt buộc
- **Hàm test:** `TestTcpChatEdgeCases.test_hi_validation`
- **Thực hiện:** Thử 4 ca bất hợp lệ: frame đầu là `MSG` thay vì `HI`, `HI` tên rỗng (`HI||chat|`), tên chứa ký tự `|` (`HI|bad|user|chat|`), và kết nối thứ 2 mạo danh tên `Bob` đang mở.
- **Mong đợi:** Cả 4 socket vi phạm đều bị đóng ngay; kết nối thật của `Bob` không bị ghi đè.

### TC-B3.6: Phân luồng kênh truyền file (`HI|...|file|`) không làm ảnh hưởng chat
- **Hàm test:** `TestTcpChatEdgeCases.test_file_frame_keeps_stream_in_sync`
- **Thực hiện:** Kết nối mới gửi `HI|FilePeer|file|` rồi gửi frame `FILE|stream_test.txt|10|1234567890`.
- **Mong đợi:** `tcp_chat.receiver` bàn giao socket sang xử lý file mà không thêm `FilePeer` vào `state.conns` và không đổi `current_partner`.

### TC-B3.7: Gửi đồng thời từ nhiều thread trên cùng 1 socket
- **Hàm test:** `TestTcpChatEdgeCases.test_concurrent_sends_same_socket`
- **Thực hiện:** 3 thread cùng lúc gọi `send_text()` 200 lần/thread (tổng 600 tin nhắn) tới cùng 1 peer.
- **Mong đợi:** Nhờ per-peer send lock, bên nhận nhận đủ 600/600 frame `MSG`, không bị trộn byte.

### TC-B3.8: Đổi partner không làm đóng kết nối cũ
- **Hàm test:** `TestTcpChatEdgeCases.test_switch_partner_keeps_old_connection`
- **Thực hiện:** Mở chat `PeerX`, sau đó chuyển sang `open_chat("PeerY")`. Cả X và Y đều gửi tin nhắn.
- **Mong đợi:** Kết nối của `PeerX` vẫn giữ mở; tin của X tăng `unread["PeerX"]` và lưu vào history; tin của Y in trực tiếp.

### TC-B3.9: Gọi hàm `tcp_chat` với tham số không hợp lệ
- **Hàm test:** `TestTcpChatEdgeCases.test_bad_commands`
- **Thực hiện:** Thử `open_chat("NonExistent")`, `open_chat(<chính mình>)`, `open_chat("999")`, và `send_text()` khi chưa có partner.
- **Mong đợi:** Trả `False`, báo lỗi rõ ràng, không làm thay đổi `state.conns` hay `current_partner`.

### TC-B3.10: Kết nối cổng đóng & IP timeout 3 giây
- **Hàm test:** `TestTcpChatEdgeCases.test_connect_refused_and_timeout`
- **Thực hiện:** (a) Kết nối cổng chưa mở trên `127.0.0.1`; (b) Kết nối IP không định tuyến `198.51.100.1`.
- **Mong đợi:** (a) Trả lỗi ngay `< 2.5s`; (b) Hết hạn sau ~3s timeout.
- **Ghi chú:** Ca (b) tự động `skip` nếu môi trường mạng/sandbox chặn route ngay lập tức thay vì chờ TCP SYN timeout.

### TC-B3.11: Nhận tin nhắn khi đang không chat với ai (`current_partner == ""`)
- **Hàm test:** `TestTcpChatEdgeCases.test_message_without_partner`
- **Thực hiện:** `Sender` kết nối và gửi tin khi `current_partner` đang rỗng.
- **Mong đợi:** Lưu đúng vào `history["Sender"]`, tăng `unread["Sender"] = 1`, báo `New message from Sender (1 unread)`.

### TC-B3.12: Nhiều người gửi xen kẽ, đếm unread và giữ thứ tự riêng
- **Hàm test:** `TestTcpChatEdgeCases.test_unread_multi_sender_order`
- **Thực hiện:** `User1` và `User2` gửi tin nhắn xen kẽ nhau (`M1-1`, `M2-1`, `M1-2`, `M2-2`).
- **Mong đợi:** Mỗi người có bộ đếm `unread == 2` độc lập và `history` giữ đúng thứ tự thời gian của từng người.

### TC-B3.13: Kết nối lại sau `/leave` và sau khi peer crash khởi động lại
- **Hàm test:** `TestTcpChatEdgeCases.test_reconnect_after_leave_and_crash`
- **Thực hiện:** `leave_chat()` rồi `open_chat()` lại cùng peer; tiếp theo đóng hẳn peer rồi khởi chạy lại cùng cổng và `open_chat()` lại.
- **Mong đợi:** Cả 2 lần kết nối lại đều thành công.

### TC-B3.14: Khởi động trên cổng TCP đã bị chiếm dụng
- **Hàm test:** `TestTcpChatEdgeCases.test_port_in_use_on_start`
- **Thực hiện:** Mở sẵn 1 socket chiếm một cổng, sau đó gọi `tcp_chat.start(busy_port)`.
- **Mong đợi:** Ném `OSError` kèm thông báo rõ ràng `Cannot bind TCP port <port>`.

### TC-B3.15: Không rò rỉ luồng và socket sau 20 chu kỳ lặp
- **Hàm test:** `TestTcpChatEdgeCases.test_no_leak_after_many_cycles`
- **Thực hiện:** Lặp 20 lần liên tiếp: `open_chat` → `send_text` → `leave_chat`.
- **Mong đợi:** Số lượng thread hoạt động quay về mức ban đầu và `len(state.conns) == 0`.

### TC-B3.16: 10 peer kết nối và gửi tin cùng lúc
- **Hàm test:** `TestTcpChatEdgeCases.test_many_peers`
- **Thực hiện:** 10 peer (`P0`..`P9`) đồng thời kết nối vào server và mỗi peer gửi 1 tin nhắn.
- **Mong đợi:** Đủ cả 10 kết nối trong `state.conns`, tổng `unread == 10`, không mất tin nhắn nào.

### TC-B3.17: Gửi tin khi socket đã bị lỗi / đứt (`BrokenPipeError`)
- **Hàm test:** `TestTcpChatEdgeCases.test_send_text_broken_socket_cleans_state`
- **Thực hiện:** Mở chat với `BrokenPeer`, mô phỏng `protocol.send_msg()` ném `BrokenPipeError` khi gọi `tcp_chat.send_text()`.
- **Mong đợi:** Trả `False`, in `[!] Failed to send message to BrokenPeer...`, xóa `BrokenPeer` khỏi `state.conns` và reset `state.current_partner = ""`.

### TC-B3.18: Mở chat bằng số thứ tự hợp lệ (`/chat 1`)
- **Hàm test:** `TestTcpChatEdgeCases.test_open_chat_by_valid_list_number`
- **Thực hiện:** Mock hợp đồng `udp_discovery.list_peers()` trả `[(1, "An", "127.0.0.1", "online")]` rồi gọi `tcp_chat.open_chat("1")`.
- **Mong đợi:** Tra cứu đúng tên `"An"`, kết nối TCP thành công và đặt `state.current_partner == "An"`.

### TC-B3.19: Gọi `leave_chat()` khi đang không chat với ai
- **Hàm test:** `TestTcpChatEdgeCases.test_leave_chat_when_not_chatting`
- **Thực hiện:** Gọi `tcp_chat.leave_chat()` khi `state.current_partner == ""`.
- **Mong đợi:** Thông báo `[!] Not chatting with anyone.` và không crash.

### TC-B3.20: `shutdown()` gửi `BYE` tới tất cả peer đang kết nối
- **Hàm test:** `TestTcpChatEdgeCases.test_shutdown_broadcasts_bye_to_all_peers`
- **Thực hiện:** Mở đồng thời 3 kết nối tới `PeerA`, `PeerB`, `PeerC`, sau đó gọi `tcp_chat.shutdown()`.
- **Mong đợi:** Cả 3 peer đều nhận được frame `("BYE",)`, `state.conns` được dọn trống hoàn toàn.

### TC-B3.21: Gọi `ui.show_message()` ngoài `state.lock` (chống deadlock)
- **Hàm test:** `TestTcpChatEdgeCases.test_show_message_called_outside_state_lock`
- **Thực hiện:** Khi `tcp_chat.send_text()` và `tcp_chat.receiver()` gọi `ui.show_message()`, từ một thread khác thử `state.lock.acquire(blocking=False)`.
- **Mong đợi:** Luôn acquire thành công (`True`), chứng minh `tcp_chat` không giữ `state.lock` trong lúc gọi UI callback (tuân thủ quy tắc chống deadlock).

### TC-B3.22: Đụng độ `/chat` đồng thời theo cả 2 chiều so sánh tên
- **Hàm test:** `TestTcpChatEdgeCases.test_simultaneous_collision_both_name_orders`
- **Thực hiện:** Kích hoạt đồng thời kết nối inbound và `open_chat` outbound cho cả `An` (`"Quan" > "An"`) và `Tuan` (`"Quan" < "Tuan"`).
- **Mong đợi:** Cả 2 trường hợp đều giải quyết đụng độ sạch sẽ, mỗi peer chỉ tồn tại duy nhất 1 kết nối hợp lệ trong `state.conns`.
