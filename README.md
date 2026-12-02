# SPOT6 Cage Detection

Plugin QGIS Processing để nhận diện, phân loại và hậu xử lý vùng lồng bè nuôi trồng thủy sản từ ảnh vệ tinh SPOT6.

> **Trạng thái mô hình:** model `spot6_human_v3` hiện được đánh dấu `PILOT_UNVALIDATED`. Kết quả phải được kiểm tra chuyên môn trước khi sử dụng hoặc công bố; không diễn giải trạng thái này thành độ chính xác đã được chứng nhận.

## Cấu trúc repository

```text
plugin/spot6_cage_detection/   QGIS plugin, provider, Processing algorithms
  algorithms/                 Các bước preflight, detect, classify, vectorize, QC
  core/                       Cấu hình, hình học, release integrity, install identity
installer/                    Bộ tạo payload, xác minh cài đặt, PowerShell và Inno Setup
tests/                        Unit tests cho release builder, identity, PE imports, verifier
scripts/                      Công cụ tài liệu và kiểm định dữ liệu
docs/                         Tài liệu kỹ thuật và hướng dẫn người dùng
archive/                      Snapshot mã nguồn và manifest cũ lấy từ Drive
```

Mã plugin được đóng gói từ `plugin/spot6_cage_detection`; không cài trực tiếp thư mục repository vào QGIS.

## Các edition

- **AI:** YOLO OBB với runtime Python CPU và model được khóa theo release manifest. Runtime và model được kiểm tra trước khi phát hành.
- **Traditional:** phân đoạn K-means và các bước vector hóa/hậu xử lý, không yêu cầu model hoặc runtime AI riêng.
- **Parallel install:** AI và Traditional có plugin ID, provider ID, thư mục dữ liệu và App ID riêng để có thể tồn tại đồng thời. Bản cài cũ vẫn dùng identity legacy.

QGIS là front-end điều phối. Runtime AI, weights và dữ liệu do ứng dụng quản lý được đặt trong thư mục dữ liệu riêng theo edition. Manifest SHA-256 chỉ quản lý các file do release sở hữu; không tự ý sửa dữ liệu đầu ra hoặc thiết lập người dùng.

## Kiểm thử cục bộ

Yêu cầu Python 3.9 trở lên và pytest. Các bài test hiện tại không yêu cầu cài QGIS vào Python môi trường phát triển.

```powershell
python -m pytest -q tests
python -m compileall -q plugin scripts tests installer/build_offline_release.py installer/pe_imports.py installer/verify_install.py
```

Một số test tích hợp PowerShell/release chỉ chạy khi có môi trường Windows hoặc payload phát hành tương ứng. Xem phần skip reason khi chạy:

```powershell
python -m pytest -q -rs tests
```

## Tạo bộ cài Windows

Cần Inno Setup Compiler (`ISCC.exe`). Script tìm compiler theo thứ tự:
1. `installer/toolchain/InnoSetup-6.7.3/ISCC.exe`
2. `iscc.exe` trong PATH.

### Traditional

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\installer\make_setup.ps1 -Edition Traditional -AllowDirty
```

### AI offline

Cần cung cấp runtime Python CPU đã chuẩn bị, weights, model metadata và file cấu hình tương ứng. Không có weights hoặc runtime AI nhị phân được lưu trong repository.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\installer\make_setup.ps1 -Edition AI -Runtime <cpu-runtime-folder> -Weights <best.pt> -ModelJson <model.json> -Config <spot6_model.yaml> -AllowDirty
```

Bộ cài kiểm tra manifest, hash các file được quản lý, plugin ID và trạng thái enable trong các profile QGIS3/QGIS4. Nếu bước cài đặt hoặc xác minh thất bại, script cài đặt thực hiện rollback theo transaction.

## Ghi chú phát triển

Các script trong `scripts/validation/legacy/` là công cụ kiểm định cũ, có thể chứa đường dẫn tuyệt đối theo máy gốc; xem `scripts/README.md` trước khi chạy. Chúng không thuộc runtime plugin hoặc payload phát hành.

- `installer/pe_imports.py` phân tích PE import và delay-import mà không thực thi binary hoặc phụ thuộc thư viện ngoài.
- `installer/verify_install.py` chỉ dùng standard library để có thể chạy trong môi trường cài đặt độc lập.
- `plugin/spot6_cage_detection/core/install_identity.py` là identity mặc định của source checkout. Release builder thay nội dung file này trong từng payload bằng identity của edition được build.
- `archive/` chỉ để tra cứu snapshot; không dùng làm source build hiện hành.
- Không đưa weights, runtime nhị phân, dữ liệu ảnh gốc hoặc payload build vào Git.
