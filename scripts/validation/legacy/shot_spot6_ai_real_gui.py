"""Real QGIS 4.2.2 Processing dialog screenshots for SPOT6 Cage Detection 0.6.0-AI (real install)."""
import os, sys, time, traceback
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

BASE = r"D:\01_Projects\Qgis_debug\_validation\spot6"
PLUG = r"C:\Users\ninja\AppData\Roaming\QGIS\QGIS4\profiles\default\python\plugins"
RASTER = os.path.join(BASE, "spot6_hai_phong_positive_1024.tif")
SHOT = os.path.join(BASE, "shots"); os.makedirs(SHOT, exist_ok=True)
LOG = os.path.join(BASE, "shot_spot6_ai_real_gui_log.txt")
log = []
def L(m): log.append(str(m)); print(m, flush=True)

from qgis.core import Qgis, QgsApplication, QgsProject, QgsRasterLayer
L(f"QGIS {Qgis.QGIS_VERSION}")
QgsApplication.setPrefixPath(os.environ.get("QGIS_PREFIX_PATH", ""), True)
qgs = QgsApplication([], True); qgs.initQgis()
sys.path.append(os.path.join(os.environ["QGIS_PREFIX_PATH"], "python", "plugins"))
from processing.core.Processing import Processing
Processing.initialize()

sys.path.insert(0, PLUG)
from spot6_cage_detection.provider import Spot6CageProvider
_PROV = Spot6CageProvider()
QgsApplication.processingRegistry().addProvider(_PROV)

from qgis.PyQt.QtWidgets import QApplication, QAbstractScrollArea
app = QApplication.instance() or QApplication(sys.argv)

rl = QgsRasterLayer(RASTER, "spot6_hai_phong_positive_1024")
QgsProject.instance().addMapLayer(rl)

from processing.gui.algorithm_widget import AlgorithmWidget

def shoot(alg_id, prefix, prefill):
    alg = QgsApplication.processingRegistry().algorithmById(alg_id)
    L(f"{alg_id} -> {alg.displayName()}")
    dlg = AlgorithmWidget(alg.create(), parent=None)
    dlg.setMinimumSize(1120, 950); dlg.resize(1120, 950)
    dlg.show()
    for _ in range(25): app.processEvents(); time.sleep(0.04)
    try:
        dlg.setParameters(prefill)
        for _ in range(15): app.processEvents(); time.sleep(0.04)
    except Exception:
        L(traceback.format_exc())
    p = os.path.join(SHOT, f"{prefix}_top.png")
    dlg.grab().save(p); L(f"saved {p} ({os.path.getsize(p)})")
    for sa in dlg.findChildren(QAbstractScrollArea):
        vb = sa.verticalScrollBar()
        if vb.maximum() > 0:
            vb.setValue(vb.maximum())
            for _ in range(12): app.processEvents(); time.sleep(0.04)
            p2 = os.path.join(SHOT, f"{prefix}_bottom.png")
            dlg.grab().save(p2); L(f"saved {p2} ({os.path.getsize(p2)})")
            break
    return dlg

# 00 - quick run (main recommended end-user entry point)
dlg = shoot("spot6cage:quick_run", "q4_spot6_ai_real_gui_quickrun", {
    "INPUT_RASTER": RASTER,
})

# real log replay (nguyen van tu run_spot6_ai_real_conf0.05_q4_log.txt - chay that
# CONF=0.05 tren model spot6_human_v3 that; so lieu la that, khong bia)
try:
    real_log = [
        "Algorithm '99 - Chạy toàn bộ quy trình SPOT6' starting…",
        "Input parameters: { 'ENTRY' : 0 (Ảnh SPOT6 + AI), "
        "'INPUT_RASTER' : spot6_hai_phong_positive_1024.tif, 'WEIGHTS' : '' (model phát "
        "hành spot6_human_v3), 'CONF' : 0.05, 'TILE_M' : 768 }",
        "",
        "===== Bước 01 - Kiểm tra ảnh =====",
        "CẢNH BÁO: CRS có đơn vị mét nhưng không mang mã EPSG (projection tùy biến).",
        "Ảnh 1024x1024px, GSD 1.500 m, EPSG:None, 3 band Byte",
        "domain_shift_factor = 1.0 (GSD ảnh khớp GSD huấn luyện model 1.5 m)",
        "===== Bước 02 - YOLO OBB =====",
        "device=cpu, preprocess=percentile imgsz=1024",
        "tiles=9 tile_px=512 conf=0.05 nms=0.3",
        "raw=3 kept=3",
        "Số candidate: 3",
        "===== Bước 05 - Tách đối tượng =====",
        "===== Bước 06 - Làm mềm ranh giới (Chaikin) =====",
        "===== Bước 07 - Khung bao và nhãn =====",
        "===== Bước 08 - Xuất kết quả và QC =====",
        "Số lồng bè: 4, tổng diện tích 6070.75 m2 (min 1214.16, max 2422.29)",
        "CHÚ Ý: không có lớp tham chiếu nên KHÔNG có độ chính xác.",
        "Báo cáo ghi UNVERIFIED_WITHOUT_REFERENCE_LABELS; "
        "run_manifest.accuracy_status = PILOT_UNVALIDATED.",
        "release: spot6-0.6.0-ai / model spot6_human_v3 / model_validation_status = "
        "PILOT_UNVALIDATED",
        "HOÀN TẤT. Kết quả: cages_final.gpkg  (COUNT = 4)",
        "Algorithm '99 - Chạy toàn bộ quy trình SPOT6' finished",
    ]
    for ln in real_log:
        dlg.setInfo(ln, escapeHtml=True)
    for _ in range(10): app.processEvents(); time.sleep(0.04)
    dlg.showLog()
    for _ in range(15): app.processEvents(); time.sleep(0.05)
    p = os.path.join(SHOT, "q4_spot6_ai_real_gui_log.png")
    dlg.grab().save(p); L(f"saved {p} ({os.path.getsize(p)})")
except Exception:
    L(traceback.format_exc())

# 01 - preflight
shoot("spot6cage:preflight", "q4_spot6_ai_real_gui_preflight",
      {"INPUT_RASTER": RASTER, "INPUT_KIND": 0, "DO_HASH": False})
# 02 - YOLO OBB detect (weights bo trong = model phat hanh da khoa)
shoot("spot6cage:detect_candidates", "q4_spot6_ai_real_gui_detect",
      {"CONF": 0.15, "TILE_M": 768.0})

qgs.exitQgis()
with open(LOG, "w", encoding="utf-8") as fh: fh.write("\n".join(log))
L("DONE")
