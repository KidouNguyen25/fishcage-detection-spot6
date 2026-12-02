# -*- coding: utf-8 -*-
"""Kiem tra nhanh voi ban AI 0.6.0 THAT (model spot6_human_v3, runtime dong goi)."""
import os, sys, json, traceback
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

BASE = r"D:\01_Projects\Qgis_debug\_validation\spot6"
PLUG = r"C:\Users\ninja\AppData\Roaming\QGIS\QGIS4\profiles\default\python\plugins"
RASTER = os.path.join(BASE, "spot6_hai_phong_positive_1024.tif")
WORK = os.path.join(BASE, "run_out", "ai_real_probe")
os.makedirs(WORK, exist_ok=True)

from qgis.core import Qgis, QgsApplication, QgsProcessingFeedback
print(f"QGIS {Qgis.QGIS_VERSION}")
QgsApplication.setPrefixPath(os.environ.get("QGIS_PREFIX_PATH", ""), True)
qgs = QgsApplication([], True); qgs.initQgis()
sys.path.append(os.path.join(os.environ["QGIS_PREFIX_PATH"], "python", "plugins"))
from processing.core.Processing import Processing
Processing.initialize()
import processing
sys.path.insert(0, PLUG)
from spot6_cage_detection.provider import Spot6CageProvider
from spot6_cage_detection.core import env as spot6_env
_PROV = Spot6CageProvider()
QgsApplication.processingRegistry().addProvider(_PROV)
algs = [a.id() for a in _PROV.algorithms()]
print(f"algorithms loaded ({len(algs)}): {algs}")
print("release_edition:", spot6_env.release_edition())
print("venv_python:", spot6_env.venv_python())
print("default_weights:", spot6_env.default_weights())
print("release_provenance:", spot6_env.release_provenance())

class Fb(QgsProcessingFeedback):
    def pushInfo(self, m): print("  " + str(m), flush=True)
    def reportError(self, m, fatalError=False): print("LOI: " + str(m), flush=True)
    def setProgress(self, p): pass

try:
    processing.run("spot6cage:preflight", {
        "INPUT_RASTER": RASTER, "INPUT_KIND": 0, "WORK_DIR": WORK, "DO_HASH": False,
    }, feedback=Fb())

    man = json.loads(open(os.path.join(WORK, "run_manifest.json"), encoding="utf-8").read())
    print("domain_shift_factor:", man.get("domain_shift_factor"))
    print("trained_gsd_m:", man.get("trained_gsd_m"), "gsd_m:", man.get("gsd_m"))
    print("warnings:", man.get("warnings"))

    for conf in (0.15, 0.05, 0.25):
        res = processing.run("spot6cage:detect_candidates", {
            "WORK_DIR": WORK, "WEIGHTS": "", "CONF": conf, "TILE_M": 768.0,
        }, feedback=Fb())
        print(f"conf={conf} -> candidates={res.get('COUNT')}")
except Exception:
    print("EXCEPTION:\n" + traceback.format_exc())

qgs.exitQgis()
