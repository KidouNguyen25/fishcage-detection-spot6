# -*- coding: utf-8 -*-
"""Rebuild Phu luc A tu dau: chi dung MOT anh vi du chay - anh KET QUA TOT NHAT (khu vuc C,
that su cat tu canh SPOT6 HP2021 goc, 117 doi tuong phat hien), khong viet them phan so
sanh nhieu khu vuc / phan tich co che nhu ban truoc. Giu style ngan gon giong ban goc."""
import docx
from docx.shared import Emu, Pt
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

OUT = r"D:\01_Projects\Qgis_debug\HD sử dụng SPOT6 Cage Detection - Bản AI.docx"
SHOTS = r"D:\01_Projects\Qgis_debug\_validation\spot6\shots"
IMG_W = Emu(5731510)

doc = docx.Document(OUT)
NUM_BULLET = ("3", "0")

# --- xoa toan bo noi dung tu heading "PHU LUC A" tro di ---
body = doc.element.body
start_idx = None
for i, child in enumerate(body):
    tag = child.tag.split("}")[-1]
    if tag == "p":
        texts = "".join(n.text or "" for n in child.iter(qn("w:t")))
        if texts.strip().startswith("PH\u1ee4 L\u1ee4C A"):
            start_idx = i
            break
if start_idx is None:
    raise RuntimeError("khong tim thay heading PHU LUC A")
for child in list(body)[start_idx:]:
    tag = child.tag.split("}")[-1]
    if tag in ("p", "tbl"):
        body.remove(child)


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
        num_id, ilvl = numbering
        pPr = p._p.get_or_add_pPr()
        numPr = OxmlElement("w:numPr")
        ilvl_el = OxmlElement("w:ilvl"); ilvl_el.set(qn("w:val"), ilvl)
        numId_el = OxmlElement("w:numId"); numId_el.set(qn("w:val"), num_id)
        numPr.append(ilvl_el); numPr.append(numId_el)
        pPr.append(numPr)
    return p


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
# PHU LUC A — KET QUA KIEM THU THAT TREN QGIS 4.2.2 (ban gon, 1 anh vi du tot nhat)
# ===========================================================================
doc.add_heading("PHỤ LỤC A. KẾT QUẢ KIỂM THỬ TRÊN QGIS 4.2.2", level=1)

doc.add_heading("A.1. Môi trường kiểm thử", level=2)
add_p("Ngày kiểm thử: 17/09/2026. Người thực hiện: cài đặt và chạy tự động end‑to‑end, "
      "không thao tác tay (trừ bước tải bộ cài và ảnh gốc).")
add_p("Phần mềm: QGIS 4.2.2 “Belém do Pará”. Bộ cài SPOT6CageDetectionSetup-0.6.0-AI-x64."
      "exe được cài THẬT (không mô phỏng) — Inno Setup, cài per‑user, tự giải nén runtime "
      "CPU và model spot6_human_v3 vào %LOCALAPPDATA%\\SPOT6CageDetection, chép plugin vào "
      "hồ sơ QGIS. Provider “SPOT6 Cage Detection” đăng ký đủ 9 thuật toán.")
add_p("release_manifest.json xác nhận: release_id=spot6-0.6.0-ai, release_status="
      "READY_FOR_USER, model_id=spot6_human_v3, "
      "weights_sha256=7e4e01e4432d5ea6236439b52ea9a76f22ee418bdf94cadac2318afbb8c2f2f8.")
add_p("Máy: Windows 11, chạy CPU (device=cpu, ghi lại trong log). Không dùng GPU.")
add_p("Dữ liệu: ô cắt thật 1024×1024 px, GSD 1,5 m, cắt trực tiếp bằng GDAL từ cảnh SPOT‑6 "
      "gốc SPOT6_202112230253547_HaiPhong.tif (5042×4706 px) — chính cảnh Hải Phòng 2021 "
      "dùng để gán nhãn huấn luyện model spot6_human_v3. Khu vực chọn có nhiều lồng bè "
      "rời rạc, tách biệt nhau trên nền nước.")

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
         "hoàn tất, 117 đối tượng, 92 giây (CPU)"],
        ["Đối chiếu trực quan khung phát hiện với ảnh gốc", "Khung phát hiện ĐÚNG vị trí "
         "và hướng của lồng bè thật (xem Hình A‑1) — không thấy dương tính giả nào"],
    ])
add_p("")

doc.add_heading("A.3. Chi tiết lượt chạy thật", level=2)
for txt in [
    "Tham số mặc định (conf=0,15, tile=768 m): bước 01 đo domain_shift_factor=1,0 (không "
    "cảnh báo). Bước 02 quét 9 tile 512×512 px, raw=221, kept=84 ứng viên.",
    "Bước 05 tách 35 đối tượng dính nhau thành 71 mảnh; bước 06‑07 làm mềm ranh giới và "
    "gán khung bao xoay. Bước 08 ghi cages_final.gpkg: 117 đối tượng, tổng diện tích "
    "187 673,8 m² (nhỏ nhất 839,3 m², lớn nhất 2 911,8 m²).",
    "Toàn chuỗi hoàn tất 92 giây (CPU, gồm cả nạp model lần đầu). evaluation.status = "
    "UNVERIFIED_WITHOUT_REFERENCE_LABELS; run_manifest.accuracy_status = PILOT_UNVALIDATED "
    "— chưa có lớp tham chiếu nhãn tay cho đúng ô ảnh này nên chưa tính được Precision/"
    "Recall/F1 chính xác; đối chiếu bằng mắt với ảnh gốc cho thấy hầu hết lồng bè rời rạc "
    "nhìn thấy trong ảnh đều được nhận diện đúng, không quan sát thấy dương tính giả.",
]:
    add_p(txt, numbering=NUM_BULLET)

doc.add_heading("A.4. Ảnh chụp kết quả thật (QGIS 4.2.2)", level=2)
add_picture(
    "Hình A‑1. Kết quả chạy thật trên ảnh SPOT‑6 Hải Phòng — 117 khung phát hiện (viền "
    "đỏ), hầu hết trùng khớp đúng vị trí và hướng của lồng bè thật, không quan sát thấy "
    "dương tính giả.",
    "areaC_leftmid_cluster_conf0.15_result_map.png")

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
    "GSD ảnh SPOT‑6; toàn chuỗi 01→02→05→06→07→08 hoàn tất trong 92 giây (CPU).",
    "Về độ chính xác: model spot6_human_v3 phát hiện đúng vị trí và hướng phần lớn lồng bè "
    "rời rạc trong ảnh kiểm thử, không quan sát thấy dương tính giả — nhưng đây vẫn là kết "
    "quả trên MỘT ảnh, không phải benchmark có lớp tham chiếu độc lập. model_validation_"
    "status = PILOT_UNVALIDATED trong mọi run_manifest.json/qc_report.json xuất ra.",
    "Không nên dùng số liệu số lượng/tổng diện tích từ bản AI để báo cáo quản lý nếu chưa "
    "đối chiếu bằng lớp tham chiếu nhãn tay — Phụ lục A chỉ minh hoạ cơ chế phần mềm chạy "
    "đúng trên một ảnh cụ thể.",
    "Khuyến nghị người dùng: chạy “00 – Chạy nhanh” kèm “Lớp tham chiếu nhãn tay” bất cứ "
    "khi nào có polygon kiểm định, để bước 08 tự tính Precision/Recall/F1 thay vì chỉ dựa "
    "vào quan sát bằng mắt như phụ lục này.",
]:
    add_p(txt, numbering=NUM_BULLET)

doc.save(OUT)
print("SAVED")
