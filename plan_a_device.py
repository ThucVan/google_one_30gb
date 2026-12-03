"""Các hàm môi trường adb, root, Frida và Google One cần cho Plan A."""

import os
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

PKG = "com.google.android.apps.subscriptions.red"
VENDING = "com.android.vending"
ADB = None
SERIAL = None
FRIDA_PROCESS = None

_BASE_DIR = Path(__file__).resolve().parent
_LOCAL_APP_DATA = os.environ.get("LOCALAPPDATA")
_USER_PLATFORM_TOOLS_ADB = str(
    (Path(_LOCAL_APP_DATA) if _LOCAL_APP_DATA else Path.home() / ".cache")
    / "google-one-plan-a"
    / "platform-tools"
    / ("adb.exe" if os.name == "nt" else "adb")
)

ADB_CANDIDATES = [
    os.environ.get("ADB_PATH", ""),
    str(_BASE_DIR / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")),
    _USER_PLATFORM_TOOLS_ADB,
    r"C:\Program Files\Netease\MuMuPlayer-12.0\shell\adb.exe",
    r"C:\Program Files\Netease\MuMuPlayerGlobal-12.0\shell\adb.exe",
    r"C:\Program Files\Netease\MuMu\emulator\nemu\vmonitor\bin\adb_server.exe",
    r"C:\Program Files\Netease\MuMu\nx_main\adb.exe",
    r"C:\Program Files (x86)\Netease\MuMuPlayer-12.0\shell\adb.exe",
    r"D:\Program Files\Netease\MuMu\nx_main\adb.exe",
    r"D:\Program Files\Netease\MuMu\nx_device\12.0\shell\adb.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"),
    os.path.expandvars(r"%USERPROFILE%\AppData\Local\Android\Sdk\platform-tools\adb.exe"),
    "adb.exe", "adb",
    os.path.expanduser("~/Library/Android/sdk/platform-tools/adb"),
    "/opt/homebrew/bin/adb", "/usr/local/bin/adb", "/usr/bin/adb",
]


def find_adb():
    for candidate in ADB_CANDIDATES:
        if not candidate:
            continue
        if candidate in ("adb", "adb.exe") or Path(candidate).exists():
            try:
                subprocess.run(
                    [candidate, "version"], capture_output=True, timeout=5,
                    stdin=subprocess.DEVNULL,
                )
                return candidate
            except Exception:
                continue
    sys.exit("Không tìm thấy adb; hãy chạy setup-environment.bat (hoặc cài Android platform-tools và thêm vào PATH)")


def sh(*args, timeout=60, check=False):
    command = [ADB] + (["-s", SERIAL] if SERIAL else []) + list(args)
    result = subprocess.run(
        command, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
    )
    if check and result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "ignore")[:300])
    return result.stdout.decode("utf-8", "ignore").strip()


def note(message):
    print("   %s" % message, flush=True)


def ok(message):
    print("   [OK] %s" % message, flush=True)


def warn(message):
    print("   [!] %s" % message, flush=True)


def pick_device(quiet=False):
    global SERIAL
    output = sh("devices")
    lines = [line for line in output.splitlines()[1:] if "\tdevice" in line]
    if not lines:
        for port in ("16384", "7555", "16416", "62001", "21503"):
            try:
                sh("connect", "127.0.0.1:%s" % port, timeout=10)
            except Exception:
                pass
            output = sh("devices")
            lines = [line for line in output.splitlines()[1:] if "\tdevice" in line]
            if lines:
                if not quiet:
                    note("Đã kết nối giả lập 127.0.0.1:%s" % port)
                break
    if not lines:
        sys.exit("Không phát hiện thiết bị; vui lòng mở MuMu (hoặc cắm USB) và bật gỡ lỗi ADB")
    SERIAL = lines[0].split("\t")[0]
    if not quiet:
        ok("Đã kết nối thiết bị: %s" % SERIAL)


def current_google_account():
    output = sh("shell", "dumpsys account")
    accounts = re.findall(r"Account \{name=([^,]+), type=com\.google\}", output)
    return accounts[0] if len(accounts) == 1 else ""


def ensure_root():
    def current_id():
        try:
            return sh("shell", "id", timeout=15)
        except Exception:
            return ""

    uid = current_id()
    if "uid=0" not in uid:
        try:
            sh("root", timeout=20)
            time.sleep(2)
            uid = current_id()
        except Exception:
            pass
    if "uid=0" not in uid:
        try:
            uid = sh("shell", "su -c id", timeout=15)
        except Exception:
            uid = ""
    if "uid=0" not in uid:
        sys.exit("Thiết bị chưa có quyền root; vui lòng bật ROOT trong cài đặt MuMu rồi khởi động lại")


def kill_frida_processes():
    sh("shell", "ps -A | grep frida | awk '{print $2}' | xargs -r kill -9")


def stop_frida_server():
    global FRIDA_PROCESS
    if FRIDA_PROCESS and FRIDA_PROCESS.poll() is None:
        try:
            FRIDA_PROCESS.terminate()
            FRIDA_PROCESS.wait(timeout=3)
        except Exception:
            try:
                FRIDA_PROCESS.kill()
            except Exception:
                pass
    FRIDA_PROCESS = None
    kill_frida_processes()


