import io
import sys
import threading
from unittest.mock import patch

import ui


def test_show_message_keeps_buffer():
    """TC1: Tin nhắn mới in lên trên và giữ nguyên chữ đang gõ dở."""
    ui.buffer = "dang go do"
    fake_out = io.StringIO()
    with patch.object(sys, "stdout", fake_out):
        ui.show_message("[Minh]: Xin chao")

    out = fake_out.getvalue()
    assert ui.CLEAR_LINE in out
    assert "[Minh]: Xin chao\n" in out
    assert out.endswith(ui.PROMPT + "dang go do")
    ui.buffer = ""
    print("[PASS] TC1: show_message giữ nguyên chữ đang gõ dở")


def test_show_progress_inline_and_done():
    """TC2: show_progress(done=False) cập nhật tại chỗ; done=True xuống dòng vẽ lại prompt."""
    ui.buffer = "abc"
    fake_out = io.StringIO()
    with patch.object(sys, "stdout", fake_out):
        ui.show_progress("Sending a.bin: 50%", done=False)
        mid = fake_out.getvalue()
        ui.show_progress("Sending a.bin: 100%", done=True)
        end = fake_out.getvalue()

    assert "\n" not in mid
    assert "Sending a.bin: 50%" in mid
    assert end.endswith("Sending a.bin: 100%\n" + ui.PROMPT + "abc")
    ui.buffer = ""
    print("[PASS] TC2: show_progress cập nhật tại chỗ và chốt dòng khi xong")


def test_multithread_show_message():
    """EC1: Nhiều luồng gọi show_message đồng thời không lỗi, không mất tin."""
    fake_out = io.StringIO()
    errors = []

    def worker(tid):
        try:
            for i in range(10):
                ui.show_message(f"T{tid}-M{i}")
        except Exception as e:
            errors.append(e)

    with patch.object(sys, "stdout", fake_out):
        threads = [threading.Thread(target=worker, args=(t,)) for t in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    assert not errors
    out = fake_out.getvalue()
    for tid in range(5):
        for i in range(10):
            assert f"T{tid}-M{i}\n" in out
    print("[PASS] EC1: 5 luồng ghi đồng thời an toàn với screen_lock")


def test_input_loop_basic_and_edge_keys():
    """EC2: Backspace lúc rỗng, phím None, tiếng Việt có dấu, Enter trống, Ctrl+C."""
    keys = iter([
        "\b", None,                 # Backspace khi rỗng + phím đặc biệt -> bỏ qua
        " ", "\r",                  # Enter trống -> không gọi on_line
        "C", "h", "à", "o", "x", "\b", "\n",  # Gõ "Chào" + xóa 'x' + Enter
        "\x03",                     # Ctrl+C -> thoát
    ])
    lines = []
    restored = []

    with patch.object(sys, "stdout", io.StringIO()), \
         patch.object(ui, "get_key", side_effect=lambda: next(keys)), \
         patch.object(ui, "setup_terminal", return_value="OLD"), \
         patch.object(ui, "restore_terminal", side_effect=lambda s: restored.append(s)):
        ui.input_loop(lambda line: lines.append(line) or True)

    assert lines == ["Chào"]
    assert restored == ["OLD"]
    print("[PASS] EC2: input_loop xử lý đúng Backspace rỗng, tiếng Việt và Ctrl+C")


if __name__ == "__main__":
    test_show_message_keeps_buffer()
    test_show_progress_inline_and_done()
    test_multithread_show_message()
    test_input_loop_basic_and_edge_keys()
    print("\nHoàn tất 4/4 test cho ui.py!")
