# -*- coding: utf-8 -*-
"""SPOT6 0.6.0-AI THAT (spot6_human_v3) - full_pipeline tren mot khu vuc khac cua canh HP2021 that."""
import os, sys, json, time, traceback, datetime
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

BASE = r"D:\01_Projects\Qgis_debug\_validation\spot6"
PLUG = r"C:\Users\ninja\AppData\Roaming\QGIS\QGIS4\profiles\default\python\plugins"
AREA = sys.argv[1]  # e.g. areaA_topright_fan
CONF = float(sys.argv[2]) if len(sys.argv) > 2 else 0.15
RASTER = os.path.join(BASE, "other", f"{AREA}.tif")
SHOT = os.path.join(BASE, "other"); os.makedirs(SHOT, exist_ok=True)
WORK = os.path.join(BASE, "run_out", f"other_{AREA}_conf{CONF:g}_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
os.makedirs(WORK, exist_ok=True)
LOG = os.path.join(BASE, "other", f"run_{AREA}_conf{CONF:g}_log.txt")
lines = []
def L(m):
    lines.append(str(m)); print(m, flush=True)
    with open(LOG, "w", encoding="utf-8") as fh: fh.write("\n".join(lines))

from qgis.core import (Qgis, QgsApplication, QgsProcessingFeedback)
L(f"QGIS {Qgis.QGIS_VERSION}  SPOT6 0.6.0-AI THAT (spot6_human_v3) - khu vuc {AREA}")
QgsApplication.setPrefixPath(os.environ.get("QGIS_PREFIX_PATH", ""), True)
qgs = QgsApplication([], True); qgs.initQgis()
sys.path.append(os.path.join(os.environ["QGIS_PREFIX_PATH"], "python", "plugins"))
from processing.core.Processing import Processing
Processing.initialize()
import processing

sys.path.insert(0, PLUG)
from spot6_cage_detection.provider import Spot6CageProvider
_PROV = Spot6CageProvider()
QgsApplication.processingRegistry().addProvider(_PROV)

class Fb(QgsProcessingFeedback):
    def pushInfo(self, m): L("  " + str(m))
    def pushWarning(self, m): L("CANHBAO: " + str(m))
    def pushCommandInfo(self, m): pass
    def pushDebugInfo(self, m): pass
    def reportError(self, m, fatalError=False): L("LOI: " + str(m))
    def setProgress(self, p):
        s = getattr(self, "_p", -10)
        if p - s >= 10:
            self._p = p; L(f"PROGRESS {p:.0f}")

params = {
    "ENTRY": 0,
    "INPUT_RASTER": RASTER,
    "WORK_DIR": WORK,
    "WEIGHTS": "",
    "CONF": CONF,
    "TILE_M": 768.0,
    "PIXEL_SIZE": 0.0,
    "SMOOTH_METHOD": 1,
    "SMOOTH_TOL": 1.0,
}
L("params: " + json.dumps(params, default=str))
t0 = time.time()
try:
    res = processing.run("spot6cage:full_pipeline", params, feedback=Fb())
    L(f"=== DONE in {time.time()-t0:.0f}s ===  {json.dumps(res, default=str)}")
except Exception:
    L("EXCEPTION:\n" + traceback.format_exc()); qgs.exitQgis(); sys.exit(1)

gpkg = res.get("OUTPUT_GPKG")
report = res.get("REPORT")
try:
    if report and os.path.isfile(report):
        L("qc_report.json:\n" + open(report, encoding="utf-8").read())
except Exception:
    L("read exc\n" + traceback.format_exc())

try:
    from qgis.core import (QgsRasterLayer, QgsVectorLayer, QgsMapSettings,
                           QgsMapRendererParallelJob, QgsSingleSymbolRenderer,
                           QgsFillSymbol)
    from qgis.PyQt.QtCore import QSize, QEventLoop
    from qgis.PyQt.QtGui import QColor
    rl = QgsRasterLayer(RASTER, "spot6")
    layers = [rl]
    if gpkg and os.path.isfile(gpkg):
        vl = QgsVectorLayer(gpkg, "cages", "ogr")
        L(f"cages featureCount={vl.featureCount()}")
        vl.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
            {"style": "no", "outline_color": "255,40,0,255", "outline_width": "0.8"})))
        layers = [vl, rl]
    ms = QgsMapSettings(); ms.setLayers(layers)
    ms.setDestinationCrs(rl.crs()); ms.setExtent(rl.extent())
    ms.setOutputSize(QSize(1400, 1400)); ms.setBackgroundColor(QColor(255, 255, 255))
    job = QgsMapRendererParallelJob(ms); job.start()
    loop = QEventLoop(); job.finished.connect(loop.quit); loop.exec()
    outp = os.path.join(SHOT, f"{AREA}_conf{CONF:g}_result_map.png"); job.renderedImage().save(outp)
    L(f"map {outp} ({os.path.getsize(outp)})")
except Exception:
    L("MAP EXC:\n" + traceback.format_exc())

qgs.exitQgis()
L("ALL DONE")
