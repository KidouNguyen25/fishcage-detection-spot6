# -*- coding: utf-8 -*-
"""Viet lai hoan toan 'HD su dung SPOT6 Cage Detection - Ban AI.docx' dua tren
ban 0.6.0-AI THAT (SPOT6CageDetectionSetup-0.6.0-AI-x64.exe, model spot6_human_v3),
da cai va chay thu that tren QGIS 4.2.2 trong phien nay."""
import docx
from docx.shared import Emu, Pt
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

TEMPLATE = r"D:\01_Projects\Qgis_debug\_validation\spot6\HD_SPOT6_backup_before_ai_section.docx"
OUT = r"D:\01_Projects\Qgis_debug\HD sử dụng SPOT6 Cage Detection - Bản AI.docx"
SHOTS = r"D:\01_Projects\Qgis_debug\_validation\spot6\shots"
IMG_W = Emu(5731510)

doc = docx.Document(TEMPLATE)

body = doc.element.body
for child in list(body):
    tag = child.tag.split("}")[-1]
    if tag in ("p", "tbl"):
        body.remove(child)

NUM_BULLET = ("3", "0")

# Word COM lien tuc gop so cac danh sach numPr rieng biet (du numId/abstractNumId/nsid
# deu khac nhau) thanh MOT day so lien tuc khi render PDF, ke ca sau khi resave qua Word.
# Day la mot Word rendering quirk voi cac numPr insert bang python-docx/oxml - khong sua
# duoc bang cach them numId moi. Giai phap chac chan: khong dung w:numPr cho danh sach
# buoc, ma danh so THU CONG bang van ban ("1.", "2.", ...) voi thut le giong list that.


def add_numPr(paragraph, numbering):
    num_id, ilvl = numbering
    pPr = paragraph._p.get_or_add_pPr()
    numPr = OxmlElement("w:numPr")
    ilvl_el = OxmlElement("w:ilvl"); ilvl_el.set(qn("w:val"), ilvl)
    numId_el = OxmlElement("w:numId"); numId_el.set(qn("w:val"), num_id)
    numPr.append(ilvl_el); numPr.append(numId_el)
    pPr.append(numPr)


def add_p(text="", style=None, numbering=None, bold=False, italic=False, align=None):
    p = doc.add_paragraph(style=style)
    if align is not None:
        p.alignment = align
    if text:
        r = p.add_run(text)
        if bold:
            r.bold = True
        if italic:
            r.italic = True
    if numbering:
        add_numPr(p, numbering)
    return p


def add_numbered_list(items):
    """Danh sach danh so THU CONG (khong dung w:numPr) - xem ghi chu o tren ve Word
    render quirk. Thut le hanging-indent giong danh sach that cua Word."""
    for i, text in enumerate(items, start=1):
        p = doc.add_paragraph()
        pf = p.paragraph_format
        pf.left_indent = Pt(35.7)
        pf.first_line_indent = Pt(-17.85)
        pf.tab_stops.add_tab_stop(Pt(35.7))
        p.add_run(f"{i}.\t{text}")


def add_table_borders(table):
    tblPr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"), "single"); el.set(qn("w:sz"), "4")
        el.set(qn("w:space"), "0"); el.set(qn("w:color"), "808080")
        borders.append(el)
    tblPr.append(borders)


def shade_header_row(table):
    for cell in table.rows[0].cells:
        for run in cell.paragraphs[0].runs:
            run.bold = True
        tcPr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), "E7E6E6")
        tcPr.append(shd)


def build_table(header, rows):
    table = doc.add_table(rows=1 + len(rows), cols=len(header))
    table.style = doc.styles["Normal Table"]
    add_table_borders(table)
    for j, h in enumerate(header):
        table.rows[0].cells[j].text = h
    for i, row in enumerate(rows, start=1):
        for j, val in enumerate(row):
            table.rows[i].cells[j].text = val
    shade_header_row(table)
    return table


