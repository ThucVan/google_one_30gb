#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cài đặt và kiểm tra môi trường (Python, Frida, ADB) cho Google One Plan A.

Các bước thực hiện:
    1. Kiểm tra phiên bản Python (>= 3.9).
    2. Cài đặt Frida 16.5.9 (tương thích yêu cầu frida>=16,<17).
    3. Tìm ADB có sẵn (ADB_PATH, PATH, MuMu, Android SDK) hoặc tự động tải Android platform-tools.
    4. Thử kết nối thiết bị/giả lập Android và tự kiểm tra nhanh.

Cách dùng:
    - Chạy setup-environment.bat hoặc: python setup_env.py
    - Kiểm tra nhanh môi trường (không cài đặt): python setup_env.py --check-env
"""

import argparse
import importlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
PINNED_FRIDA_VERSION = "16.5.9"
PLATFORM_TOOLS_URL = "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"

ADB_CANDIDATES = [
    os.environ.get("ADB_PATH", ""),
    r"C:\Program Files\Netease\MuMuPlayer-12.0\shell\adb.exe",
    r"C:\Program Files\Netease\MuMuPlayerGlobal-12.0\shell\adb.exe",
    r"C:\Program Files\Netease\MuMu\emulator\nemu\vmonitor\bin\adb_server.exe",
    r"C:\Program Files\Netease\MuMu\nx_main\adb.exe",
    r"C:\Program Files (x86)\Netease\MuMuPlayer-12.0\shell\adb.exe",
    r"D:\Program Files\Netease\MuMu\nx_main\adb.exe",
    r"D:\Program Files\Netease\MuMu\nx_device\12.0\shell\adb.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"),
    os.path.expandvars(r"%USERPROFILE%\AppData\Local\Android\Sdk\platform-tools\adb.exe"),
    os.path.expanduser("~/Library/Android/sdk/platform-tools/adb"),
    "/opt/homebrew/bin/adb",
    "/usr/local/bin/adb",
    "/usr/bin/adb",
]

EMULATOR_PORTS = ("16384", "7555", "16416", "21503", "62001")


def configure_console():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def step(msg):
    print(f"\n▶ {msg}", flush=True)


def ok(msg):
    print(f"   [OK] {msg}", flush=True)


def warn(msg):
    print(f"   [!] {msg}", flush=True)


def die(msg):
    print(f"\n[LỖI] {msg}", flush=True)
    sys.exit(1)


def is_frida_supported(version: str) -> bool:
    """Kiểm tra phiên bản Frida nằm trong khoảng >=16,<17."""
    parts = str(version or "").split(".")
    try:
        major = int(parts[0])
    except (IndexError, ValueError):
        return False
    return major == 16


def get_installed_frida_version():
    """Trả về phiên bản frida đang cài hoặc None nếu chưa cài."""
    try:
        import frida
        return getattr(frida, "__version__", None)
    except Exception:
        return None


def check_python():
    step("Kiểm tra Python")
    v = sys.version_info
    print(f"   Phiên bản: {platform.python_version()} ({platform.architecture()[0]})")
    if v < (3, 9):
        die("Phiên bản Python quá cũ; vui lòng cài Python 3.10 trở lên tại: https://www.python.org/downloads/")
    ok("Python đạt yêu cầu")


def install_frida():
    step(f"Kiểm tra và cài đặt Frida ({PINNED_FRIDA_VERSION})")
    current_version = get_installed_frida_version()
    if current_version and is_frida_supported(current_version):
        ok(f"Frida {current_version} đã được cài sẵn (tương thích 16.x)")
        return
    if current_version:
        warn(f"Frida hiện tại là {current_version}; đang chuyển sang phiên bản {PINNED_FRIDA_VERSION}...")

    cmds = [
        [sys.executable, "-m", "pip", "install", "--no-cache-dir", f"frida=={PINNED_FRIDA_VERSION}"],
        [
            sys.executable, "-m", "pip", "install", "--no-cache-dir",
            "-i", "https://pypi.tuna.tsinghua.edu.cn/simple",
            f"frida=={PINNED_FRIDA_VERSION}",
        ],
    ]
    for cmd in cmds:
        print("   Đang chạy: " + " ".join(cmd[2:]), flush=True)
        result = subprocess.run(cmd, capture_output=True, text=True, errors="ignore")
        if result.returncode == 0:
            break
        output = (result.stderr or result.stdout or "").strip()
        if output:
            print("   " + output.splitlines()[-1][:160], flush=True)

    try:
        import frida
        importlib.reload(frida)
        if not is_frida_supported(frida.__version__):
            die(
                f"Phiên bản Frida sau khi cài là {frida.__version__} (không thuộc 16.x).\n"
                f"   Vui lòng chạy thủ công: python -m pip install frida=={PINNED_FRIDA_VERSION}"
            )
        ok(f"Đã cài đặt Frida {frida.__version__}")
    except Exception as exc:
        die(
            f"Không thể cài đặt Frida: {exc}\n"
            f"   Vui lòng chạy thủ công: python -m pip install frida=={PINNED_FRIDA_VERSION}"
        )


def adb_is_working(adb) -> bool:
    """Xác minh tệp thực thi ADB có hoạt động thực sự hay không."""
    if not adb:
        return False
    path = Path(adb)
    if not path.is_file():
        return False
    try:
        result = subprocess.run(
            [str(path), "version"],
            capture_output=True,
            text=True,
            timeout=10,
            errors="replace",
            stdin=subprocess.DEVNULL,
        )
        return result.returncode == 0 and "Android Debug Bridge" in (result.stdout or "")
    except (OSError, subprocess.TimeoutExpired):
        return False


def user_platform_tools() -> Path:
    """Thư mục dự phòng trong hồ sơ người dùng để lưu platform-tools nếu thư mục dự án bị khóa."""
    parent = os.environ.get("LOCALAPPDATA")
    return (Path(parent) if parent else Path.home() / ".cache") / "google-one-plan-a" / "platform-tools"


def existing_adb_candidates():
    adb_name = "adb.exe" if os.name == "nt" else "adb"
    return [
        os.environ.get("ADB_PATH", ""),
        str(BASE / "platform-tools" / adb_name),
        str(user_platform_tools() / adb_name),
        *ADB_CANDIDATES,
        shutil.which("adb") or "",
    ]


def locate_existing_adb():
    """Tìm ADB đang hoạt động mà không tải về."""
    for candidate in existing_adb_candidates():
        if candidate and adb_is_working(candidate):
            return str(candidate)
    return None


def download_platform_tools() -> str:
    """Tải Android platform-tools chính thức cho Windows mà không ghi đè tệp đang bị khóa."""
    if os.name != "nt":
        die(
            "Không tìm thấy ADB. Trên macOS/Linux, hãy cài Android Platform Tools "
            "(ví dụ: brew install --cask android-platform-tools) hoặc đặt biến môi trường ADB_PATH."
        )

    preferred = BASE / "platform-tools"
    fallback = user_platform_tools()
    for directory in (preferred, fallback):
        adb = directory / "adb.exe"
        if adb_is_working(adb):
            ok(f"Dùng lại Android platform-tools có sẵn: {adb}")
            return str(adb)

    step("Đang tải Android platform-tools chính thức từ Google...")
    try:
        with tempfile.TemporaryDirectory(prefix="plan-a-platform-tools-") as temp_dir:
            temp_root = Path(temp_dir)
            archive = temp_root / "platform-tools.zip"
            with urllib.request.urlopen(PLATFORM_TOOLS_URL, timeout=180) as response, open(archive, "wb") as target:
                shutil.copyfileobj(response, target)
            with zipfile.ZipFile(archive) as zf:
                if "platform-tools/adb.exe" not in zf.namelist():
                    raise RuntimeError("Gói platform-tools tải về không chứa adb.exe")
                zf.extractall(temp_root)
            source = temp_root / "platform-tools"

            for target in (preferred, fallback):
                try:
                    shutil.copytree(source, target, dirs_exist_ok=True)
                    adb = target / "adb.exe"
                    if adb_is_working(adb):
                        ok(f"Đã cài Android platform-tools tại: {adb}")
                        return str(adb)
                    warn(f"Không thể chạy ADB từ {target}; đang thử vị trí khác.")
                except OSError as exc:
                    warn(f"Không thể ghi vào {target}: {exc}. Đang thử thư mục người dùng.")
    except (OSError, zipfile.BadZipFile, RuntimeError, TimeoutError) as exc:
        die(
            f"Không thể tải/cài Android platform-tools: {exc}.\n"
            "   Vui lòng tải thủ công tại https://developer.android.com/tools/releases/platform-tools\n"
            "   hoặc đặt biến môi trường ADB_PATH trỏ tới adb.exe."
        )

    die(
        "ADB vẫn chưa hoạt động. Hãy đóng các tiến trình đang giữ adb.exe, "
        "hoặc đặt ADB_PATH trỏ tới bản SDK platform-tools đang hoạt động."
    )


def find_adb() -> str:
    step("Tìm kiếm ADB")
    found = locate_existing_adb()
    if found:
        ok(f"Đang sử dụng ADB có sẵn: {found}")
        return found
    warn("Không tìm thấy ADB hoạt động; tiến hành tải Android platform-tools chính thức.")
    return download_platform_tools()


def online_serials(adb: str):
    try:
        result = subprocess.run(
            [adb, "devices"],
            capture_output=True,
            text=True,
            timeout=15,
            errors="replace",
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    serials = []
    for line in (result.stdout or "").splitlines()[1:]:
        if "\tdevice" in line:
            serials.append(line.split("\t")[0].strip())
    return serials


def connect_emulator(adb: str, *, quiet: bool = False):
    """Kết nối tới thiết bị Android hoặc giả lập MuMu đang chạy."""
    if not quiet:
        step("Kiểm tra kết nối thiết bị / giả lập Android")
    devices = online_serials(adb)
    if not devices:
        for port in EMULATOR_PORTS:
            try:
                subprocess.run(
                    [adb, "connect", f"127.0.0.1:{port}"],
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=10,
                    stdin=subprocess.DEVNULL,
                )
            except (OSError, subprocess.TimeoutExpired):
                continue
            devices = online_serials(adb)
            if devices:
                if not quiet:
                    ok(f"Đã kết nối giả lập 127.0.0.1:{port}")
                break
    if not devices:
        if not quiet:
            warn("Chưa thấy thiết bị Android trực tuyến. Hãy mở MuMu (hoặc cắm USB) và bật gỡ lỗi ADB.")
        return None
    if len(devices) > 1 and not quiet:
        warn(f"Phát hiện nhiều thiết bị ({', '.join(devices)}); sẽ kiểm tra thiết bị đầu tiên: {devices[0]}")
    if not quiet:
        ok(f"Thiết bị đã kết nối: {devices[0]}")
    return devices[0]


def check_device_ready(adb: str, serial: str) -> bool:
    """Kiểm tra nhanh quyền root và trạng thái Google Play trên thiết bị."""
    step("Tự kiểm tra nhanh thiết bị (root & Google Play)")
    ready = True
    try:
        uid = subprocess.run(
            [adb, "-s", serial, "shell", "id"],
            capture_output=True, text=True, timeout=15, errors="replace",
            stdin=subprocess.DEVNULL,
        ).stdout or ""
        if "uid=0" not in uid:
            su_uid = subprocess.run(
                [adb, "-s", serial, "shell", "su -c id"],
                capture_output=True, text=True, timeout=15, errors="replace",
                stdin=subprocess.DEVNULL,
            ).stdout or ""
            uid = su_uid
        if "uid=0" in uid:
            ok("Thiết bị đã có quyền root")
        else:
            warn("Thiết bị chưa có quyền root (hãy bật ROOT trong cài đặt MuMu rồi khởi động lại)")
            ready = False
    except (OSError, subprocess.TimeoutExpired):
        warn("Không kiểm tra được quyền root qua ADB")
        ready = False

    try:
        pkg = subprocess.run(
            [adb, "-s", serial, "shell", "pm list packages com.google.android.apps.subscriptions.red"],
            capture_output=True, text=True, timeout=15, errors="replace",
            stdin=subprocess.DEVNULL,
        ).stdout or ""
        if "com.google.android.apps.subscriptions.red" in pkg:
            ok("Đã cài ứng dụng Google One")
        else:
            warn("Chưa thấy ứng dụng Google One trên thiết bị")
            ready = False
    except (OSError, subprocess.TimeoutExpired):
        warn("Không kiểm tra được ứng dụng Google One trên thiết bị")
        ready = False

    return ready


def check_environment_only() -> int:
    """Kiểm tra nhanh Python >= 3.9, Frida 16.x và ADB mà không cài đặt."""
    missing = []
    if sys.version_info < (3, 9):
        missing.append(f"Python >= 3.9 (hiện tại: {platform.python_version()})")
    frida_ver = get_installed_frida_version()
    if not frida_ver or not is_frida_supported(frida_ver):
        missing.append(
            f"frida 16.x (hiện tại: {frida_ver or 'chưa cài'})"
        )
    if not locate_existing_adb():
        missing.append("ADB (Android platform-tools)")

    if missing:
        print("Phát hiện thiếu thành phần môi trường: " + ", ".join(missing), flush=True)
        return 1
    return 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Cài đặt và kiểm tra môi trường cho Google One Plan A"
    )
    parser.add_argument(
        "--check-env",
        action="store_true",
        help="Chỉ kiểm tra nhanh Python, Frida 16.x và ADB; thoát mã 0 nếu đủ, mã 1 nếu thiếu.",
    )
    return parser.parse_args(argv)


def main(argv=None):
    configure_console()
    args = parse_args(argv)
    if args.check_env:
        return check_environment_only()

    print("=" * 60)
    print("  Google One Plan A - Cài đặt môi trường tự động")
    print("=" * 60)
    check_python()
    install_frida()
    adb = find_adb()
    os.environ["ADB_PATH"] = str(adb)
    serial = connect_emulator(adb)

    if serial:
        good = check_device_ready(adb, serial)
        print("\n" + "=" * 60)
        if good:
            print("  Môi trường đã sẵn sàng! Bạn có thể chạy PlanA_30GB_Gmail_to_Ultra.bat")
        else:
            print("  Môi trường máy tính đã cài xong, nhưng thiết bị còn cảnh báo ở trên.")
            print("  Vui lòng kiểm tra lại quyền ROOT / Google One trên thiết bị.")
        print("=" * 60)
    else:
        print("\n" + "=" * 60)
        print("  Môi trường máy tính (Python, Frida, ADB) đã cài xong.")
        print("  Hãy mở MuMu (hoặc cắm thiết bị Android), bật ADB rồi chạy lại chương trình.")
        print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
