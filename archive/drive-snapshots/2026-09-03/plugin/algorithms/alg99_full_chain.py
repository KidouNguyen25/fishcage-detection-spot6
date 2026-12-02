"""99 - Chay toan bo quy trinh SPOT6 bang mot nut."""

from __future__ import annotations

import gc
import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path

from qgis.core import (
    QgsProcessing,
    QgsProcessingException,
    QgsProcessingFeedback,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFile,
    QgsProcessingParameterFolderDestination,
    QgsProcessingParameterNumber,
    QgsProcessingParameterRasterLayer,
    QgsProcessingParameterString,
    QgsProcessingParameterVectorLayer,
)

from ..core import env, install_identity, params, release_contract
from .base import Spot6Algorithm

ENTRY_AI = 0
ENTRY_SEGMENTED = 1
ENTRY_CLASSIFY = 2

# Cung mot nguon tham so voi alg02 (configs/spot6_v1.yaml)
_V1 = params.v1_params()


def _provider_algorithm(name: str) -> str:
    return f"{install_identity.PROVIDER_ID}:{name}"


def _remove_path(path: Path) -> None:
    if not path.exists():
        return
    try:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    except PermissionError:
        _defer_path_cleanup(path)


def _defer_path_cleanup(path: Path) -> None:
    """Retry cleanup after QGIS releases native GDAL/OGR file handles."""
    target = Path(path)

    def cleanup() -> None:
        deadline = time.monotonic() + 60.0
        while target.exists() and time.monotonic() < deadline:
            try:
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
                return
            except PermissionError:
                time.sleep(0.2)

    threading.Thread(target=cleanup, name="spot6-staging-cleanup", daemon=True).start()


def _release_processing_layers(context) -> None:
    """Close file-backed child outputs before promoting their staged files."""
    context.setLayersToLoadOnCompletion({})
    store = context.temporaryLayerStore()
    for layer_id in list(store.mapLayers()):
        layer = context.takeResultLayer(layer_id)
        del layer
    store.removeAllMapLayers()
    gc.collect()


def _new_child_processing_context(parent_context):
    """Give each nested step an owned context so its providers can be closed."""
    from qgis.core import QgsProcessingContext

    child_context = QgsProcessingContext()
    child_context.setTransformContext(parent_context.transformContext())
    return child_context


def _normalize_child_result(result, parameters):
    """Drop transferred layer objects once their stable file path is known."""
    normalized = dict(result)
    for key, value in result.items():
        destination = parameters.get(key)
        if hasattr(value, "source") and isinstance(destination, (str, Path)):
            normalized[key] = str(destination)
    return normalized


def _commit_staged_outputs(staging_dir: Path, work_dir: Path) -> None:
    """Promote one complete run while preserving prior outputs on failure."""
    staging = Path(staging_dir)
    work = Path(work_dir)
    files = sorted(path for path in staging.rglob("*") if path.is_file())
    if not files:
        raise QgsProcessingException("Pipeline không tạo ra output nào.")

    backup = work / f".spot6-commit-{uuid.uuid4().hex}.backup"
    incoming = work / f".spot6-commit-{uuid.uuid4().hex}.incoming"
    backups: list[tuple[Path, Path]] = []
    moved_targets: list[Path] = []
    backup.mkdir(parents=True)
    incoming.mkdir(parents=True)
    try:
        for source in files:
            relative = source.relative_to(staging)
            target = work / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            incoming_target = incoming / relative
            incoming_target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, incoming_target)
            if target.exists():
                previous = backup / relative
                previous.parent.mkdir(parents=True, exist_ok=True)
                os.replace(target, previous)
                backups.append((previous, target))
            os.replace(incoming_target, target)
            moved_targets.append(target)
    except Exception:
        for target in reversed(moved_targets):
            _remove_path(target)
        for previous, target in reversed(backups):
            if previous.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(previous, target)
        _remove_path(incoming)
        _remove_path(staging)
        _remove_path(backup)
        raise
    else:
        _remove_path(incoming)
        _remove_path(staging)
        _remove_path(backup)


class _ChildFeedback(QgsProcessingFeedback):
    """Map a child Processing algorithm's 0-100 progress into the parent range."""

    def __init__(self, parent, start: float, span: float):
        super().__init__()
        self.parent = parent
        self.start = float(start)
        self.span = float(span)

    def isCanceled(self):
        return bool(self.parent.isCanceled())

    def setProgress(self, value):
        value = min(max(float(value), 0.0), 100.0)
        self.parent.setProgress(self.start + self.span * value / 100.0)

    def pushInfo(self, message):
        self.parent.pushInfo(message)

    def reportError(self, message, fatalError=False):
        self.parent.reportError(message, fatalError)

    def setProgressText(self, message):
        method = getattr(self.parent, "setProgressText", None)
        if method is not None:
            method(message)