def add_picture(caption, filename):
    add_p(caption)
    img_p = add_p("")
    img_p.alignment = 1
    img_p.add_run().add_picture(f"{SHOTS}\\{filename}", width=IMG_W)
    add_p("")


# ===========================================================================
# TRANG TIEU DE
# ===========================================================================
add_p("HƯỚNG DẪN CÀI ĐẶT VÀ SỬ DỤNG", style="Title")
add_p("BỘ CÔNG CỤ NHẬN DIỆN LỒNG BÈ TỪ ẢNH VỆ TINH SPOT‑6 — BẢN AI", style="Title")
add_p(
    "SPOT6 Cage Detection 0.6.0 — bản AI (YOLO OBB, model spot6_human_v3, đóng gói sẵn "
    "runtime CPU) — chuỗi Processing chạy trong QGIS",
    italic=True, align=1)

# ===========================================================================
# PHAN I. GIOI THIEU CHUNG
# ===========================================================================
doc.add_heading("PHẦN I. GIỚI THIỆU CHUNG", level=1)
add_p(
    "SPOT6 Cage Detection bản AI nhận diện lồng bè / ô nuôi trồng thuỷ sản trên ảnh vệ "
    "tinh SPOT‑6 bằng YOLO OBB (khung xoay) với model huấn luyện riêng cho SPOT‑6 — "
    "spot6_human_v3. Đây là bộ cài .exe độc lập, tự chứa toàn bộ runtime Python + model + "
    "cấu hình, không cần cài Python, không cần GPU, không phụ thuộc bất kỳ plugin nào khác.")
add_p(
    "Có một bản khác — bản “truyền thống” (K‑means, không dùng AI) — là tài liệu riêng "
    "“HD sử dụng SPOT6 Cage Detection.docx”. Hai bản dùng chung số hiệu phiên bản 0.6.0 "
    "nhưng là hai gói cài .exe riêng biệt, cài song song không xung đột (thư mục dữ liệu, "
    "hồ sơ QGIS plugin đều khác tên).")
add_p("Điểm khác biệt của bản AI so với bản truyền thống", bold=True)
add_p(
    "Bản AI thay bước phân cụm K‑means bằng bước 02 – phát hiện ứng viên lồng bè bằng "
    "YOLO OBB, chạy trong một runtime Python CPU đóng gói sẵn bên trong bộ cài "
    "(%LOCALAPPDATA%\\SPOT6CageDetection\\runtime) — không tải gì thêm, không dùng chung "
    "venv với bất kỳ plugin nào khác. Model và cách tiền xử lý ảnh (chuẩn hoá percentile, "
    "thứ tự kênh BGR, resize INTER_CUBIC) được khoá cứng theo bản phát hành: không thể "
    "chạy weights ngoài.")
add_p(
    "Bản AI có thêm bước “00 – Chạy nhanh” dành riêng cho người dùng cuối: chỉ cần chọn "
    "ảnh và thư mục kết quả, mọi tham số còn lại (model, ngưỡng, tile) đã được khoá sẵn "
    "theo bản phát hành. Đây là lối vào được khuyến nghị; bước “99 – Chạy toàn bộ quy "
    "trình” vẫn còn cho ai cần chỉnh tay ngưỡng confidence / cạnh tile / weights.")
add_p(
    "Trạng thái đánh giá — đọc trước khi dùng: theo metadata.txt của bản phát hành, "
    "\u201cBản spot6_human_v3 là PILOT_UNVALIDATED: kết quả phải được rà soát, không được "
    "công bố như độ chính xác tổng quát\u201d. Model tự báo cáo val_mAP50 = 0,9602 và "
    "val_mAP50‑95 = 0,7722 (huấn luyện “Kaggle T4x2, 132 epoch” — xem model.json đóng gói "
    "cùng weights) — đây là số liệu do chính lượt huấn luyện tự báo cáo, CHƯA được kiểm "
    "chứng độc lập trên một tập tham chiếu ngoài. Phụ lục A ghi lại một lượt kiểm thử thật "
    "trên ảnh SPOT‑6 mẫu để người đọc tự đối chiếu.")

