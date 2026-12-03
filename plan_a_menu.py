"""Menu thường trực tiếng Việt quản lý nhiều tài khoản Plan A, được gọi bởi trình khởi chạy .bat / .command."""

import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

from multiline_ultra import configure_console

STAGES = {
    "1": "inspect",
    "2": "auto",
    "3": "initial",
    "4": "add-ultra",
    "5": "strip-base",
    "6": "card-fill",
}
STAGE_LABELS = {
    "initial": "Đã xong bước 1",
    "add-ultra": "Đã xong bước 2",
    "strip-base": "Đã xong bước 3",
}


def load_state_index(report_dir):
    """Đọc bí danh, email và giai đoạn; tệp bị hỏng hoặc chưa gắn tài khoản sẽ không tham gia ghép tự động."""
    records = []
    for path in Path(report_dir).glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            account = str(data.get("account") or "").strip()
            if not account:
                continue
            records.append({
                "alias": path.stem,
                "account": account,
                "last_stage": str(data.get("last_stage") or ""),
                "mtime": path.stat().st_mtime,
            })
        except (OSError, ValueError, TypeError):
            continue
    return records


def resolve_alias(records, current_account):
    """Khớp email hiện tại; nếu có nhiều bản lưu của cùng email thì chọn bản cập nhật gần nhất, email mới cấp bí danh số tiếp theo."""
    matches = [
        row for row in records
        if row["account"].lower() == current_account.lower()
    ]
    if matches:
        chosen = max(matches, key=lambda row: row["mtime"])
        return chosen["alias"], chosen, len(matches)
    numbers = [int(row["alias"]) for row in records if row["alias"].isdigit()]
    return str(max(numbers or [0]) + 1), None, 0


def detect_current_account(quiet=False):
    """Chỉ đọc thông tin tài khoản qua ADB; khi thất bại sẽ chuyển sang nhập bí danh thủ công, không làm gián đoạn menu."""
    try:
        import plan_a_device as device
        device.ADB = device.find_adb()
        device.pick_device(quiet=quiet)
        return device.current_google_account()
    except (Exception, SystemExit) as exc:
        if not quiet:
            print("Không thể tự động đọc tài khoản Google hiện tại: %s" % exc)
        return ""


def print_saved_accounts(records):
    if not records:
        return
    print("Các tài khoản đã lưu:")
    ordered = sorted(
        records,
        key=lambda row: (0, int(row["alias"])) if row["alias"].isdigit()
        else (1, row["alias"]),
    )
    for row in ordered:
        stage = STAGE_LABELS.get(row["last_stage"], row["last_stage"] or "Chưa hoàn thành bước nào")
        print("  Bí danh %-10s %s | %s" % (row["alias"], row["account"], stage))
    print()


def watch_account_changes(base, initial_account, stop_event):
    """Theo dõi đổi tài khoản trong lúc chờ chọn menu (chỉ thông báo); trước khi chạy sẽ xác nhận bắt buộc lại một lần nữa."""
    last_account = initial_account
    while not stop_event.wait(2):
        current = detect_current_account(quiet=True)
        if not current or current.lower() == last_account.lower():
            continue
        records = load_state_index(base / "multiline-ultra-report")
        alias, matched, _ = resolve_alias(records, current)
        stage = (
            STAGE_LABELS.get(matched["last_stage"], matched["last_stage"] or "Chưa hoàn thành bước nào")
            if matched else "Tài khoản mới"
        )
        print(
            "\nPhát hiện đổi tài khoản: %s | Tự động khớp bí danh %s (%s)\nVui lòng chọn [0-6]: " % (
                current, alias, stage,
            ),
            flush=True,
        )
        last_account = current


