#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Hỗ trợ điền biểu mẫu thêm thẻ trên Google Play: chỉ điền ô nhập, không lưu, không tự bấm gửi, không lưu thẻ xuống đĩa."""

import getpass
import re
import sys
from datetime import datetime

import plan_a_device as device
from multiline_ultra import configure_console


def luhn_valid(digits):
    total = 0
    parity = len(digits) % 2
    for index, char in enumerate(digits):
        value = int(char)
        if index % 2 == parity:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def normalize_card_number(value):
    digits = re.sub(r"[\s-]", "", value)
    if not re.fullmatch(r"\d{12,19}", digits) or not luhn_valid(digits):
        raise ValueError("Định dạng số thẻ hoặc mã kiểm tra Luhn không hợp lệ")
    return digits


def normalize_expiry(value):
    digits = re.sub(r"\D", "", value)
    if not re.fullmatch(r"(?:0[1-9]|1[0-2])(?:\d{2}|\d{4})", digits):
        raise ValueError("Ngày hết hạn phải theo định dạng MM/YY")
    month = int(digits[:2])
    year = 2000 + int(digits[2:]) if len(digits) == 4 else int(digits[2:])
    now = datetime.now()
    if (year, month) < (now.year, now.month):
        raise ValueError("Thẻ đã hết hạn")
    return "%02d%02d" % (month, year % 100)


def normalize_cvv(value):
    if not re.fullmatch(r"\d{3,4}", value):
        raise ValueError("CVV phải gồm 3–4 chữ số")
    return value


def _bounds(node):
    match = re.match(r"\[(\d+),(\d+)]\[(\d+),(\d+)]", node.attrib.get("bounds", ""))
    if not match:
        return None
    x1, y1, x2, y2 = map(int, match.groups())
    return (x1 + y1, (x1 + x2) // 2, (y1 + y2) // 2)


def form_fields(root):
    """Trả về 3 ô nhập liệu đầu tiên trên trang: số thẻ, ngày hết hạn, CVV."""
    nodes = []
    for node in root.iter("node"):
        if "EditText" not in node.attrib.get("class", ""):
            continue
        if node.attrib.get("enabled", "true") != "true":
            continue
        bounds = _bounds(node)
        if bounds:
            nodes.append((bounds, node))
    nodes.sort(key=lambda item: item[0])
    if len(nodes) < 3:
        raise ValueError("Không nhận diện được các ô số thẻ, ngày hết hạn và CVV; vui lòng mở sẵn trang thêm thẻ")
    return [node for _, node in nodes[:3]]


def _tap(node):
    _, x, y = _bounds(node)
    device.sh("shell", "input tap %d %d" % (x, y))


def fill_card_form(fields, card_number, expiry, cvv):
    """Chỉ nhập liệu và chuyển ô bằng phím Tab, tuyệt đối không tìm hay bấm nút lưu."""
    _tap(fields[0])
    device.sh("shell", "input text " + card_number)
    device.sh("shell", "input keyevent 61")
    device.sh("shell", "input text " + expiry)
    device.sh("shell", "input keyevent 61")
    device.sh("shell", "input text " + cvv)


def main():
    configure_console()
    device.ADB = device.find_adb()
    device.pick_device()
    card_number = expiry = cvv = ""
    try:
        fields = form_fields(device._ui_root())
        print("Đã nhận diện biểu mẫu thêm thẻ. Dữ liệu nhập sẽ bị ẩn trên màn hình và không ghi vào tệp.")
        card_number = normalize_card_number(getpass.getpass("Số thẻ: "))
        expiry = normalize_expiry(getpass.getpass("Ngày hết hạn (MM/YY): "))
        cvv = normalize_cvv(getpass.getpass("CVV: "))
        fill_card_form(fields, card_number, expiry, cvv)
        print("Đã điền số thẻ, ngày hết hạn và CVV. Vui lòng kiểm tra địa chỉ thanh toán và bấm thủ công «Lưu thẻ».")
        return 0
    except (ValueError, RuntimeError) as exc:
        print("Lỗi: %s" % exc)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nĐã hủy, không bấm lưu.")
        return 130
    finally:
        card_number = expiry = cvv = ""


if __name__ == "__main__":
    sys.exit(main())