# ===========================================================================
# PHAN II. CAI DAT
# ===========================================================================
doc.add_heading("PHẦN II. CÀI ĐẶT", level=1)
doc.add_heading("2.1. Yêu cầu trước khi cài", level=2)
add_p(
    "Bộ cài kiểm tra máy đã có QGIS 3 hoặc QGIS 4 hay chưa (dò thư mục hồ sơ QGIS trong "
    "%APPDATA%\\QGIS) trước khi hoàn tất cài đặt. Nếu chưa từng mở QGIS lần nào, hồ sơ mặc "
    "định có thể chưa tồn tại — hãy cài và MỞ QGIS ít nhất một lần (để nó tự tạo hồ sơ "
    "mặc định), đóng lại, rồi mới chạy Setup của SPOT6 Cage Detection. Nếu chạy Setup mà "
    "vẫn báo “Không tìm thấy QGIS 3 hoặc QGIS 4 trên máy”, đây chính là nguyên nhân.")
doc.add_heading("2.2. Chạy bộ cài đặt", level=2)
add_numbered_list([
    "Đóng QGIS.",
    "Chạy tệp SPOT6CageDetectionSetup-0.6.0-AI-x64.exe (wizard Inno Setup).",
    "Bấm Next / Install → Finish. Bộ cài giải nén runtime CPU (torch/ultralytics/rasterio/"
    "shapely/opencv) và model spot6_human_v3 vào %LOCALAPPDATA%\\SPOT6CageDetection, đồng "
    "thời chép plugin vào (các) hồ sơ QGIS phát hiện được trên máy.",
    "Bộ cài kiểm tra toàn vẹn theo SHA‑256 (release_manifest.json) và giữ một bản sao "
    "recovery cache offline; nếu tệp bị hỏng, menu “Sức khỏe & Sửa chữa” hoặc các bước "
    "Processing (00/01/02) sẽ tự phát hiện và tự phục hồi trước khi chạy.",
])
doc.add_heading("2.3. Bật và kiểm tra trong QGIS", level=2)
add_p(
    "Mở lại QGIS. Nếu plugin ở trạng thái experimental, vào Plugins → Manage and Install "
    "Plugins → Settings → bật “Show also experimental plugins”, rồi bật “SPOT6 Cage "
    "Detection”.")
add_p(
    "Mở Processing → Toolbox (Ctrl+Alt+T). Trong Toolbox xuất hiện nhóm “SPOT6 Cage "
    "Detection” với 9 thuật toán: 00 (Chạy nhanh), 01, 02, 04, 05, 06, 07, 08 và (nhóm "
    "“Nâng cao”) 99 – Chạy toàn bộ quy trình. Không có bước K‑means hay SAM2 trong bản này.")

# ===========================================================================
# PHAN III. SU DUNG
# ===========================================================================
doc.add_heading("PHẦN III. SỬ DỤNG", level=1)
doc.add_heading("3.1. Cách dùng khuyến nghị — “00 – Chạy nhanh”", level=2)
add_numbered_list([
    "Nạp ảnh SPOT‑6 vào QGIS (Layer → Add Raster Layer).",
    "Processing Toolbox → SPOT6 Cage Detection → “00 – Chạy nhanh — phát hiện lồng bè "
    "SPOT6”.",
    "Chọn “Ảnh SPOT6 RGB đầu vào”; tuỳ chọn thêm “Lớp tham chiếu nhãn tay” nếu đã có "
    "polygon kiểm định để tính Precision/Recall/F1; chọn “Thư mục kết quả”.",
    "Bấm Run. Model, ngưỡng confidence, cạnh tile và cách tiền xử lý ảnh đều đã khoá theo "
    "bản phát hành — không cần chỉnh gì thêm.",
    "Kết thúc, mở cages_final.gpkg và qc_report.json trong thư mục kết quả; đối chiếu bằng "
    "mắt với ảnh gốc trước khi dùng số liệu.",
])
add_picture(
    "Hình 1. Hộp thoại “Chạy nhanh — phát hiện lồng bè SPOT6” — chỉ 3 tham số: ảnh đầu "
    "vào, lớp tham chiếu (tùy chọn), thư mục kết quả.",
    "q4_spot6_ai_real_gui_quickrun_top.png")