def print_menu():
    print("\n" + "=" * 60)
    print("  30GB + Gmail → 30GB + AI Ultra → AI Ultra")
    print("  Menu thường trực: xong tự quay lại, bạn luôn bấm «Đăng ký» thủ công")
    print("=" * 60)
    print("\n  1. Xem Offer và gói đăng ký hiện tại (chỉ đọc)")
    print("  2. Chạy trọn bộ 3 bước")
    print("  3. Tiếp tục từ bước 1")
    print("  4. Tiếp tục từ bước 2")
    print("  5. Tiếp tục từ bước 3")
    print("  6. Hỗ trợ điền thẻ (không lưu, không tự bấm gửi)")
    print("  0. Thoát\n")


def menu_iteration(base):
    """Chạy một vòng menu; trả về 0 để thoát, trả về None để tiếp tục thường trực."""
    print_menu()
    records = load_state_index(base / "multiline-ultra-report")
    print_saved_accounts(records)
    current_account = detect_current_account()
    if current_account:
        alias, matched, match_count = resolve_alias(records, current_account)
        print("Tài khoản Google hiện tại: %s" % current_account)
        if matched:
            stage = STAGE_LABELS.get(matched["last_stage"], matched["last_stage"] or "Chưa hoàn thành bước nào")
            print("Tự động khớp bí danh: %s (%s)" % (alias, stage))
            if match_count > 1:
                print("Email này có nhiều bí danh, đã chọn bản lưu cập nhật gần nhất.")
        else:
            print("Đây là tài khoản mới, đã tự động cấp bí danh: %s" % alias)
    else:
        alias = input("Nhập bí danh tài khoản (chữ cái/số/_/-): ").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]+", alias):
            print("Bí danh không hợp lệ; chỉ được dùng chữ cái, số, dấu gạch dưới (_) và gạch ngang (-), không để trống.")
            return None

    stop_event = threading.Event()
    watcher = None
    if current_account:
        watcher = threading.Thread(
            target=watch_account_changes,
            args=(base, current_account, stop_event),
            daemon=True,
        )
        watcher.start()
    try:
        choice = input("Vui lòng chọn [0-6]: ").strip()
    finally:
        stop_event.set()
        if watcher:
            watcher.join(timeout=3)
    if choice == "0":
        print("Đã thoát menu thường trực.")
        return 0
    if choice not in STAGES:
        print("Lựa chọn không hợp lệ, vui lòng nhập từ 0 đến 6.")
        return None

    latest_account = detect_current_account()
    if latest_account:
        records = load_state_index(base / "multiline-ultra-report")
        alias, matched, _ = resolve_alias(records, latest_account)
        stage = (
            STAGE_LABELS.get(matched["last_stage"], matched["last_stage"] or "Chưa hoàn thành bước nào")
            if matched else "Tài khoản mới"
        )
        print("Xác nhận trước khi chạy: %s | Bí danh %s (%s)" % (latest_account, alias, stage))

    if STAGES[choice] == "card-fill":
        command = [sys.executable, str(base / "card_fill.py")]
    else:
        state = Path("multiline-ultra-report") / (alias + ".json")
        print("Tệp trạng thái: %s" % state)
        command = [
            sys.executable,
            str(base / "multiline_ultra.py"),
            "--stage", STAGES[choice],
            "--state", str(state),
        ]
    try:
        result = subprocess.call(command, cwd=str(base))
    except KeyboardInterrupt:
        print("\nThao tác hiện tại đã bị ngắt, tự động quay lại menu chính.", flush=True)
        return None
    print(
        "Thao tác lần này đã hoàn tất, tự động quay lại menu chính."
        if result == 0 else
        "Thao tác lần này đã kết thúc (mã %s), tự động quay lại menu chính để kiểm tra và thử lại." % result,
        flush=True,
    )
    return None


def main():
    configure_console()
    if os.name == "nt":
        os.system("title Plan A - Quản lý nhiều tài khoản")
    base = Path(__file__).resolve().parent
    try:
        while True:
            result = menu_iteration(base)
            if result is not None:
                return result
    except (EOFError, KeyboardInterrupt):
        print("\nĐã thoát menu thường trực.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
