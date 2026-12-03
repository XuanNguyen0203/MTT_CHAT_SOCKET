"""Script chạy lặp kiểm thử tự động để phát hiện lỗi chập chờn (flaky tests).
Mặc định chạy 30 lần, dừng ngay khi phát hiện lần chạy thất bại.
Cách dùng:
    python tests/run_tests_repeat.py [--count 30]
"""
import argparse
import io
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
import test_b


def run_repeat(count: int = 30) -> bool:
    print(f"[*] Bắt đầu chạy lặp bộ kiểm thử tests/test_b.py ({count} lần)...")
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(test_b)
    num_tests = suite.countTestCases()
    print(f"[*] Tổng số ca kiểm thử mỗi lượt: {num_tests}")

    start_total = time.time()
    passed_runs = 0

    for i in range(1, count + 1):
        t0 = time.time()
        # Tạo test suite mới cho mỗi vòng lặp để tránh test case bị tiêu thụ hết
        suite = loader.loadTestsFromModule(test_b)
        stream = io.StringIO()
        runner = unittest.TextTestRunner(stream=stream, verbosity=1)
        result = runner.run(suite)
        elapsed = time.time() - t0

        if not result.wasSuccessful():
            print(f"\n[!] THẤT BẠI ở lần chạy thứ {i}/{count} sau {elapsed:.2f}s!")
            print(stream.getvalue())
            for failure in result.failures:
                print(f"--- FAILURE: {failure[0]} ---")
                print(failure[1])
            for error in result.errors:
                print(f"--- ERROR: {error[0]} ---")
                print(error[1])
            return False

        passed_runs += 1
        sys.stdout.write(f"\r[+] Lần chạy {i:02d}/{count:02d}: PASS ({num_tests} tests, {elapsed:.2f}s)    ")
        sys.stdout.flush()

    total_time = time.time() - start_total
    print(f"\n\n{'=' * 50}")
    print(f"THÀNH CÔNG: Hoàn thành xuất sắc {passed_runs}/{count} lần chạy!")
    print(f"Tổng thời gian: {total_time:.2f}s (Trung bình: {total_time / count:.2f}s/lượt)")
    print(f"{'=' * 50}")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Chạy lặp test suite để kiểm tra tính ổn định")
    parser.add_argument("--count", "-n", type=int, default=30, help="Số lần chạy (mặc định 30)")
    args = parser.parse_args()

    success = run_repeat(args.count)
    sys.exit(0 if success else 1)