doc.add_heading("3.2. Chạy có kiểm soát tham số — bước 99 (nâng cao)", level=2)
add_p(
    "Dành cho ai muốn tự chỉnh ngưỡng confidence hoặc cạnh tile thay vì dùng mặc định của "
    "bản phát hành. Mở “99 – Chạy toàn bộ quy trình SPOT6”, “Kiểu đầu vào” = “Ảnh SPOT6 + "
    "AI (YOLO OBB)”. Có thể chỉ định lại weights .pt, ngưỡng confidence, cạnh tile; để "
    "trống weights sẽ dùng model đã khoá theo bản phát hành. KHÔNG thể trỏ sang một model "
    ".pt tuỳ ý khác của bản phát hành — công cụ sẽ từ chối chạy (\u201cBản phát hành đã "
    "khóa weights theo manifest; không chạy weights bên ngoài\u201d).")

doc.add_heading("3.3. Các bước xử lý và mã Processing", level=2)
build_table(
    ["Bước", "Tên hiển thị", "Mã Processing", "Việc thực hiện"],
    [
        ["00", "Chạy nhanh — phát hiện lồng bè SPOT6", "spot6cage:quick_run",
         "Lối vào cho người dùng cuối: gọi 99 với ENTRY=AI, weights/tham số theo mặc định "
         "phát hành."],
        ["01", "Kiểm tra ảnh SPOT6 (preflight)", "spot6cage:preflight",
         "Đọc CRS, GSD, số band, nodata; so GSD ảnh với GSD huấn luyện model (1,5 m); ghi "
         "run_manifest.json."],
        ["02", "Phát hiện lồng bè (YOLO OBB)", "spot6cage:detect_candidates",
         "Quét ảnh theo tile chồng lấn, chạy YOLO OBB với tiền xử lý percentile/BGR/"
         "INTER_CUBIC đúng theo model.json, gộp NMS toàn cục. Kết quả: candidates.geojson."],
        ["04", "Raster phân đoạn → vector", "spot6cage:raster_to_vector",
         "Chỉ dùng khi đầu vào là raster đã phân đoạn sẵn (không phải luồng AI chính)."],
        ["05", "Tách đối tượng theo diện tích", "spot6cage:split_objects_area",
         "Tách các polygon dính nhau theo diện tích chuẩn."],
        ["06", "Làm mềm ranh giới", "spot6cage:vector_smoothing",
         "Khử răng cưa pixel: Douglas‑Peucker / Chaikin / Orthogonalize."],
        ["07", "Khung bao xoay và gán nhãn", "spot6cage:bounding_box_label",
         "Tạo khung chữ nhật xoay cho từng ô; gán nhãn theo bội số diện tích."],
        ["08", "Xuất kết quả và QC", "spot6cage:export_qc",
         "Ghi cages_final.gpkg + qc_report.json. Có lớp tham chiếu thì tính P/R/F1."],
        ["99", "Chạy toàn bộ quy trình SPOT6", "spot6cage:full_pipeline",
         "Chạy tuần tự 01 → 02 → 05 → 06 → 07 → 08 cho luồng AI."],
    ])
add_p("")

doc.add_heading("3.4. Hộp thoại bước 01 và 02", level=2)
add_picture("Hình 2. Hộp thoại “01 – Kiểm tra ảnh SPOT6 (preflight)”.",
            "q4_spot6_ai_real_gui_preflight_top.png")
