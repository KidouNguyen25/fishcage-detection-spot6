"""End-user entry point: the supported AI path with release defaults only."""

from __future__ import annotations

from qgis.core import (
    QgsProcessing,
    QgsProcessingException,
    QgsProcessingParameterFolderDestination,
    QgsProcessingParameterRasterLayer,
    QgsProcessingParameterVectorLayer,
)

from ..core import install_identity
from .base import Spot6Algorithm


class Spot6QuickRunAlgorithm(Spot6Algorithm):
    PUBLIC_IN_TOOLBOX = True
    INPUT_RASTER = "INPUT_RASTER"
    WORK_DIR = "WORK_DIR"
    REFERENCE = "REFERENCE"

    def name(self):
        return "quick_run"

    def displayName(self):
        return self.tr("Chạy nhanh — phát hiện lồng bè SPOT6")

    def shortHelpString(self):
        return self.tr(
            "Luồng dành cho người dùng cuối: kiểm tra ảnh → YOLO OBB bằng model phát hành "
            "→ hậu xử lý → GeoPackage + QC. Model và preprocessing được khóa theo release; "
            "kết quả cần được rà soát thủ công."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterRasterLayer(self.INPUT_RASTER, self.tr("Ảnh SPOT6 RGB đầu vào"))
        )
        self.addParameter(
            QgsProcessingParameterFolderDestination(self.WORK_DIR, self.tr("Thư mục kết quả"))
        )
        self.addParameter(
            QgsProcessingParameterVectorLayer(
                self.REFERENCE,
                self.tr("Lớp tham chiếu nhãn tay (tùy chọn)"),
                [QgsProcessing.TypeVectorPolygon],
                optional=True,
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        import processing

        # This algorithm can also be launched directly from Processing Toolbox,
        # bypassing the menu action. Verify/repair first in both entry paths.
        from ..core import env, health

        if env.installed_release_present():
            try:
                report = health.check_and_repair(env.tool_data_dir(), env.plugin_dir())
            except health.HealthError as exc:
                raise QgsProcessingException(str(exc)) from exc
            if report.restart_required:
                raise QgsProcessingException(
                    "Plugin da duoc khoi phuc. Hay khoi dong lai QGIS truoc khi Chay nhanh."
                )
            if report.repaired:
                feedback.pushInfo("Da khoi phuc goi phat hanh: " + ", ".join(report.repaired))

        raster = self.parameterAsRasterLayer(parameters, self.INPUT_RASTER, context)
        if raster is None:
            raise QgsProcessingException("Cần chọn ảnh SPOT6 RGB đầu vào.")
        forwarded = {
            "ENTRY": 0,
            "INPUT_RASTER": raster,
            "WORK_DIR": self.parameterAsString(parameters, self.WORK_DIR, context),
            "WEIGHTS": "",
        }
        reference = self.parameterAsVectorLayer(parameters, self.REFERENCE, context)
        if reference is not None:
            forwarded["REFERENCE"] = parameters[self.REFERENCE]
        return processing.run(
            f"{install_identity.PROVIDER_ID}:full_pipeline",
            forwarded,
            context=context,
            feedback=feedback,
        )
