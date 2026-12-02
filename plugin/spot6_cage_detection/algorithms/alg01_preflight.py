"""01 - Kiem tra anh SPOT6 dau vao va tao run manifest."""

from __future__ import annotations

import datetime
import hashlib
import json
import math
from pathlib import Path

from qgis.core import (
    QgsProcessingException,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFolderDestination,
    QgsProcessingParameterRasterLayer,
)

from ..core import env, health, release_contract
from .base import Spot6Algorithm

# Dai GSD da kiem chung cho anh ve tinh SPOT6 (PAN-sharpened 1.5 m).
SPOT6_GSD_MIN = 1.0
SPOT6_GSD_MAX = 3.0
# GSD cua model phat hanh spot6_human_v3.
MODEL_GSD = 1.5

KIND_IMAGE = 0
KIND_SEGMENTED = 1


class Spot6PreflightAlgorithm(Spot6Algorithm):
    PUBLIC_IN_TOOLBOX = True
    INPUT_RASTER = "INPUT_RASTER"
    INPUT_KIND = "INPUT_KIND"
    WORK_DIR = "WORK_DIR"
    DO_HASH = "DO_HASH"

    def name(self):
        return "preflight"

    def displayName(self):
        return self.tr("01 - Kiểm tra ảnh SPOT6 (preflight)")

    def shortHelpString(self):
        return self.tr(
            "Kiểm tra CRS, GSD, số band, nodata và môi trường AI của ảnh SPOT6 "
            "; ghi run_manifest.json vào thư mục làm việc. "
            "Các bước sau đọc manifest này.\n\n"
            "Model phát hành chỉ là công cụ hỗ trợ rà soát. Không có lớp tham chiếu độc lập "
            "thì báo cáo luôn là UNVERIFIED_WITHOUT_REFERENCE_LABELS."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterRasterLayer(
                self.INPUT_RASTER, self.tr("Raster đầu vào (GeoTIFF)")
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.INPUT_KIND,
                self.tr("Loại raster"),
                options=[
                    self.tr("Ảnh SPOT6 RGB (đi tiếp bước 02/03)"),
                    self.tr("Raster đã phân đoạn n lớp (đi tiếp bước 04)"),
                ],
                defaultValue=KIND_IMAGE,
            )
        )
        self.addParameter(
            QgsProcessingParameterFolderDestination(
                self.WORK_DIR, self.tr("Thư mục làm việc (chứa kết quả các bước)")
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.DO_HASH, self.tr("Tính SHA-256 của ảnh (chậm với ảnh lớn)"), defaultValue=False
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        if env.installed_release_present():
            try:
                report = health.check_and_repair(env.tool_data_dir(), env.plugin_dir())
            except health.HealthError as exc:
                raise QgsProcessingException(str(exc)) from exc
            if report.restart_required:
                raise QgsProcessingException(
                    "Plugin da duoc khoi phuc. Hay khoi dong lai QGIS truoc khi chay."
                )
            if report.repaired:
                feedback.pushInfo("Da khoi phuc goi phat hanh: " + ", ".join(report.repaired))

        layer = self.parameterAsRasterLayer(parameters, self.INPUT_RASTER, context)
        if layer is None:
            raise QgsProcessingException("Cần chọn ảnh raster đầu vào.")
        work_dir = Path(self.parameterAsString(parameters, self.WORK_DIR, context))
        input_kind = self.parameterAsEnum(parameters, self.INPUT_KIND, context)
        do_hash = self.parameterAsBoolean(parameters, self.DO_HASH, context)
        work_dir.mkdir(parents=True, exist_ok=True)

        src_path = layer.source().split("|")[0]
        from osgeo import gdal

        gdal.UseExceptions()
        ds = gdal.Open(src_path)
        if ds is None:
            raise QgsProcessingException(f"GDAL không mở được ảnh: {src_path}")
        gt = ds.GetGeoTransform(can_return_null=True)
        if gt is None:
            ds = None
            raise QgsProcessingException(
                "Raster không có GeoTransform địa lý; hãy georeference ảnh trước khi xử lý."
            )
        srs = ds.GetSpatialRef()
        if srs is None or not srs.IsProjected():
            ds = None
            raise QgsProcessingException(
                "Raster phải có CRS chiếu hợp lệ. Không xử lý trực tiếp CRS địa lý (kinh/vĩ độ) "
                "vì diện tích, khoảng cách và tile sẽ sai đơn vị."
            )
        try:
            linear_units_to_metre = float(srs.GetLinearUnits())
        except (TypeError, ValueError):
            linear_units_to_metre = 0.0
        if not math.isfinite(linear_units_to_metre) or not math.isclose(
            linear_units_to_metre, 1.0, rel_tol=0.0, abs_tol=1e-6
        ):
            ds = None
            raise QgsProcessingException(
                "SPOT6 hiện yêu cầu CRS chiếu có đơn vị mét. Hãy chuyển raster từ feet/đơn vị "
                "khác sang CRS mét trước khi chạy."
            )

        crs_authority = srs.GetAuthorityName(None)
        crs_authority_code = srs.GetAuthorityCode(None)
        epsg = (
            crs_authority_code
            if str(crs_authority or "").upper() == "EPSG"
            else None
        )
        pixel_width_m = math.hypot(float(gt[1]), float(gt[4]))
        pixel_height_m = math.hypot(float(gt[2]), float(gt[5]))
        pixel_area_m2 = abs(float(gt[1]) * float(gt[5]) - float(gt[2]) * float(gt[4]))
        if (
            not all(math.isfinite(value) for value in (pixel_width_m, pixel_height_m, pixel_area_m2))
            or pixel_width_m <= 0
            or pixel_height_m <= 0
            or pixel_area_m2 <= 0
        ):
            ds = None
            raise QgsProcessingException("GeoTransform của raster không hợp lệ hoặc pixel có diện tích bằng 0.")
        gsd = math.sqrt(pixel_area_m2)

        warnings = []
        if epsg is None:
            warnings.append(
                "CRS chiếu theo mét nhưng không có mã EPSG. Kết quả sẽ giữ CRS WKT gốc; "
                "hãy xác nhận CRS này đúng với dữ liệu nguồn."
            )
        if max(pixel_width_m, pixel_height_m) / min(pixel_width_m, pixel_height_m) > 1.05:
            warnings.append(
                "Pixel không vuông (chênh lệch kích thước trục trên 5%). Pipeline sẽ tính "
                "tile theo riêng kích thước pixel X/Y."
            )

        band1 = ds.GetRasterBand(1)
        dtype = gdal.GetDataTypeName(band1.DataType)
        if input_kind == KIND_IMAGE:
            if ds.RasterCount < 3:
                raise QgsProcessingException(
                    f"Raster chỉ có {ds.RasterCount} band - bước 02/03 cần ảnh màu RGB. "
                    "Nếu đây là raster đã phân đoạn, chọn lại 'Loại raster'."
                )
            if dtype != "Byte":
                warnings.append(
                    f"Band kiểu {dtype} (không phải Byte 8-bit) - hãy giãn về 8-bit trước "
                    "khi chạy YOLO, nếu không ảnh cắt tile sẽ tối/trắng."
                )
        elif dtype not in ("Byte", "UInt16", "Int16", "UInt32", "Int32"):
            warnings.append(
                f"Raster phân đoạn có band kiểu {dtype} (số thực) - nhãn lớp phải là số "
                "nguyên, bước 04 có thể không khớp nhãn nào."
            )

        if not (SPOT6_GSD_MIN <= gsd <= SPOT6_GSD_MAX):
            warnings.append(
                f"GSD {gsd:.3f} m/px ngoài dải SPOT6 dự kiến "
                f"({SPOT6_GSD_MIN}-{SPOT6_GSD_MAX} m) - kiểm tra lại nguồn ảnh."
            )
        scale_gap = gsd / MODEL_GSD if MODEL_GSD > 0 else 0.0
        needs_ai = input_kind == KIND_IMAGE and env.release_edition() != release_contract.EDITION_TRADITIONAL
        if needs_ai and scale_gap >= 3.0:
            warnings.append(
                f"GSD ảnh lệch ~{scale_gap:.0f} lần so với model phát hành "
                f"({gsd:.2f} m vs {MODEL_GSD:.2f} m). Kết quả cần được rà soát thủ công."
            )

        alpha_band = None
        nodata_by_band = []
        mask_available = False
        for band_index in range(1, ds.RasterCount + 1):
            candidate_band = ds.GetRasterBand(band_index)
            nodata_by_band.append(candidate_band.GetNoDataValue())
            if band_index <= 3:
                mask_flags = candidate_band.GetMaskFlags()
                if mask_flags != gdal.GMF_ALL_VALID:
                    mask_available = True
            if candidate_band.GetColorInterpretation() == gdal.GCI_AlphaBand:
                alpha_band = band_index
        has_alpha = alpha_band is not None
        nodata = nodata_by_band[0] if nodata_by_band else None
        has_validity_mask = has_alpha or any(value is not None for value in nodata_by_band) or mask_available
        if input_kind == KIND_IMAGE and not has_validity_mask:
            warnings.append(
                "Raster không khai báo NoData, alpha hoặc mask hợp lệ. Pipeline sẽ không tự "
                "coi pixel RGB=0 là nền; hãy kiểm tra và thiết lập mask/NoData trước khi chạy."
            )

        py = env.venv_python() if needs_ai else None
        weights = env.default_weights() if needs_ai else None
        if needs_ai:
            if py is None:
                warnings.append(
                    "Chưa có runtime AI của bản phát hành. Mở 'Sức khỏe & Sửa chữa' "
                    "hoặc chạy lại Setup.exe ở chế độ Repair."
                )
            if weights is None:
                warnings.append("Chưa có YOLO weights - bước 02 cần chỉ định tham số weights.")

        sha256 = None
        if do_hash:
            feedback.pushInfo("Đang tính SHA-256...")
            h = hashlib.sha256()
            with open(src_path, "rb") as fh:
                while True:
                    chunk = fh.read(1 << 22)
                    if not chunk:
                        break
                    h.update(chunk)
                    if feedback.isCanceled():
                        raise QgsProcessingException("Đã hủy.")
            sha256 = h.hexdigest()

        manifest = {
            "created": datetime.datetime.now().isoformat(timespec="seconds"),
            "sensor": "SPOT6",
            "input_kind": "segmented_labels" if input_kind == KIND_SEGMENTED else "rgb_image",
            "raster": str(src_path),
            "sha256": sha256,
            "epsg": epsg,
            "crs_authority": crs_authority,
            "crs_authority_code": crs_authority_code,
            "crs_wkt": srs.ExportToWkt() if srs else None,
            "size_px": [ds.RasterXSize, ds.RasterYSize],
            "gsd_m": gsd,
            "gsd_x_m": pixel_width_m,
            "gsd_y_m": pixel_height_m,
            "pixel_area_m2": pixel_area_m2,
            "bands": ds.RasterCount,
            "dtype": dtype,
            "has_alpha": has_alpha,
            "alpha_band": alpha_band,
            "nodata": nodata,
            "nodata_by_band": nodata_by_band,
            "validity_mask_available": has_validity_mask,
            "venv_python": str(py) if py else None,
            "yolo_weights": str(weights) if weights else None,
            "trained_gsd_m": MODEL_GSD,
            "domain_shift_factor": round(scale_gap, 2),
            "release": env.release_provenance(),
            "accuracy_status": "PILOT_UNVALIDATED",
            "warnings": warnings,
        }
        out = work_dir / "run_manifest.json"
        out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

        for w in warnings:
            feedback.reportError("CẢNH BÁO: " + w, fatalError=False)
        feedback.pushInfo(f"Manifest: {out}")
        feedback.pushInfo(
            f"Ảnh {ds.RasterXSize}x{ds.RasterYSize}px, GSD {gsd:.3f} m, "
            f"{'EPSG:' + str(epsg) if epsg else 'CRS chiếu tùy biến'}, "
            f"{ds.RasterCount} band {dtype}"
        )
        return {"MANIFEST": str(out), "WORK_DIR": str(work_dir), "WARNINGS": len(warnings)}