class Spot6FullChainAlgorithm(Spot6Algorithm):
    PUBLIC_IN_TOOLBOX = True
    ENTRY = "ENTRY"
    INPUT_RASTER = "INPUT_RASTER"
    WORK_DIR = "WORK_DIR"
    WEIGHTS = "WEIGHTS"
    CONF = "CONF"
    TILE_M = "TILE_M"
    CAGE_LABELS = "CAGE_LABELS"
    WATER_LABELS = "WATER_LABELS"
    PIXEL_SIZE = "PIXEL_SIZE"
    SMOOTH_METHOD = "SMOOTH_METHOD"
    SMOOTH_TOL = "SMOOTH_TOL"
    REFERENCE = "REFERENCE"

    def name(self):
        return "full_pipeline"

    def displayName(self):
        return self.tr("99 - Chạy toàn bộ quy trình SPOT6")

    def group(self):
        return self.tr("Nâng cao")

    def shortHelpString(self):
        return self.tr(
            "Chạy tuần tự cả chuỗi và ghi kết quả vào thư mục làm việc.\n\n"
            f"Ngưỡng mặc định lấy từ cấu hình V1 ({_V1.get('source', 'frozen')}): "
            f"tile {_V1['tile_m']:.0f} m, confidence {_V1['conf']}.\n\n"
            "Ba kiểu đầu vào:\n"
            "• Ảnh SPOT6 + xử lý truyền thống: 01 → 03 K-means → 04 → 05 → 06 → 07 → 08.\n"
            "• Ảnh SPOT6 + AI: 01 → 02 YOLO OBB → 05 → 06 → 07 → 08.\n"
            "• Raster đã phân đoạn: 01 → 04 → 05 → 06 → 07 → 08.\n\n"
            "Bước 04 chỉ nhận raster phân đoạn, không nhận ảnh SPOT6 RGB thô."
        )

    @staticmethod
    def _entry_label(mode):
        return {
            "ai": "Ảnh SPOT6 + AI (YOLO OBB)",
            "segmented": "Raster đã phân đoạn n lớp",
            "traditional": "Ảnh SPOT6 + xử lý truyền thống (03 K-means)",
        }[mode]

    def _entry_options(self):
        return release_contract.entry_modes_for_edition(env.release_edition())

    def _entry_mode(self, index):
        options = self._entry_options()
        try:
            return options[int(index)]
        except (IndexError, TypeError, ValueError) as exc:
            raise QgsProcessingException("Kiểu đầu vào không thuộc edition đang cài.") from exc

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterEnum(
                self.ENTRY,
                self.tr("Kiểu đầu vào"),
                options=[self.tr(self._entry_label(mode)) for mode in self._entry_options()],
                defaultValue=ENTRY_AI,
            )
        )
        self.addParameter(
            QgsProcessingParameterRasterLayer(
                self.INPUT_RASTER, self.tr("Raster đầu vào (ảnh SPOT6 hoặc raster phân đoạn)")
            )
        )
        self.addParameter(
            QgsProcessingParameterFolderDestination(self.WORK_DIR, self.tr("Thư mục kết quả"))
        )
        self.addParameter(
            QgsProcessingParameterFile(
                self.WEIGHTS,
                self.tr("[AI] YOLO weights .pt (bỏ trống = model đã cấu hình)"),
                optional=True,
                fileFilter="Weights (*.pt)",
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.CONF,
                self.tr("[AI] Ngưỡng confidence"),
                QgsProcessingParameterNumber.Double,
                defaultValue=_V1["conf"],
                minValue=0.01,
                maxValue=0.95,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.TILE_M,
                self.tr("[AI] Cạnh tile (m)"),
                QgsProcessingParameterNumber.Double,
                defaultValue=_V1["tile_m"],
                minValue=60.0,
                maxValue=2000.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterString(
                self.CAGE_LABELS,
                self.tr("[Raster phân đoạn] Nhãn lồng bè"),
                defaultValue="2,4,7,11,15",
            )
        )
        self.addParameter(
            QgsProcessingParameterString(
                self.WATER_LABELS,
                self.tr("[Raster phân đoạn] Nhãn mặt nước"),
                defaultValue="1,3,6,8,10",
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.PIXEL_SIZE,
                self.tr("Kích thước pixel (m); 0 = lấy GSD thật do bước 01 đo được"),
                QgsProcessingParameterNumber.Double,
                defaultValue=0.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.SMOOTH_METHOD,
                self.tr("Phương pháp làm mềm ranh giới"),
                options=[
                    self.tr("Douglas-Peucker"),
                    self.tr("Chaikin Smooth"),
                    self.tr("Orthogonalize (vuông góc hóa)"),
                ],
                defaultValue=2,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SMOOTH_TOL,
                self.tr("Dung sai làm mềm"),
                QgsProcessingParameterNumber.Double,
                defaultValue=1.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterVectorLayer(
                self.REFERENCE,
                self.tr("Lớp tham chiếu để đánh giá (tùy chọn)"),
                [QgsProcessing.TypeVectorPolygon],
                optional=True,
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        work_dir = Path(self.parameterAsString(parameters, self.WORK_DIR, context))
        work_dir.mkdir(parents=True, exist_ok=True)
        staging = work_dir / f".spot6-run-{uuid.uuid4().hex}"
        staged_parameters = dict(parameters)
        staged_parameters[self.WORK_DIR] = str(staging)
        try:
            result = self._process_algorithm(staged_parameters, context, feedback)
            if feedback.isCanceled():
                raise QgsProcessingException("Đã hủy trước khi commit output.")

            missing = [
                name
                for name in ("cages_final.gpkg", "qc_report.json")
                if not (staging / name).is_file()
            ]
            if missing:
                raise QgsProcessingException(
                    "Pipeline chưa tạo đủ output cuối: " + ", ".join(missing)
                )
            _release_processing_layers(context)
            _commit_staged_outputs(staging, work_dir)
        except Exception:
            _remove_path(staging)
            raise

        def committed(value):
            if value is None:
                return value
            candidate = Path(str(value))
            try:
                relative = candidate.relative_to(staging)
            except ValueError:
                return value
            return str(work_dir / relative)

        return {key: committed(value) for key, value in result.items()}

    def _process_algorithm(self, parameters, context, feedback):
        import processing

        entry = self._entry_mode(self.parameterAsEnum(parameters, self.ENTRY, context))
        raster = self.parameterAsRasterLayer(parameters, self.INPUT_RASTER, context)
        work_dir = Path(self.parameterAsString(parameters, self.WORK_DIR, context))
        work_dir.mkdir(parents=True, exist_ok=True)
        conf = self.parameterAsDouble(parameters, self.CONF, context)
        pixel_size = self.parameterAsDouble(parameters, self.PIXEL_SIZE, context)

        def run(alg_id, params, label, start, span):
            if feedback.isCanceled():
                raise QgsProcessingException("Đã hủy.")
            feedback.pushInfo(f"===== {label} =====")
            child_context = _new_child_processing_context(context)
            try:
                result = processing.run(
                    alg_id,
                    params,
                    context=child_context,
                    feedback=_ChildFeedback(feedback, start, span),
                )
                return _normalize_child_result(result, params)
            finally:
                _release_processing_layers(child_context)

        run(
            _provider_algorithm("preflight"),
            {
                "INPUT_RASTER": raster,
                "INPUT_KIND": 1 if entry == "segmented" else 0,
                "WORK_DIR": str(work_dir),
                "DO_HASH": False,
            },
            "Bước 01 - Kiểm tra ảnh",
            0,
            10,
        )
        feedback.setProgress(10)

        # GSD do buoc 01 do duoc la nguon dung; khong hoi lai nguoi dung mot lan nua
        if pixel_size <= 0:
            manifest_path = work_dir / "run_manifest.json"
            if not manifest_path.exists():
                raise QgsProcessingException("Thiếu run_manifest.json của bước 01.")
            pixel_size = float(
                json.loads(manifest_path.read_text(encoding="utf-8")).get("gsd_m") or 0.0
            )
            if pixel_size <= 0:
                raise QgsProcessingException(
                    "Bước 01 không đo được GSD - nhập 'Kích thước pixel (m)' thủ công."
                )
            feedback.pushInfo(f"Kích thước pixel lấy từ bước 01: {pixel_size:g} m")

        if entry == "ai":
            run(
                _provider_algorithm("detect_candidates"),
                {
                    "WORK_DIR": str(work_dir),
                    "WEIGHTS": self.parameterAsString(parameters, self.WEIGHTS, context),
                    "CONF": conf,
                    "TILE_M": self.parameterAsDouble(parameters, self.TILE_M, context),
                },
                "Bước 02 - YOLO OBB",
                10,
                25,
            )
            feedback.setProgress(35)
            polygons = str(work_dir / "candidates.geojson")
        else:
            cage_labels = self.parameterAsString(parameters, self.CAGE_LABELS, context)
            water_labels = self.parameterAsString(parameters, self.WATER_LABELS, context)
            segmented = raster
            if entry == "traditional":
                cls = run(
                    _provider_algorithm("classify_kmeans"),
                    {
                        "INPUT": raster,
                        "CLASSES": 6,
                        "BRIGHT_MARGIN": 14.0,
                        "MAX_CAGE_FRACTION": 0.05,
                        "OUTPUT": str(work_dir / "classes_kmeans.tif"),
                    },
                    "Bước 03 - Phân loại / phân đoạn truyền thống",
                    10,
                    20,
                )
                segmented = cls["OUTPUT"]
                cage_labels = cls.get("CAGE_LABELS") or cage_labels
                water_labels = cls.get("WATER_LABELS") or water_labels
                if not cls.get("CAGE_LABELS"):
                    raise QgsProcessingException(
                        "Bước 03 không tách được lớp lồng bè - giảm ngưỡng độ sáng rồi chạy lại."
                    )
            vector_start = 30 if entry == "traditional" else 10
            vector_span = 15 if entry == "traditional" else 25
            res = run(
                _provider_algorithm("raster_to_vector"),
                {
                    "INPUT": segmented,
                    "CAGE_LABELS": cage_labels,
                    "WATER_LABELS": water_labels,
                    "STATUS_LABELS": "",
                    "MIN_COMPONENT_PIXELS": 0,
                    "FUSION_DISTANCE": 0.0,
                    "MAX_HOLE_AREA": 0.0,
                    "MIN_OBJECT_AREA": 0.0,
                    "MIN_RECTANGULARITY": 0.0,
                    "MIN_COMPACTNESS": 0.0,
                    "MIN_CAGE_RATIO": 0.0,
                    "MIN_THICKNESS": 0.0,
                    "EMPTY_WATER_RATIO": 0.0,
                    "OCCUPIED_RATIO": 0.0,
                    "DENSITY_RADIUS": 0.0,
                    "MIN_SCORE": 0.0,
                    "OUTPUT": str(work_dir / "segmented_vector.gpkg"),
                },
                "Bước 04 - Raster phân đoạn → vector",
                vector_start,
                vector_span,
            )
            polygons = res["OUTPUT"]

        downstream_start = 45 if entry == "traditional" else 35

        res = run(
            _provider_algorithm("split_objects_area"),
            {
                "INPUT": polygons,
                "PIXEL_SIZE": pixel_size,
                "REFERENCE_AREA": 0.0,
                "MIN_PART_RATIO": 0.45,
                "MAX_PARTS": 8,
                "STRICT_PIXEL_CHECK": True,
                "OUTPUT": str(work_dir / "split_objects.gpkg"),
            },
            "Bước 05 - Tách đối tượng",
            downstream_start,
            20 if entry == "traditional" else 25,
        )

        res = run(
            _provider_algorithm("vector_smoothing"),
            {
                "INPUT": res["OUTPUT"],
                "SMOOTHING_METHOD": self.parameterAsEnum(parameters, self.SMOOTH_METHOD, context),
                "SIMPLIFY_TOL": self.parameterAsDouble(parameters, self.SMOOTH_TOL, context),
                "OUTPUT": str(work_dir / "smoothed.gpkg"),
            },
            "Bước 06 - Làm mềm ranh giới",
            downstream_start + (20 if entry == "traditional" else 25),
            15,
        )

        res = run(
            _provider_algorithm("bounding_box_label"),
            {
                "INPUT": res["OUTPUT"],
                "FRAME_PADDING": 0.0,
                "FORCE_SQUARE": False,
                "REFERENCE_METHOD": 0,
                "REFERENCE_AREA": 0.0,
                "MIN_AREA_RATIO": 0.5,
                "LABEL_STYLE": 0,
                "LABEL_FIELD": "size_cls",
                "OUTPUT": str(work_dir / "bbox_label.gpkg"),
            },
            "Bước 07 - Khung bao và nhãn",
            downstream_start + (35 if entry == "traditional" else 40),
            10 if entry == "traditional" else 15,
        )

        out_gpkg = work_dir / "cages_final.gpkg"
        qc_params = {
            "INPUT": res["OUTPUT"],
            "IOU": 0.3,
            "OUTPUT": str(out_gpkg),
            "REPORT": str(work_dir / "qc_report.json"),
        }
        if self.parameterAsVectorLayer(parameters, self.REFERENCE, context) is not None:
            qc_params["REFERENCE"] = parameters[self.REFERENCE]
        export_start = 90 if entry == "traditional" else 90
        res = run(
            _provider_algorithm("export_qc"),
            qc_params,
            "Bước 08 - Xuất kết quả và QC",
            export_start,
            10,
        )
        feedback.setProgress(100)

        feedback.pushInfo(f"HOÀN TẤT. Kết quả: {out_gpkg}")
        return {
            "OUTPUT_GPKG": str(out_gpkg),
            "REPORT": res.get("REPORT"),
            "COUNT": res.get("COUNT"),
        }
