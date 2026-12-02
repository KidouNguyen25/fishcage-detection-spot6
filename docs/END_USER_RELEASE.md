# Hướng dẫn phát hành người dùng — SPOT6 Cage Detection 0.6.0

**Author:** Nguyễn Đức Toàn

## Chọn bộ cài

Chọn một bộ cài cho mỗi QGIS profile:

| Bộ cài | Dùng cho | Có AI runtime/model |
|---|---|---|
| `SPOT6CageDetectionSetup-0.6.0-Traditional-x64.exe` | `01 → 03 → 04 → 05 → 06 → 07 → 08` | Không |
| `SPOT6CageDetectionSetup-0.6.0-AI-x64.exe` | `01 → 02 → 05 → 06 → 07 → 08` | Có, CPU-only |

Hai bộ cài dùng chung plugin ID và không cài chồng trong một profile. Bộ cài
mới sẽ Repair/Upgrade edition hiện có; đóng QGIS trước khi cài.

Để chạy hai edition song song, dùng các Setup mới:

| Bộ cài song song | Plugin ID | Processing provider ID |
|---|---|---|
| `SPOT6CageDetectionSetup-0.6.0-AI-Parallel-x64.exe` | `spot6_cage_detection_ai` | `spot6cage_ai` |
| `SPOT6CageDetectionSetup-0.6.0-Traditional-Parallel-x64.exe` | `spot6_cage_detection_traditional` | `spot6cage_traditional` |

Hai bản song song dùng thư mục dữ liệu và AppId riêng; có thể cài cả hai vào
cùng profile QGIS. Chúng không thay thế các Setup 0.6.0 cũ.

## Input contract

Ảnh SPOT6 RGB phải đi qua `01` rồi chọn một trong hai phương pháp: `03` K-means
Traditional hoặc `02` YOLO OBB AI. `04` chỉ nhận raster đã phân đoạn, không tự
chuyển RGB sang raster nhãn. Raster phân đoạn sẵn dùng path nâng cao
`01 → 04 → 05 → 06 → 07 → 08`.

## Output contract

Các bước ghi intermediate vào work folder. Output cuối là `cages_final.gpkg`,
báo cáo là `qc_report.json` và `qc_report.txt`. GPKG phải mở lại được từ disk.

## Cài đặt và gỡ cài đặt

Installer per-user, không cần administrator, CUDA, Internet hoặc Python hệ
thống. QGIS 3.44.11 và 4.2.1 là các phiên bản nằm trong release gate. Repair
chỉ phục hồi file do sản phẩm quản lý; gỡ cài đặt không xóa raster/GPKG hoặc
thư mục kết quả của người dùng.