add_picture(
    "Hình 3. Hộp thoại “02 – Phát hiện lồng bè (YOLO OBB)” — để trống “YOLO weights .pt” "
    "để dùng model đã cấu hình (spot6_human_v3); cột phải ghi rõ nguồn cấu hình V1 "
    "(managed\\spot6_model.yaml) và lời nhắc “Model phát hành chỉ tạo candidate để rà "
    "soát […] không công bố độ chính xác tổng quát”.",
    "q4_spot6_ai_real_gui_detect_top.png")

# ===========================================================================
# PHAN IV. GO CAI DAT VA XU LY SU CO NHANH
# ===========================================================================
doc.add_heading("PHẦN IV. GỠ CÀI ĐẶT VÀ XỬ LÝ SỰ CỐ NHANH", level=1)
add_p(
    "Windows Settings → Apps → Installed apps → “SPOT6 Cage Detection …” → Uninstall "
    "(hoặc chạy %LOCALAPPDATA%\\SPOT6CageDetection\\unins000.exe). Bộ gỡ xoá plugin khỏi "
    "hồ sơ QGIS và toàn bộ %LOCALAPPDATA%\\SPOT6CageDetection (runtime, model, recovery "
    "cache). Ảnh đầu vào và thư mục kết quả bạn chọn ở ngoài vùng cài đặt được giữ nguyên.")
build_table(
    ["Hiện tượng", "Cách xử lý"],
    [
        ["Setup báo “Không tìm thấy QGIS 3 hoặc QGIS 4 trên máy”",
         "Cài và mở QGIS ít nhất 1 lần trước để nó tự tạo hồ sơ mặc định trong "
         "%APPDATA%\\QGIS, đóng QGIS, rồi chạy lại Setup."],
        ["Không thấy nhóm “SPOT6 Cage Detection” trong Toolbox",
         "Bật plugin (kể cả “experimental”); khởi động lại QGIS; chạy lại Setup nếu cần."],
        ["Bước 00/01/02 báo cần “Sức khỏe & Sửa chữa” hoặc chạy lại Repair",
         "Chạy lại Setup.exe ở chế độ Repair, hoặc dùng menu “Sức khỏe & Sửa chữa” của "
         "plugin; các bước 00/01/02 đều tự kiểm tra và tự phục hồi trước khi chạy."],
        ["Muốn dùng weights khác model spot6_human_v3",
         "Không hỗ trợ trên bản phát hành — công cụ chủ động từ chối để không âm thầm "
         "chạy nhầm model. Cần bản mã nguồn phát triển riêng nếu muốn thử weights khác."],
    ])
add_p("")

# ===========================================================================
# PHAN V. PHIEN BAN VA PHAM VI HO TRO
# ===========================================================================
doc.add_heading("PHẦN V. PHIÊN BẢN VÀ PHẠM VI HỖ TRỢ", level=1)
for txt in [
    "Bộ công cụ: SPOT6 Cage Detection 0.6.0, bản “AI”, experimental. Gói cài: "
    "SPOT6CageDetectionSetup-0.6.0-AI-x64.exe (473 006 789 byte).",
    "Phương pháp: YOLO OBB (ultralytics) chạy CPU trong runtime đóng gói sẵn "
    "(%LOCALAPPDATA%\\SPOT6CageDetection\\runtime — torch 2.12.1+cpu, torchvision "
    "0.27.1+cpu, ultralytics 8.4.127, rasterio 1.5.1, shapely 2.1.2, opencv). Không GPU, "
    "không phụ thuộc plugin khác.",
    "Model: spot6_human_v3 (best.pt, 42 461 589 byte, SHA‑256 "
    "7e4e01e4432d5ea6236439b52ea9a76f22ee418bdf94cadac2318afbb8c2f2f8), huấn luyện GSD "
    "1,5 m — khớp GSD thật của ảnh SPOT‑6 (domain_shift_factor = 1,0 trên ảnh kiểm thử).",
    "Model tự báo cáo (model.json): val_mAP50 = 0,9602, val_mAP50‑95 = 0,7722 (Kaggle "
    "T4x2, 132 epoch). Đây là số liệu tự công bố của lượt huấn luyện, CHƯA được kiểm "
    "chứng độc lập — xem Phụ lục A để biết kết quả một lượt kiểm thử thật.",
    "QGIS: khai báo hỗ trợ 3.28–4.99 (metadata.txt). Đã kiểm thử thực tế trên QGIS 4.2.2 "
    "(Phụ lục A).",
    "Trạng thái đánh giá: model_validation_status = PILOT_UNVALIDATED trong mọi "
    "run_manifest.json / qc_report.json xuất ra — kết quả phải được rà soát thủ công, "
    "không được công bố như độ chính xác tổng quát.",
    "Khi báo lỗi, gửi kèm: phiên bản QGIS và plugin, ảnh mẫu (hoặc ô cắt), toàn bộ thẻ "
    "Log, run_manifest.json và qc_report.json.",
]:
    add_p(txt, numbering=NUM_BULLET)

