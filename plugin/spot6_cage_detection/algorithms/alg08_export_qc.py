"""08 - Xuat ket qua + bao cao QC (co doi chieu lop tham chieu neu co)."""

from __future__ import annotations

import datetime
import json
import os
import statistics
import uuid
from contextlib import suppress
from pathlib import Path

from qgis.core import (
    QgsFeature,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsProcessing,
    QgsProcessingException,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterFileDestination,
    QgsProcessingParameterNumber,
    QgsProcessingParameterVectorLayer,
    QgsSpatialIndex,
    QgsCoordinateTransform,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QVariant

from ..core.geo_contract import is_projected_metre_crs
from ..core.qc_matching import optimal_iou_matching
from .base import Spot6Algorithm

UNVERIFIED = "UNVERIFIED_WITHOUT_REFERENCE_LABELS"


class Spot6ExportQcAlgorithm(Spot6Algorithm):
    PUBLIC_IN_TOOLBOX = True
    INPUT = "INPUT"
    REFERENCE = "REFERENCE"
    IOU = "IOU"
    OUTPUT = "OUTPUT"
    REPORT = "REPORT"

    def name(self):
        return "export_qc"

    def displayName(self):
        return self.tr("08 - Xuất kết quả và báo cáo QC")

    def shortHelpString(self):
        return self.tr(
            "Xuất lớp lồng bè cuối cùng và ghi báo cáo QC (JSON + TXT): số đối tượng, "
            "thống kê diện tích, phân bố nhãn kích thước.\n\n"
            "Nếu chọn lớp tham chiếu (nhãn tay), công cụ ghép cặp theo IoU và tính "
            "Precision/Recall/F1. KHÔNG có lớp tham chiếu thì báo cáo ghi rõ "
            f"{UNVERIFIED} - không được trích dẫn như độ chính xác."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.INPUT,
                self.tr("Lớp lồng bè cuối (kết quả bước 07)"),
                [QgsProcessing.TypeVectorPolygon],
            )
        )
        self.addParameter(
            QgsProcessingParameterVectorLayer(
                self.REFERENCE,
                self.tr("Lớp tham chiếu nhãn tay (tùy chọn)"),
                [QgsProcessing.TypeVectorPolygon],
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.IOU,
                self.tr("Ngưỡng IoU khi ghép cặp với lớp tham chiếu"),
                QgsProcessingParameterNumber.Double,
                defaultValue=0.3,
                minValue=0.05,
                maxValue=0.95,
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT, self.tr("Lớp lồng bè xuất ra"), QgsProcessing.TypeVectorPolygon
            )
        )
        self.addParameter(
            QgsProcessingParameterFileDestination(
                self.REPORT,
                self.tr("Báo cáo QC (.json)"),
                fileFilter="JSON (*.json)",
                defaultValue="qc_report.json",
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, self.INPUT, context)
        if source is None:
            raise QgsProcessingException("Cần lớp lồng bè đầu vào.")
        if not is_projected_metre_crs(source.sourceCrs()):
            raise QgsProcessingException(
                "Bước 08 yêu cầu lớp kết quả có CRS chiếu theo mét để báo cáo diện tích m²."
            )
        iou_thr = self.parameterAsDouble(parameters, self.IOU, context)
        report_path = Path(self.parameterAsFileOutput(parameters, self.REPORT, context))

        provenance = self._run_provenance(report_path)
        fields = QgsFields()
        for field in source.fields():
            if field.name().lower() != "fid":
                fields.append(field)
        provenance_fields = {
            "release_id": provenance.get("release_id"),
            "release_version": provenance.get("release_version"),
            "release_status": provenance.get("release_status"),
            "model_validation": provenance.get("model_validation_status"),
            "model_id": provenance.get("model_id"),
            "weights_sha": provenance.get("weights_sha256"),
        }
        for name in provenance_fields:
            if fields.indexFromName(name) < 0:
                fields.append(QgsField(name, QVariant.String, len=80))
        sink_parameters, staged_output, final_output = self._staged_gpkg_parameters(
            parameters, self.parameterAsOutputLayer(parameters, self.OUTPUT, context)
        )
        sink, dest_id = self.parameterAsSink(
            sink_parameters, self.OUTPUT, context, fields, QgsWkbTypes.Polygon, source.sourceCrs()
        )
        if sink is None:
            raise QgsProcessingException("Không tạo được lớp kết quả.")

        areas = []
        size_hist = {}
        geoms = []
        input_feature_count = source.featureCount()
        invalid_geometry_count = 0
        has_size_cls = fields.indexFromName("size_cls") >= 0
        for feature in source.getFeatures():
            if feedback.isCanceled():
                sink = None
                self._remove_staged_output(staged_output)
                raise QgsProcessingException("Đã hủy: không ghi đè kết quả QC trước đó.")
            geometry = feature.geometry()
            if geometry is None or geometry.isEmpty():
                invalid_geometry_count += 1
                continue
            areas.append(float(geometry.area()))
            geoms.append(geometry)
            if has_size_cls:
                key = str(feature["size_cls"])
                size_hist[key] = size_hist.get(key, 0) + 1
            out = QgsFeature(fields)
            out.setId(QgsFeature().id())
            out.setGeometry(geometry)
            # Do not copy the provider's hidden primary-key field ``fid`` into the
            # output schema. Build attributes by field name so removing that key
            # cannot shift every downstream value by one column.
            out.setAttributes(
                [
                    feature[field.name()]
                    if source.fields().indexFromName(field.name()) >= 0
                    else None
                    for field in fields
                ]
            )
            for name, value in provenance_fields.items():
                if value is not None:
                    out.setAttribute(name, str(value))
            sink.addFeature(out)

        areas_sorted = sorted(areas)
        n = len(areas_sorted)
        stats = {
            "input_feature_count": input_feature_count,
            "invalid_geometry_count": invalid_geometry_count,
            "count": n,
            "area_total_m2": round(sum(areas_sorted), 2),
            "area_min_m2": round(areas_sorted[0], 2) if n else None,
            "area_max_m2": round(areas_sorted[-1], 2) if n else None,
            "area_mean_m2": round(sum(areas_sorted) / n, 2) if n else 0.0,
            "area_median_m2": round(statistics.median(areas_sorted), 2) if n else 0.0,
        }

        evaluation = {"status": UNVERIFIED}
        reference = self.parameterAsVectorLayer(parameters, self.REFERENCE, context)
        if reference is not None:
            try:
                evaluation = self._evaluate(
                    geoms,
                    reference,
                    iou_thr,
                    feedback,
                    source.sourceCrs(),
                    context.transformContext(),
                )
            except QgsProcessingException:
                sink = None
                self._remove_staged_output(staged_output)
                raise
        if feedback.isCanceled():
            sink = None
            self._remove_staged_output(staged_output)
            raise QgsProcessingException("Đã hủy: không ghi đè kết quả QC trước đó.")

        report = {
            "created": datetime.datetime.now().isoformat(timespec="seconds"),
            "tool": "SPOT6 Cage Detection",
            "input_crs": source.sourceCrs().authid(),
            "statistics": stats,
            "size_class_histogram": size_hist,
            "evaluation": evaluation,
            "release": provenance,
        }
        result_status = (
            "DETECTIONS_FOUND"
            if n
            else "NO_DETECTIONS"
            if input_feature_count == 0
            else "NO_VALID_GEOMETRY"
        )
        report["result_status"] = result_status

        # Flush and commit the GeoPackage first. A failed commit therefore leaves
        # the previous report untouched rather than pairing it with an old GPKG.
        sink = None
        if staged_output is not None:
            try:
                os.replace(staged_output, final_output)
                self._validate_committed_vector(Path(final_output))
            except OSError as exc:
                self._remove_staged_output(staged_output)
                raise QgsProcessingException(f"Khong the ghi GPKG ket qua: {exc}") from exc
            except QgsProcessingException:
                self._remove_staged_output(final_output)
                raise
            dest_id = final_output

        report_path.parent.mkdir(parents=True, exist_ok=True)
        self._write_text_atomically(
            report_path, json.dumps(report, indent=2, ensure_ascii=False) + "\n"
        )
        txt_path = report_path.with_suffix(".txt")
        self._write_text_atomically(txt_path, self._as_text(report))

        feedback.pushInfo(f"Số lồng bè: {n}, tổng diện tích {stats['area_total_m2']} m2")
        if result_status == "NO_DETECTIONS":
            feedback.pushInfo("Không phát hiện lồng bè; đã xuất lớp kết quả rỗng và báo cáo QC.")
        elif result_status == "NO_VALID_GEOMETRY":
            feedback.reportError(
                "Lớp đầu vào có feature nhưng không có hình học hợp lệ; "
                "đã xuất lớp rỗng với trạng thái NO_VALID_GEOMETRY.",
                fatalError=False,
            )
        if evaluation.get("status") == UNVERIFIED:
            feedback.reportError(
                "CHÚ Ý: không có lớp tham chiếu nên KHÔNG có độ chính xác. "
                f"Báo cáo ghi {UNVERIFIED}.",
                fatalError=False,
            )
        else:
            feedback.pushInfo(
                f"P={evaluation['precision']} R={evaluation['recall']} "
                f"F1={evaluation['f1']} (IoU>={iou_thr})"
            )
        feedback.pushInfo(f"Báo cáo: {report_path}")
        return {"OUTPUT": dest_id, "REPORT": str(report_path), "COUNT": n}

    @classmethod
    def _staged_gpkg_parameters(cls, parameters, destination):
        """Write file GeoPackages to a sibling temporary path until QC succeeds."""
        if not isinstance(destination, str) or "|" in destination:
            return parameters, None, destination
        target = Path(destination)
        if target.suffix.lower() != ".gpkg":
            return parameters, None, destination
        temporary = target.with_name(f".{target.stem}.{uuid.uuid4().hex}.incomplete.gpkg")
        staged = dict(parameters)
        staged[cls.OUTPUT] = str(temporary)
        return staged, temporary, destination

    @staticmethod
    def _remove_staged_output(path):
        if path is None:
            return
        for candidate in (Path(path), Path(f"{path}-wal"), Path(f"{path}-shm")):
            with suppress(FileNotFoundError):
                candidate.unlink()

    @staticmethod
    def _validate_committed_vector(path: Path):
        layer = QgsVectorLayer(str(path), path.stem, "ogr")
        if not layer.isValid():
            raise QgsProcessingException(f"GPKG sau khi ghi không mở lại được: {path}")

    @staticmethod
    def _write_text_atomically(path: Path, text: str):
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(text, encoding="utf-8")
            os.replace(temporary, path)
        finally:
            if temporary.exists():
                temporary.unlink()

    @staticmethod
    def _run_provenance(report_path):
        """Carry immutable release/model identifiers from the preflight run manifest."""
        candidate = report_path.parent / "run_manifest.json"
        if not candidate.is_file():
            return {"release_id": "UNKNOWN", "release_status": "UNVERIFIED"}
        try:
            manifest = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return {"release_id": "UNKNOWN", "release_status": "UNVERIFIED"}
        release_doc = manifest.get("release") or {}
        if not isinstance(release_doc, dict):
            return {"release_id": "UNKNOWN", "release_status": "UNVERIFIED"}
        inference = manifest.get("inference") or {}
        if isinstance(inference, dict) and isinstance(inference.get("release"), dict):
            release_doc = inference["release"]
        return {
            "release_id": release_doc.get("release_id", "UNKNOWN"),
            "release_version": release_doc.get("release_version"),
            "release_status": release_doc.get("release_status", "UNVERIFIED"),
            "model_validation_status": release_doc.get("model_validation_status"),
            "model_id": release_doc.get("model_id"),
            "weights_sha256": release_doc.get("weights_sha256"),
            "preprocess_id": release_doc.get("preprocess_id"),
        }

    @staticmethod
    def _evaluate(
        geoms,
        reference,
        iou_thr,
        feedback,
        target_crs,
        transform_context,
    ):
        if not reference.crs().isValid() or not target_crs.isValid():
            raise QgsProcessingException(
                "Không thể tính QC: lớp kết quả và lớp tham chiếu phải có CRS hợp lệ."
            )

        transform = None
        if reference.crs() != target_crs:
            try:
                transform = QgsCoordinateTransform(
                    reference.crs(), target_crs, transform_context
                )
            except Exception as exc:
                raise QgsProcessingException(
                    f"Không tạo được phép chuyển CRS cho lớp tham chiếu: {exc}"
                ) from exc

        # Reproject the reference geometries before building the spatial index.
        reference_index = QgsSpatialIndex()
        ref_geoms = {}
        for reference_feature in reference.getFeatures():
            if feedback.isCanceled():
                raise QgsProcessingException("Đã hủy: không ghi đè kết quả QC trước đó.")
            geometry = reference_feature.geometry()
            if geometry is None or geometry.isEmpty():
                continue
            geometry = QgsGeometry(geometry)
            if transform is not None:
                try:
                    result = geometry.transform(transform)
                except Exception as exc:
                    raise QgsProcessingException(
                        f"Không chuyển được CRS hình học tham chiếu: {exc}"
                    ) from exc
                if result != 0:
                    raise QgsProcessingException(
                        "Không chuyển được CRS hình học tham chiếu; QC bị hủy."
                    )
            indexed_feature = QgsFeature()
            indexed_feature.setId(len(ref_geoms))
            indexed_feature.setGeometry(geometry)
            if reference_index.addFeature(indexed_feature):
                ref_geoms[indexed_feature.id()] = geometry

        if not ref_geoms:
            return {"status": UNVERIFIED, "note": "Lớp tham chiếu rỗng hoặc không có hình học hợp lệ."}

        edges = []
        for detection_index, detection in enumerate(geoms):
            if feedback.isCanceled():
                raise QgsProcessingException("Đã hủy: không ghi đè kết quả QC trước đó.")
            detection_area = detection.area()
            if detection_area <= 0:
                continue
            for reference_index_id in reference_index.intersects(detection.boundingBox()):
                reference_geometry = ref_geoms[reference_index_id]
                intersection = detection.intersection(reference_geometry)
                if intersection is None or intersection.isEmpty():
                    continue
                intersection_area = intersection.area()
                union_area = detection_area + reference_geometry.area() - intersection_area
                if union_area <= 0:
                    continue
                iou = intersection_area / union_area
                if iou >= iou_thr:
                    edges.append((detection_index, reference_index_id, iou))

        matches = optimal_iou_matching(
            len(geoms),
            len(ref_geoms),
            edges,
            iou_thr,
        )
        ious = [match[2] for match in matches]
        tp = len(ious)
        fp = len(geoms) - tp
        fn = len(ref_geoms) - tp
        precision = tp / len(geoms) if geoms else 0.0
        recall = tp / len(ref_geoms)
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
        return {
            "status": "EVALUATED_AGAINST_REFERENCE",
            "iou_threshold": iou_thr,
            "reference_count": len(ref_geoms),
            "detection_count": len(geoms),
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": round(precision, 3),
            "recall": round(recall, 3),
            "f1": round(f1, 3),
            "mean_iou_matched": round(sum(ious) / len(ious), 3) if ious else 0.0,
            "caveat": "Chi so nay chi dung tren pham vi lop tham chieu phu; "
            "vung khong co nhan tay khong duoc kiem chung.",
        }

    @staticmethod
    def _as_text(report):
        lines = [
            "BAO CAO QC - NHAN DIEN LONG BE SPOT6",
            f"Thoi diem: {report['created']}",
            f"CRS: {report['input_crs']}",
            "",
            "THONG KE:",
        ]
        for key, value in report["statistics"].items():
            lines.append(f"  {key}: {value}")
        if report["size_class_histogram"]:
            lines.append("")
            lines.append("PHAN BO NHAN KICH THUOC:")
            for key in sorted(report["size_class_histogram"]):
                lines.append(f"  {key}: {report['size_class_histogram'][key]}")
        lines.append("")
        lines.append("DANH GIA:")
        for key, value in report["evaluation"].items():
            lines.append(f"  {key}: {value}")
        return "\n".join(lines) + "\n"