def ensure_frida_server(port=27042):
    """Dùng phiên bản khớp tuyệt đối với máy tính và giữ dịch vụ chạy bằng phiên ADB thường trực."""
    global FRIDA_PROCESS
    stop_frida_server()
    try:
        import frida
        version = frida.__version__
    except Exception:
        sys.exit("Máy tính chưa cài frida; hãy chạy setup-environment.bat hoặc pip install -r requirements.txt")
    remote = "/data/local/tmp/frida-server-%s" % version
    if not sh("shell", "ls %s 2>/dev/null" % remote):
        abi = sh("shell", "getprop ro.product.cpu.abi") or "arm64-v8a"
        arch = {
            "arm64-v8a": "arm64", "armeabi-v7a": "arm", "armeabi": "arm",
            "x86_64": "x86_64", "x86": "x86",
        }.get(abi, "arm64")
        import lzma
        import urllib.request
        url = (
            "https://github.com/frida/frida/releases/download/%s/"
            "frida-server-%s-android-%s.xz" % (version, version, arch)
        )
        note("Đang tải %s" % url)
        packed = Path(tempfile.gettempdir()) / "plan-a-frida-server.xz"
        raw = Path(tempfile.gettempdir()) / "plan-a-frida-server"
        with urllib.request.urlopen(url, timeout=120) as response, open(packed, "wb") as target:
            target.write(response.read())
        with lzma.open(packed, "rb") as source, open(raw, "wb") as target:
            target.write(source.read())
        sh("push", str(raw), remote, timeout=180, check=True)
        sh("shell", "chmod 755 %s" % remote, check=True)
    command = [ADB] + (["-s", SERIAL] if SERIAL else []) + [
        "shell", "%s -P -l 0.0.0.0:%d" % (remote, port),
    ]
    FRIDA_PROCESS = subprocess.Popen(
        command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(30):
        if ":%d" % port in sh("shell", "ss -ltnp | grep %d" % port):
            ok("frida-server %s đang lắng nghe tại cổng %d" % (version, port))
            return
        if FRIDA_PROCESS.poll() is not None:
            break
        time.sleep(0.5)
    stop_frida_server()
    sys.exit("Khởi động frida-server thất bại; vui lòng kiểm tra quyền root và trạng thái cổng trên thiết bị")


def ensure_vending():
    if sh("shell", "pidof %s" % VENDING):
        return
    sh("shell", "monkey -p %s -c android.intent.category.LAUNCHER 1" % VENDING, timeout=30)
    for _ in range(20):
        time.sleep(1)
        if sh("shell", "pidof %s" % VENDING):
            time.sleep(2)
            return
    warn("Cửa hàng Google Play chưa khởi chạy; vui lòng mở thủ công rồi thử lại")


def ensure_network():
    if os.environ.get("PLAN_A_KEEP_NETWORK", "").strip().lower() in ("1", "true", "yes"):
        note("Giữ nguyên cấu hình proxy/mạng trên thiết bị (PLAN_A_KEEP_NETWORK=1)")
        return
    proxy = sh("shell", "settings get global http_proxy")
    if proxy and proxy not in ("null", ":0"):
        sh("shell", "settings put global http_proxy :0")
        warn("Đã xóa proxy thiết bị (trước đó là %s). Đặt PLAN_A_KEEP_NETWORK=1 nếu muốn giữ nguyên." % proxy)
    for package in ("com.github.metacubex.clash.meta", "com.github.kr328.clash"):
        if sh("shell", "pm list packages | grep -q %s && echo yes" % package):
            sh("shell", "am force-stop %s" % package)
            warn("Đã tạm tắt %s. Đặt PLAN_A_KEEP_NETWORK=1 nếu muốn giữ nguyên." % package)


def launch_app():
    sh("shell", "am force-stop %s" % PKG)
    time.sleep(1)
    sh("shell", "monkey -p %s -c android.intent.category.LAUNCHER 1" % PKG)
    for attempt in range(25):
        time.sleep(1)
        pid = sh("shell", "pidof %s" % PKG)
        if pid.strip().isdigit():
            if attempt >= 3:
                time.sleep(2)
            return int(pid)
    sh("shell", "am start -n %s/%s.LauncherActivity" % (PKG, PKG))
    for _ in range(10):
        time.sleep(1)
        pid = sh("shell", "pidof %s" % PKG)
        if pid.strip().isdigit():
            time.sleep(2)
            return int(pid)
    return 0


def _ui_root():
    sh("shell", "uiautomator dump /sdcard/plan_a_ui.xml")
    xml = sh("shell", "cat /sdcard/plan_a_ui.xml")
    return ET.fromstring(xml)


def ui_text():
    root = _ui_root()
    values = []
    for node in root.iter("node"):
        values.append(node.attrib.get("text", ""))
        values.append(node.attrib.get("content-desc", ""))
    return " ".join(value for value in values if value)


def open_subscriptions():
    sh(
        "shell",
        "am start -a android.intent.action.VIEW "
        "-d \"https://play.google.com/store/account/subscriptions\"",
        timeout=30,
    )
