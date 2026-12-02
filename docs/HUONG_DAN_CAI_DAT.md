# Hướng dẫn cài đặt SPOT6 Cage Detection 0.6.0

## Chọn bộ cài

Chọn **Traditional** nếu cần phân đoạn ảnh RGB bằng xử lý ảnh truyền thống.
Chọn **AI** nếu cần YOLO OBB. Hai bộ cài thường dùng chung plugin ID nên không
cài chồng trong cùng QGIS profile; chạy bộ cài mới để Repair/Upgrade edition.

Nếu cần chạy cả hai edition song song, dùng hai file có hậu tố `-Parallel`:

- `SPOT6CageDetectionSetup-0.6.0-AI-Parallel-x64.exe` — provider `spot6cage_ai`.
- `SPOT6CageDetectionSetup-0.6.0-Traditional-Parallel-x64.exe` — provider `spot6cage_traditional`.

Hai file này có plugin ID, thư mục dữ liệu và AppId riêng nên có thể cùng bật
trong một profile QGIS.

## Cài đặt

1. Đóng toàn bộ QGIS 3 và QGIS 4.
2. Chạy file Setup tương ứng bằng tài khoản Windows đang dùng QGIS. Với bản
   song song, chạy lần lượt cả hai file `-Parallel`.
3. Installer sẽ tự tạo profile mặc định nếu QGIS đã được cài nhưng chưa từng
   mở. Chỉ chạy lại Setup nếu installer báo rõ rằng không tìm thấy profile.
4. Mở lại QGIS và kiểm tra Processing Toolbox có provider **SPOT6 Cage Detection**.

Installer là per-user, không cần quyền administrator. Traditional không cài
YOLO, model AI, `torch`, `ultralytics` hay AI runtime. AI cài portable CPU
runtime, model và config trong `%LOCALAPPDATA%\SPOT6CageDetection`.

## Repair và gỡ cài đặt

Đóng QGIS trước khi Repair. Health check chỉ sửa file do sản phẩm quản lý và
không xóa raster, GeoPackage hoặc thư mục kết quả của người dùng. Gỡ cài đặt
không xóa dữ liệu kết quả người dùng.
