# Công cụ hỗ trợ Google One Plan A

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![tests](https://github.com/Redmig110/google-one-plan-a/actions/workflows/tests.yml/badge.svg)](https://github.com/Redmig110/google-one-plan-a/actions/workflows/tests.yml)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-blue.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS-lightgrey.svg)]()

Một công cụ **không chính thức** hỗ trợ quy trình đăng ký Google One. Thông qua ADB và Frida gọi Android Billing 9.1.0, công cụ cung cấp tính năng theo dõi màn hình thanh toán, đối chiếu đơn hàng, quản lý trạng thái nhiều tài khoản và tự động khôi phục khi mất kết nối, hỗ trợ máy điều khiển Windows và macOS.

> **Lưu ý quan trọng**
>
> - Dự án này không liên kết hay hợp tác với Google dưới bất kỳ hình thức nào.
> - Không cung cấp tính năng bẻ khóa quyền lợi, bỏ qua thanh toán, đăng ký miễn phí hay tự động mua hàng.
> - Nút «Đăng ký» luôn do người dùng **tự bấm thủ công** trên thiết bị; gói thực tế, thuế, giá và ngày hiệu lực căn cứ theo màn hình thanh toán Google Play.
> - Khoản 0 đồng trong kỳ hiện tại do `WITHOUT_PRORATION` tạo ra thường là **thu phí trả sau, không phải miễn phí**; các kỳ hóa đơn tiếp theo vẫn có thể bị thu đủ giá.
> - Chỉ sử dụng trên tài khoản và thiết bị do bạn sở hữu hoặc được phép thao tác, đồng thời tuân thủ quy định địa phương và điều khoản nền tảng.

## Tính năng

| Tính năng | Mô tả |
| --- | --- |
| Quy trình 3 bước | `30GB + Gmail Add On → 30GB + AI Ultra → AI Ultra` |
| Theo dõi màn hình thanh toán | Tự động nhận diện gói, số tiền và ngày hiệu lực; không hướng dẫn bấm khi trang không đúng kỳ vọng |
| Theo dõi song song đơn hàng | Kiểm tra đồng thời màn hình và cơ sở dữ liệu đơn hàng; nhận diện được cả khi đã hoàn tất sớm để tránh bấm trùng |
| Tự động khôi phục Billing | Tự động kết nối lại khi dịch vụ Billing ngắt kết nối và tiếp tục xử lý hàng đợi |
| Quản lý nhiều tài khoản | Tự động khớp tệp trạng thái JSON riêng theo email; tài khoản mới được tự động cấp bí danh số |
| Menu thường trực | Tự động quay lại menu sau khi hoàn tất, lỗi hoặc bị ngắt, không cần mở lại nhiều lần |
| Theo dõi đổi tài khoản | Tự phát hiện đổi tài khoản khi đang chờ chọn, và xác nhận lại bắt buộc trước khi chạy lệnh |
| Chống mở lặp khi khôi phục | Nếu máy cục bộ chưa kịp ghi nhưng đơn đã xong trên Play thì chỉ bổ sung trạng thái, không mở lại thanh toán |
| Tự động cài môi trường | Trên Windows, tự kiểm tra và cài Frida 16.5.9 + tải Android platform-tools (ADB) khi thiếu môi trường |
| Đa nền tảng | Hỗ trợ Windows `.bat`, macOS `.command`, kết nối ADB qua USB hoặc mạng |
| Hỗ trợ điền thẻ (thử nghiệm) | Chỉ hỗ trợ điền số thẻ, ngày hết hạn và CVV; không lưu, không bấm gửi, không xử lý xác minh ngân hàng |

## Quy trình hoạt động

```text
Khởi chạy và kết nối thiết bị
  ↓
Nhận diện tài khoản Google hiện tại, khớp trạng thái cục bộ
  ↓
Truy vấn ProductDetails / Offers
  ↓
Mở màn hình thanh toán Google Play
  ↓
Theo dõi song song: màn hình thanh toán + cơ sở dữ liệu đơn hàng của tài khoản hiện tại
  ├─ Đã có đơn hoàn tất → Lưu trạng thái ngay, không cho bấm lặp
  └─ Trang khớp kỳ vọng → Nhắc người dùng bấm thủ công «Đăng ký»
  ↓
Đơn hàng được ghi nhận, lưu purchaseToken và giai đoạn
  ↓
Tiếp tục bước tiếp theo hoặc quay lại menu thường trực
```

### Ba giai đoạn

| Giai đoạn | Thay đổi gói | Mô tả |
| --- | --- | --- |
| `initial` | Thêm mới `g1.30gb + g1.workspace_addon` | Đăng ký bước 1 |
| `add-ultra` | Giữ 30GB, thay Gmail Add On bằng `g1.ai.pro` | Dùng tham số thay thế cấp item |
| `strip-base` | Gỡ 30GB, chỉ giữ lại Ultra | Ultra dùng `KEEP_EXISTING`, không đặt offerToken và không đặt chế độ thay thế toàn cục |

Bước 3 có thể áp dụng trì hoãn: chu kỳ hiện tại vẫn hiển thị `30GB + Ultra`, nhưng lần thanh toán tiếp theo chỉ còn Ultra. Vui lòng đối chiếu hóa đơn thực tế trên trang Gói thuê bao của Google Play.

## Yêu cầu môi trường

### Máy điều khiển

- Windows hoặc macOS
- Python 3.9+ (khuyên dùng Python 3.10–3.12)
- Android Platform Tools (ADB) — trên Windows có thể tự động tải qua `setup-environment.bat` hoặc khi chạy `PlanA_30GB_Gmail_to_Ultra.bat`
- Cần kết nối mạng ở lần đầu để cài thư viện và tải `frida-server`

### Thiết bị Android

- Điện thoại hoặc giả lập Android (ví dụ MuMu Player 12) đã bật quyền root
- Đã bật gỡ lỗi ADB
- Đã cài đặt Google Play và Google One
- Đã đăng nhập tài khoản Google mục tiêu và thiết lập phương thức thanh toán
- Trước khi bắt đầu `initial`, tài khoản không nên đang có sẵn tổ hợp gói mục tiêu

## Bắt đầu nhanh

### Lấy mã nguồn

```bash
git clone https://github.com/Redmig110/google-one-plan-a.git
cd google-one-plan-a
```

Hoặc tải tệp ZIP của kho lưu trữ rồi giải nén để sử dụng.

### Windows

1. Cài đặt Python 3.10–3.12 (nhớ tích chọn **"Add Python to PATH"**).
2. Nhấp đúp để chạy:

   ```text
   PlanA_30GB_Gmail_to_Ultra.bat
   ```

   - Nếu máy **thiếu Frida hoặc ADB**, tệp `.bat` sẽ **tự động gọi `setup_env.py`** để cài đặt Frida 16.5.9 và tải Android `platform-tools` (ADB) chính thức từ Google.
   - Bạn cũng có thể chạy riêng `setup-environment.bat` bất cứ lúc nào để cài đặt hoặc tự kiểm tra môi trường và kết nối giả lập MuMu.

3. Nếu muốn cài thủ công bằng dòng lệnh:

   ```bat
   python setup_env.py
   ```

   hoặc:

   ```bat
   python -m pip install -r requirements.txt
   adb devices
   ```

### macOS

Hỗ trợ cả Apple Silicon và Intel Mac. Lần chạy đầu tiên sẽ tự tạo `.venv` và cài đặt thư viện phụ thuộc:

```bash
chmod +x PlanA_mac.command
./PlanA_mac.command
```

Xem hướng dẫn chi tiết về Homebrew và cấu hình ADB tại [README_MAC.md](README_MAC.md).

### Tùy chỉnh đường dẫn ADB

```bash
# Máy điều khiển macOS / Linux
export ADB_PATH="/duong-dan-day-du/adb"
```

```bat
:: Windows
set ADB_PATH=C:\duong-dan-day-du\adb.exe
```

## Menu

| Tùy chọn | Chức năng |
| --- | --- |
| `1` | Xem Offer và gói đăng ký hiện tại (chỉ đọc) |
| `2` | Chạy trọn bộ 3 bước, tự động bỏ qua các bước đã hoàn thành |
| `3` | Tiếp tục từ bước 1 |
| `4` | Tiếp tục từ bước 2 |
| `5` | Tiếp tục từ bước 3 |
| `6` | Hỗ trợ điền thẻ (thử nghiệm), không lưu và không tự bấm gửi |
| `0` | Thoát menu thường trực |

Tất cả các bước đăng ký **không yêu cầu gõ `y` trong terminal**. Bạn chỉ cần bấm thủ công nút «Đăng ký» trên thiết bị sau khi script thông báo đã đối chiếu xong.

## Tài khoản và quyền riêng tư

- Menu hiển thị “Bí danh → Email → Bước đã hoàn thành”, không cần nhớ bí danh số.
- Khi chờ chọn, script kiểm tra đổi tài khoản mỗi 2 giây và xác nhận lại lần nữa trước khi thực thi.
- Trạng thái đơn hàng được lưu cục bộ trong `multiline-ultra-report/`.
- Thư mục này chứa email, `purchaseToken` và bộ nhớ đệm đơn hàng, đã được loại trừ trong `.gitignore`; **không chia sẻ hoặc commit**.
- Dữ liệu thẻ nhập trên terminal được ẩn hoàn toàn, không ghi vào tệp dự án; bước lưu thẻ và xác minh ngân hàng luôn do người dùng tự thực hiện.
- Không hỗ trợ lưu thẻ hàng loạt, tự động bấm gửi thẻ hay vượt qua xác minh.

## Khắc phục sự cố

| Hiện tượng | Cách xử lý |
| --- | --- |
| Google Play văng ngay khi mở | Bản Frida preload cũ có thể làm hỏng zygote. Phiên bản hiện tại dùng `-P --disable-preload`; dừng `frida-server` tồn đọng rồi mở lại Play, không nên xóa dữ liệu Play trước |
| Bước 2 cứ truy vấn Offers mãi | Phiên bản hiện tại tự kết nối lại khi Billing ngắt; hãy cập nhật mã nguồn mới nhất |
| Đã đăng ký nhưng vẫn chờ trang | Script đã theo dõi song song màn hình và cơ sở dữ liệu đơn hàng; đơn đã ghi nhận sẽ tự bổ sung trạng thái, không bấm lặp |
| Đổi tài khoản vẫn hiện email cũ | Phiên bản hiện tại tự làm mới ở nền và xác nhận lại tài khoản trước khi chạy |
| Không tìm thấy ADB | Chạy `setup-environment.bat` trên Windows, hoặc cài Platform Tools / đặt `ADB_PATH` |
| Không đọc được cơ sở dữ liệu đơn hàng | Kiểm tra quyền root, tài khoản Google hiện tại và bộ nhớ đệm Play; không sao chép token của tài khoản khác |
| Báo *Your purchase couldn't be completed / Play country matches your country of residence* | Lỗi kiểm tra quốc gia từ phía Google Play. Hãy kiểm tra cài đặt **Quốc gia và hồ sơ** trong Google Play / `pay.google.com` khớp với quốc gia cư trú và mạng hiện tại. Nếu bạn cấu hình proxy trên Android và không muốn script tự xóa proxy, đặt `set PLAN_A_KEEP_NETWORK=1` (Windows) hoặc `export PLAN_A_KEEP_NETWORK=1` (macOS) trước khi chạy |

## Phát triển và kiểm thử

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m py_compile multiline_ultra.py plan_a_device.py plan_a_menu.py card_fill.py setup_env.py
bash -n PlanA_mac.command
python -m zipfile -t modules/module_910.apk
```

Bộ kiểm thử không kết nối thiết bị thật, không phát sinh giao dịch mua và không dùng thẻ hay tài khoản thật. GitHub Actions chạy kiểm thử ngoại tuyến trên Ubuntu, Windows và macOS.

## Cấu trúc dự án

```text
.
├── multiline_ultra.py             # Quy trình Billing, theo dõi thanh toán, đơn hàng và quản lý trạng thái
├── plan_a_device.py               # ADB, root, Frida và giao diện Android
├── plan_a_menu.py                 # Menu thường trực, khớp tài khoản và theo dõi đổi tài khoản
├── card_fill.py                   # Hỗ trợ điền thẻ thử nghiệm, không lưu, không tự bấm gửi
├── setup_env.py                   # Script tự động kiểm tra và cài đặt môi trường (Python, Frida, ADB)
├── PlanA_30GB_Gmail_to_Ultra.bat  # Trình khởi chạy Windows (tự gọi setup_env.py nếu thiếu môi trường)
├── setup-environment.bat          # Trình cài đặt môi trường một chạm cho Windows
├── PlanA_mac.command              # Trình khởi chạy macOS
├── modules/module_910.apk         # Mô-đun Android Billing 9.1.0
├── tests/                         # Kiểm thử đơn vị ngoại tuyến
├── README_MAC.md                  # Hướng dẫn chi tiết cho macOS
└── LICENSE                        # MIT
```

## Đóng góp

Hoan nghênh các Issue hoặc Pull Request tập trung vào:

- Cải thiện độ ổn định nhận diện màn hình thanh toán và đơn hàng
- Cải thiện khôi phục đa tài khoản và chẩn đoán lỗi
- Hoàn thiện tài liệu Windows / macOS và kiểm thử ngoại tuyến

Vui lòng không gửi tài khoản thật, cơ sở dữ liệu đơn hàng, mã mua hàng (`purchaseToken`), thông tin thẻ hoặc dữ liệu cá nhân khác.

## Giấy phép (License)

Phát hành mã nguồn mở theo giấy phép [MIT License](LICENSE). Người dùng tự chịu trách nhiệm đối với các gói đăng ký, chi phí và thao tác tài khoản phát sinh khi sử dụng dự án này.