# ===========================================================================
# PHU LUC A — KET QUA KIEM THU THAT TREN QGIS 4.2.2
# ===========================================================================
doc.add_heading("PHỤ LỤC A. KẾT QUẢ KIỂM THỬ TRÊN QGIS 4.2.2", level=1)

doc.add_heading("A.1. Môi trường kiểm thử", level=2)
add_p("Ngày kiểm thử: 16/09/2026. Người thực hiện: cài đặt và chạy tự động end‑to‑end, "
      "không thao tác tay (trừ bước tải bộ cài).")
add_p("Phần mềm: QGIS 4.2.2 “Belém do Pará”. Bộ cài SPOT6CageDetectionSetup-0.6.0-AI-x64."
      "exe được cài THẬT (không mô phỏng) — Inno Setup, cài per‑user, tự giải nén runtime "
      "CPU và model spot6_human_v3 vào %LOCALAPPDATA%\\SPOT6CageDetection, chép plugin vào "
      "hồ sơ QGIS. Provider “SPOT6 Cage Detection” đăng ký đủ 9 thuật toán.")
add_p("release_manifest.json xác nhận: release_id=spot6-0.6.0-ai, release_status="
      "READY_FOR_USER, model_id=spot6_human_v3, "
      "weights_sha256=7e4e01e4432d5ea6236439b52ea9a76f22ee418bdf94cadac2318afbb8c2f2f8.")
add_p("Máy: Windows 11, chạy CPU (device=cpu, ghi lại trong log). Không dùng GPU.")
add_p("Dữ liệu: ảnh thật spot6_hai_phong_positive_1024.tif — GeoTIFF RGB 8‑bit, "
      "1024×1024 px, GSD 1,5 m, CRS VN‑2000/TM‑3 105‑45 (khớp EPSG:9210), cùng ảnh dùng để "
      "kiểm thử bản truyền thống — một vùng có nhiều cụm lồng bè ở Hải Phòng.")

doc.add_heading("A.2. Kết quả kiểm thử tương thích", level=2)
build_table(
    ["Hạng mục kiểm thử", "Kết quả"],
    [
        ["Cài bộ cài .exe thật (Inno Setup, per‑user) trên máy chưa có QGIS ở đường dẫn "
         "chuẩn", "Setup từ chối cài cho tới khi hồ sơ QGIS mặc định tồn tại — hành vi "
         "đúng thiết kế, không phải lỗi (xem A.5)"],
        ["Giải nén runtime CPU + model spot6_human_v3 vào %LOCALAPPDATA%\\"
         "SPOT6CageDetection", "ĐẠT — SHA‑256 khớp release_manifest.json"],
        ["Chép plugin vào hồ sơ QGIS, nạp provider + 9 thuật toán (00, 01, 02, 04‑08, 99)",
         "ĐẠT"],
        ["Bước 01 preflight: domain_shift_factor giữa ảnh và model", "ĐẠT — 1,0 (khớp "
         "hoàn toàn, model huấn luyện đúng GSD 1,5 m của SPOT‑6)"],
        ["Bước 02 YOLO OBB chạy thật bằng runtime đóng gói, tiền xử lý percentile/BGR/"
         "INTER_CUBIC đúng model.json", "ĐẠT (cơ chế)"],
        ["Chạy spot6cage:full_pipeline (ENTRY=AI) ở tham số mặc định (conf=0,15)", "ĐẠT — "
         "hoàn tất, 1 đối tượng, 83 giây (CPU)"],
        ["Đối chiếu trực quan khung phát hiện với ảnh gốc (conf=0,15 và conf=0,05)", "Khung "
         "phát hiện ĐÚNG vị trí lồng bè thật ở cả hai ngưỡng (xem Hình A‑1, A‑2) — không "
         "thấy dương tính giả nào trong 2 lượt"],
        ["Độ phủ (recall) trên ảnh kiểm thử — ước lượng bằng mắt", "THẤP: chỉ 1 (conf="
         "0,15) đến 4 (conf=0,05) trong số ~50+ khung lồng bè nhìn thấy rõ trong ảnh được "
         "phát hiện; hai cụm lồng bè lớn ở hai bên ảnh hoàn toàn không được nhận ra"],
    ])
