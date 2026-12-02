# Scripts

Thư mục này chứa các công cụ hỗ trợ ngoài runtime của QGIS plugin.

- `docs/`: script tạo/cập nhật tài liệu Word. Cần `python-docx` và các file mẫu/ảnh đầu vào riêng.
- `validation/legacy/`: script kiểm định một lần cho dữ liệu SPOT6/QGIS 4 trong môi trường phát triển cũ.

## Lưu ý với scripts legacy

Các script trong `validation/legacy/` vẫn giữ một số đường dẫn tuyệt đối của máy dùng để kiểm định ban đầu (dữ liệu raster, QGIS profile, thư mục plugin). Chúng không được gọi bởi plugin hoặc release builder và không phải test tự động.

Trước khi chạy trên máy khác:
1. Cấu hình lại thư mục dữ liệu đầu vào và thư mục output.
2. Trỏ tới đúng QGIS Python/Processing runtime.
3. Trỏ tới plugin profile đang kiểm thử.
4. Không dùng script legacy làm bằng chứng thay thế cho test suite trong `tests/`.

Các script legacy được giữ lại để truy xuất quy trình và kết quả kiểm định cũ; không đưa chúng vào payload cài đặt.
