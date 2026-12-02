"""02 - Phat hien ung vien long be tren anh SPOT6 bang YOLO OBB (chay o venv AI)."""

from __future__ import annotations

import json
from pathlib import Path

from qgis.core import (
    QgsProcessingException,
    QgsProcessingParameterFile,
    QgsProcessingParameterNumber,
    QgsVectorLayer,
)

from ..core import env, health, params
from ..core.layer_style import load_on_completion
from .base import Spot6Algorithm

# Mac dinh lay tu configs/spot6_v1.yaml (tile 768 m = 512 px @1.5 m, conf 0.15).
# KHONG dat so rieng o day: mot nguong chi duoc dinh nghia mot cho.
_V1 = params.v1_params()


class Spot6DetectAlgorithm(Spot6Algorithm):
    PUBLIC_IN_TOOLBOX = True
    WORK_DIR = "WORK_DIR"
    WEIGHTS = "WEIGHTS"
    CONF = "CONF"
    TILE_M = "TILE_M"

    def name(self):
        return "detect_candidates"

    def displayName(self):
        return self.tr("02 - Phát hiện lồng bè (YOLO OBB)")

    def shortHelpString(self):
        return self.tr(
            "Quét ảnh SPOT6 theo tile chồng lấn, phát hiện khung xoay lồng bè bằng "
            "YOLO OBB trong môi trường AI, gộp NMS toàn cục. Kết quả: candidates.geojson.\n\n"
            f"Mặc định lấy từ cấu hình V1 ({_V1.get('source', 'frozen')}): "
            f"tile {_V1['tile_m']:.0f} m, confidence {_V1['conf']}, NMS {_V1['iou_nms']}. "
            "Bản phát hành dùng config/model đã đóng gói; chỉ đổi ngưỡng qua tham số của tool, "
            "không sửa file trong payload cài đặt.\n\n"
            "Model phát hành chỉ tạo candidate để rà soát. Tool không suy đoán địa bàn "
            "và không công bố độ chính xác tổng quát."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterFile(
                self.WORK_DIR,
                self.tr("Thư mục làm việc (đã chạy bước 01)"),
                behavior=QgsProcessingParameterFile.Folder,
            )
        )
        self.addParameter(
            QgsProcessingParameterFile(
                self.WEIGHTS,
                self.tr("YOLO weights .pt (bỏ trống dùng model đã cấu hình)"),
                optional=True,
                fileFilter="Weights (*.pt)",
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.CONF,
                self.tr("Ngưỡng confidence"),
                QgsProcessingParameterNumber.Double,
                defaultValue=_V1["conf"],
                minValue=0.01,
                maxValue=0.95,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.TILE_M,
                self.tr("Cạnh tile (m)"),
                QgsProcessingParameterNumber.Double,
                defaultValue=_V1["tile_m"],
                minValue=60.0,
                maxValue=2000.0,
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        work_dir = Path(self.parameterAsString(parameters, self.WORK_DIR, context))
        manifest_path = work_dir / "run_manifest.json"
        if not manifest_path.exists():
            raise QgsProcessingException("Thiếu run_manifest.json - chạy bước 01 trước.")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        if env.installed_release_present():
            try:
                report = health.check_and_repair(env.tool_data_dir(), env.plugin_dir())
            except health.HealthError as exc:
                raise QgsProcessingException(str(exc)) from exc
            if report.restart_required:
                raise QgsProcessingException(
                    "Plugin da duoc khoi phuc. Hay khoi dong lai QGIS truoc khi chay YOLO."
                )
            if report.repaired:
                feedback.pushInfo("Da khoi phuc goi phat hanh: " + ", ".join(report.repaired))

        py = env.venv_python()
        if py is None:
            raise QgsProcessingException(
                "Chưa có runtime AI của bản phát hành. Mở 'Sức khỏe & Sửa chữa' "
                "hoặc chạy lại Setup.exe ở chế độ Repair."
            )

        try:
            weights = env.resolve_inference_weights(
                self.parameterAsString(parameters, self.WEIGHTS, context),
                manifest.get("yolo_weights"),
            )
        except env.ConfigurationError as exc:
            raise QgsProcessingException(str(exc)) from exc
        if weights is None or not weights.exists():
            raise QgsProcessingException("Không tìm thấy YOLO weights (.pt).")

        shift = float(manifest.get("domain_shift_factor") or 0.0)
        if shift >= 3.0:
            feedback.reportError(
                f"CẢNH BÁO: weights huấn luyện ở GSD khác ~{shift:.0f} lần so với ảnh này. "
                "Kết quả chỉ là dò thử (UNVERIFIED).",
                fatalError=False,
            )

        conf = self.parameterAsDouble(parameters, self.CONF, context)
        tile_m = self.parameterAsDouble(parameters, self.TILE_M, context)
        out_geojson = work_dir / "candidates.geojson"
        script = env.plugin_dir() / "core" / "ext" / "ext_detect.py"

        feedback.pushInfo(
            f"Tham so V1: nguon={_V1.get('source', 'frozen')}, "
            f"tile={tile_m:g} m, conf={conf:g}, NMS={_V1['iou_nms']:g}, "
            f"overlap={_V1['overlap']:g}"
        )
        rc = env.run_external(
            py,
            script,
            [
                "--raster",
                manifest["raster"],
                "--weights",
                str(weights),
                "--output",
                str(out_geojson),
                "--conf",
                conf,
                "--tile-ground-m",
                tile_m,
                "--overlap",
                _V1["overlap"],
                "--nms-iou",
                _V1["iou_nms"],
                "--min-valid-frac",
                _V1["min_valid_frac"],
            ],
            feedback,
        )
        if rc == -1:
            raise QgsProcessingException("Đã hủy tác vụ YOLO.")
        if rc == -2:
            raise QgsProcessingException("YOLO vượt quá thời gian xử lý tối đa 6 giờ và đã bị dừng.")
        if rc != 0:
            raise QgsProcessingException(f"YOLO detect thất bại (exit {rc}).")

        # Keep the exact release/model input beside every resulting GeoPackage/QC report.
        manifest["inference"] = {
            "weights": str(weights),
            "release": env.release_provenance(),
        }
        temporary = manifest_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary.replace(manifest_path)

        layer = QgsVectorLayer(str(out_geojson), "candidates", "ogr")
        n = layer.featureCount() if layer.isValid() else -1
        feedback.pushInfo(f"Số candidate: {n}")
        # tu nap vao du an: chay dò xong ma phải tự đi tìm file trong thư mục làm việc thì
        # lần nào cũng mất một bước thừa
        load_on_completion(context, out_geojson, "candidates", feedback)
        return {"CANDIDATES": str(out_geojson), "COUNT": n}