add_p("")

doc.add_heading("A.3. Chi tiết lượt chạy thật", level=2)
for txt in [
    "Lượt 1 — tham số mặc định (conf=0,15, tile=768 m): bước 01 đo domain_shift_factor="
    "1,0 (không cảnh báo). Bước 02 quét 9 tile 512×512 px, raw=1, kept=1 ứng viên. Toàn "
    "chuỗi hoàn tất 83 giây. Bước 08 ghi cages_final.gpkg: 1 đối tượng, diện tích "
    "2 422,29 m² (hạng A). evaluation.status = UNVERIFIED_WITHOUT_REFERENCE_LABELS; "
    "run_manifest.accuracy_status = PILOT_UNVALIDATED.",
    "Lượt 2 — hạ ngưỡng để xem thêm ứng viên (conf=0,05, tile=768 m): bước 02 raw=3, "
    "kept=3 ứng viên. Bước 08 ghi 4 đối tượng (một ứng viên bị tách làm 2 ở bước 05), tổng "
    "diện tích 6 070,75 m², nhỏ nhất 1 214,16 m², lớn nhất 2 422,29 m² — cùng khu vực với "
    "lượt 1, thêm 3 khung lân cận.",
    "Đối chiếu trực quan (Hình A‑1, A‑2): ở CẢ HAI lượt, mọi khung phát hiện đều nằm ĐÚNG "
    "vào một cụm lồng bè thật (khung viền đỏ trùng khít hình chữ nhật xám/trắng của lồng "
    "bè) — không có dương tính giả nào quan sát được. Tuy nhiên cả hai lượt đều CHỈ phát "
    "hiện trong một cụm nhỏ ở giữa‑trên ảnh; hai cụm lồng bè lớn hơn nhiều (chục khung mỗi "
    "bên) ở góc trái và phải ảnh hoàn toàn không được model nhận ra ở bất kỳ ngưỡng nào đã "
    "thử (0,05–0,25).",
    "So với số tự báo cáo trong model.json (val_mAP50=0,9602 trên tập validation nội bộ "
    "lúc huấn luyện), độ phủ quan sát được trên ảnh kiểm thử này thấp hơn nhiều — một ảnh "
    "không phải là benchmark chặt chẽ theo hướng nào, nhưng đúng như cảnh báo "
    "PILOT_UNVALIDATED: hiệu năng ngoài tập huấn luyện cần được rà soát bằng lớp tham "
    "chiếu thật trước khi tin số liệu tổng số/diện tích.",
    "Thời gian: 83 giây cho lượt 1 (CPU, ảnh 1024², gồm cả nạp model lần đầu).",
]:
    add_p(txt, numbering=NUM_BULLET)

doc.add_heading("A.4. Ảnh chụp kết quả thật (QGIS 4.2.2)", level=2)
add_picture(
    "Hình A‑1. Lượt 1 (conf=0,15 mặc định) — 1 khung phát hiện (viền đỏ) trùng khớp một "
    "lồng bè thật, chồng trên ảnh SPOT‑6 Hải Phòng.",
    "q4_spot6_ai_real_conf0.15_result_map.png")
