"""Lop co so cho cac thuat toan SPOT6 Cage Detection.

Gom tat ca thuat toan vao MOT nhom trong Toolbox (cac script goc moi file mot
group khac nhau nen bi tan mat).
"""
from qgis.PyQt.QtCore import QCoreApplication
from qgis.core import Qgis, QgsProcessingAlgorithm


class Spot6Algorithm(QgsProcessingAlgorithm):
    GROUP = "Quy trình nhận diện lồng bè SPOT6"
    GROUP_ID = "spot6_pipeline"
    PUBLIC_IN_TOOLBOX = False

    @staticmethod
    def _processing_flag(legacy_name, modern_name):
        legacy = getattr(QgsProcessingAlgorithm, legacy_name, None)
        if legacy is not None:
            return legacy
        enum = getattr(Qgis, "ProcessingAlgorithmFlag", None)
        return getattr(enum, modern_name, 0) if enum is not None else 0

    def flags(self):
        flags = super().flags()
        if self.PUBLIC_IN_TOOLBOX:
            return flags
        return (
            flags
            | self._processing_flag("FlagHideFromToolbox", "HideFromToolbox")
            | self._processing_flag("FlagHideFromModeler", "HideFromModeler")
        )

    def tr(self, text):
        return QCoreApplication.translate("Spot6Cage", text)

    def group(self):
        return self.tr(self.GROUP)

    def groupId(self):
        return self.GROUP_ID

    def createInstance(self):
        return type(self)()
