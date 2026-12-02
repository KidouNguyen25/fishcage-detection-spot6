"""Processing provider: nhom 'SPOT6 Cage Detection' trong Toolbox.

Nap tung algorithm doc lap: QGIS front-end va runtime AI dong goi tach biet. Truoc day
provider import het o dau file, nen thieu mot thu vien la ca provider khong load duoc
(mat luon nhung buoc khong lien quan). Gio thieu gi thi tat dung buoc do va bao ro.
"""

from qgis.core import Qgis, QgsMessageLog, QgsProcessingProvider

from .core import env, install_identity, release_contract

_ALGORITHMS = [
    (".algorithms.alg00_quick_run", "Spot6QuickRunAlgorithm"),
    (".algorithms.alg01_preflight", "Spot6PreflightAlgorithm"),
    (".algorithms.alg02_detect", "Spot6DetectAlgorithm"),
    (".algorithms.alg03_classify", "Spot6ClassifyAlgorithm"),
    (".algorithms.alg04_raster_to_vector", "Spot6RasterToVectorAlgorithm"),
    (".algorithms.alg05_split_area", "Spot6SplitByAreaAlgorithm"),
    (".algorithms.alg06_smooth", "Spot6SmoothAlgorithm"),
    (".algorithms.alg07_bbox_label", "Spot6BoundingBoxLabelAlgorithm"),
    (".algorithms.alg08_export_qc", "Spot6ExportQcAlgorithm"),
    (".algorithms.alg99_full_chain", "Spot6FullChainAlgorithm"),
]


class Spot6CageProvider(QgsProcessingProvider):
    def id(self):
        return install_identity.PROVIDER_ID

    def name(self):
        return install_identity.DISPLAY_NAME

    def longName(self):
        return f"{install_identity.DISPLAY_NAME} - nhan dien long be tu anh ve tinh SPOT6"

    def loadAlgorithms(self):
        import importlib

        for module_name, class_name in release_contract.algorithms_for_edition(
            env.release_edition()
        ):
            try:
                module = importlib.import_module(module_name, package=__package__)
                self.addAlgorithm(getattr(module, class_name)())
            except Exception as exc:
                QgsMessageLog.logMessage(
                    f"Khong nap duoc {class_name} ({module_name}): {exc!r}. "
                    "Cac buoc con lai van dung duoc.",
                    "SPOT6",
                    Qgis.Warning,
                )