add_picture(
    "Hình A‑2. Lượt 2 (conf=0,05) — 4 khung phát hiện, tất cả đều trùng khớp lồng bè thật "
    "trong cùng một cụm nhỏ; hai cụm lồng bè lớn ở hai bên ảnh vẫn hoàn toàn không được "
    "nhận ra.",
    "q4_spot6_ai_real_conf0.05_result_map.png")
add_picture(
    "Hình A‑3. Thẻ Log của lượt 2 — nhật ký thật: domain_shift_factor=1,0, raw=3/kept=3, "
    "và dòng tổng kết 4 đối tượng / 6 070,75 m² / PILOT_UNVALIDATED.",
    "q4_spot6_ai_real_gui_log.png")

doc.add_heading("A.5. Nhận xét và hạn chế", level=2)
for txt in [
    "Về cài đặt: bộ cài .exe thật đòi hỏi máy đã có hồ sơ QGIS mặc định "
    "(%APPDATA%\\QGIS\\QGIS3 hoặc QGIS4\\profiles\\default) trước khi hoàn tất — trên máy "
    "kiểm thử (chỉ có QGIS 4.2.2 bản portable, chưa từng mở để tự tạo hồ sơ) bộ cài đã "
    "đúng đắn từ chối commit runtime/model/plugin và ghi install_failure.log rõ ràng thay "
    "vì âm thầm cài lỗi. Sau khi tạo hồ sơ QGIS mặc định, cài lại thành công hoàn toàn.",
    "Về tích hợp/kỹ thuật: provider AI nạp đủ 9 thuật toán trên QGIS 4.2.2 (Qt6); runtime "
    "CPU đóng gói sẵn (torch/ultralytics/rasterio/shapely/opencv) chạy đúng mà không cần "
    "cấu hình gì thêm; preflight tự đo domain_shift_factor=1,0 xác nhận model khớp đúng "
    "GSD ảnh SPOT‑6; toàn chuỗi 01→02→05→06→07→08 hoàn tất trong 83 giây (CPU).",
    "Về độ chính xác — điểm khác biệt lớn nhất so với model UAV thử trước đây: model "
    "spot6_human_v3 phát hiện ĐÚNG vị trí lồng bè thật ở mọi lượt thử (không quan sát thấy "
    "dương tính giả), nhưng ĐỘ PHỦ trên ảnh kiểm thử này rất thấp — chỉ bắt được 1 cụm nhỏ, "
    "bỏ sót hai cụm lồng bè lớn hơn nhiều trong cùng ảnh, ở mọi ngưỡng confidence đã thử. "
    "Đây là khoảng cách thường gặp giữa mAP tự báo cáo lúc huấn luyện (0,96) và hiệu năng "
    "thực tế ngoài tập huấn luyện — đúng như nhãn PILOT_UNVALIDATED cảnh báo.",
    "Không nên dùng số liệu số lượng/tổng diện tích từ bản AI hiện tại để báo cáo quản lý "
    "nếu chưa đối chiếu bằng lớp tham chiếu nhãn tay — con số 1 hoặc 4 lồng bè trong Phụ "
    "lục A chỉ minh hoạ cơ chế phần mềm chạy đúng, KHÔNG phản ánh tổng số lồng bè thật "
    "trong ảnh (quan sát bằng mắt cho thấy có rất nhiều hơn).",
    "Khuyến nghị người dùng: chạy “00 – Chạy nhanh” kèm “Lớp tham chiếu nhãn tay” bất cứ "
    "khi nào có polygon kiểm định, để bước 08 tự tính Precision/Recall/F1 thay vì chỉ dựa "
    "vào quan sát bằng mắt như phụ lục này.",
]:
    add_p(txt, numbering=NUM_BULLET)

doc.save(OUT)
print("SAVED:", OUT)
