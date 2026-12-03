# Plan A phiên bản macOS

Hỗ trợ cả Apple Silicon và Intel Mac. Chương trình chính chỉ mở và theo dõi màn hình thanh toán, **không tự động bấm đăng ký**; menu giữ trạng thái thường trực và tự động nhận diện khi đổi tài khoản.

## 1. Chuẩn bị Python và ADB

Khuyên dùng Python 3.10–3.12. Nếu dùng Homebrew, chạy:

```bash
brew install python@3.12
brew install --cask android-platform-tools
```

Kiểm tra cài đặt:

```bash
python3 --version
adb version
```

Chương trình cũng tự động tìm ADB ở các vị trí phổ biến sau:

- `~/Library/Android/sdk/platform-tools/adb`
- `/opt/homebrew/bin/adb`
- `/usr/local/bin/adb`
- `/usr/bin/adb`

Nếu ADB nằm ở thư mục khác, hãy chỉ định trước khi chạy:

```bash
export ADB_PATH="/duong-dan-cua-ban/adb"
```

## 2. Chuẩn bị thiết bị Android

Cần một điện thoại hoặc giả lập Android đã bật quyền root và bật gỡ lỗi ADB. Thiết bị cần cài sẵn Google Play và Google One, đăng nhập tài khoản mục tiêu và thêm phương thức thanh toán.

Sau khi cắm cáp USB, kiểm tra:

```bash
adb devices
```

Nếu dùng ADB qua mạng, kết nối trước bằng:

```bash
adb connect IP_thiet_bi:cong
```

Phiên bản Mac không phụ thuộc đường dẫn MuMu của Windows; dùng ADB qua USB hoặc mạng đều được.

## 3. Khởi chạy

Sau khi giải nén, vào thư mục dự án và chạy:

```bash
chmod +x PlanA_mac.command
./PlanA_mac.command
```

Bạn cũng có thể nhấp đúp `PlanA_mac.command` trong Finder. Lần chạy đầu tiên sẽ tự động:

1. Tạo môi trường ảo `.venv` ngay trong dự án, không ảnh hưởng Python hệ thống.
2. Cài đặt thư viện Frida theo `requirements.txt`.
3. Mở menu thường trực tiếng Việt.

Ở lần tiêm Frida đầu tiên, cần có kết nối mạng để tải `frida-server` cho Android khớp phiên bản Frida trên máy tính.

## 4. Cách sử dụng

- Menu tự đọc email Google hiện tại và khớp bản lưu tài khoản.
- Khi chờ chọn, chương trình theo dõi đổi tài khoản và xác nhận lại một lần nữa trước khi thực thi.
- Mỗi bước sẽ theo dõi và đối chiếu màn hình thanh toán trước khi nhắc bạn bấm thủ công «Đăng ký».
- Đơn hàng đã hoàn tất sẽ được nhận diện trực tiếp, không yêu cầu bấm lại.
- Sau khi hoàn tất hoặc gặp lỗi sẽ tự động quay lại menu; nhấn `0` để thoát.

Bí danh tài khoản, mã mua hàng và bộ nhớ đệm đơn hàng sẽ được tạo lại trong thư mục cục bộ `multiline-ultra-report/`. Không gửi kèm thư mục này khi chia sẻ dự án.

## 5. Hỗ trợ điền thẻ

Bản Mac cũng hỗ trợ tùy chọn `6` trong menu. Hãy mở sẵn trang thêm thẻ trên thiết bị; script chỉ hỗ trợ điền số thẻ, ngày hết hạn và CVV, không lưu, không tự bấm gửi và không ghi thông tin thẻ vào dự án hay nhật ký.

## 6. Sự cố thường gặp

**Báo không tìm thấy Python**: Cài Python 3, hoặc đặt `PYTHON_BIN=/duong-dan-day-du/python3`.

**Báo không tìm thấy adb**: Cài Android Platform Tools, hoặc đặt `ADB_PATH`.

**Báo không có thiết bị / không có root**: Kiểm tra `adb devices`, cấp quyền gỡ lỗi USB và trạng thái root của thiết bị.

**Nhấp đúp không mở được**: Chạy trực tiếp `./PlanA_mac.command` trong Terminal để xem thông báo lỗi chi tiết.

## 7. Tự kiểm tra ngoại tuyến

```bash
python3 -m unittest discover -s tests -v
python3 -m py_compile multiline_ultra.py plan_a_device.py plan_a_menu.py card_fill.py setup_env.py
bash -n PlanA_mac.command
```
