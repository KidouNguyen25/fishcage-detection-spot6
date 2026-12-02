"""03 - Phan lop phi giam sat anh RGB (k-means) truoc khi nhan dien.

Buoc nay lap lai cach lam kinh dien: phan cum pho anh thanh k lop, chon lop
"long be" va lop "mat nuoc" theo do sang trung binh cua tam cum, roi giao raster
phan lop cho buoc 04. Nho vay nhanh co dien chay duoc tu anh RGB tho, khong con
doi nguoi dung nap san mot raster da phan doan tu phan mem khac.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from osgeo import gdal
from qgis.core import (
    QgsProcessingException,
    QgsProcessingParameterNumber,
    QgsProcessingParameterRasterDestination,
    QgsProcessingParameterRasterLayer,
)

from .base import Spot6Algorithm

LUM = np.array([0.299, 0.587, 0.114], dtype=np.float32)
SAMPLE_PX = 60000
ROW_BLOCK = 256
COL_BLOCK = 1024


def kmeans_centers(sample, k, iters=25, tol=0.05):
    """K-means tren mau diem anh. Khoi tao theo phan vi do sang nen ket qua
    lap lai duoc, khong phu thuoc bo sinh so ngau nhien."""
    lum = sample @ LUM
    qs = np.percentile(lum, np.linspace(2.0, 98.0, k))
    centers = np.stack(
        [sample[int(np.argmin(np.abs(lum - q)))] for q in qs]
    ).astype(np.float32)
    for _ in range(iters):
        dist = ((sample[:, None, :] - centers[None, :, :]) ** 2).sum(2)
        lab = dist.argmin(1)
        new = centers.copy()
        for c in range(k):
            m = lab == c
            if m.any():
                new[c] = sample[m].mean(0)
        done = bool(np.allclose(new, centers, atol=tol))
        centers = new
        if done:
            break
    return centers


def assign_labels(rgb, centers):
    """Gan nhan 1..k cho tung diem anh, chay theo dai dong de khoi ton bo nho."""
    h, w, _ = rgb.shape
    out = np.zeros((h, w), dtype=np.uint8)
    for y0 in range(0, h, ROW_BLOCK):
        y1 = min(h, y0 + ROW_BLOCK)
        blk = rgb[y0:y1].reshape(-1, 3).astype(np.float32)
        dist = ((blk[:, None, :] - centers[None, :, :]) ** 2).sum(2)
        out[y0:y1] = (dist.argmin(1).astype(np.uint8) + 1).reshape(y1 - y0, -1)
    return out


def split_classes_from_counts(counts, centers, margin, cap):
    """Choose cage/water classes from a raster-wide histogram."""
    counts = np.asarray(counts, dtype=np.int64)
    k = centers.shape[0]
    if counts.shape != (k,):
        raise ValueError("class histogram must contain one count per cluster")
    lum = centers @ LUM
    water_i = int(counts.argmax())
    frac = counts / max(1, int(counts.sum()))
    cage, cum = [], 0.0
    for c in sorted(range(k), key=lambda i: -float(lum[i])):
        if c == water_i or float(lum[c] - lum[water_i]) < margin:
            continue
        if cum + float(frac[c]) > cap:
            continue
        cage.append(c + 1)
        cum += float(frac[c])
    water = [c + 1 for c in range(k) if (c + 1) not in cage]
    return cage, water, lum, counts, cum


def split_classes(labels, centers, margin, cap):
    """Compatibility wrapper for in-memory callers and existing fixtures."""
    counts = np.bincount(
        np.asarray(labels, dtype=np.int64).ravel(),
        minlength=centers.shape[0] + 1,
    )[1 : centers.shape[0] + 1]
    return split_classes_from_counts(counts, centers, margin, cap)


def _read_rgb_window(dataset, xoff, yoff, width, height):
    """Read a bounded RGB window; never materialize the full source raster."""
    bands = [
        dataset.GetRasterBand(index).ReadAsArray(xoff, yoff, width, height)
        for index in (1, 2, 3)
    ]
    if any(band is None for band in bands):
        raise QgsProcessingException("Không đọc được một trong ba band RGB.")
    return np.dstack(bands).astype(np.float32, copy=False)


def _read_valid_window(dataset, xoff, yoff, width, height):
    """Combine GDAL per-band masks, including nodata and alpha-derived masks."""
    masks = [
        dataset.GetRasterBand(index)
        .GetMaskBand()
        .ReadAsArray(xoff, yoff, width, height)
        for index in (1, 2, 3)
    ]
    if any(mask is None for mask in masks):
        raise QgsProcessingException("Không đọc được mask hợp lệ của raster.")
    return np.logical_and.reduce([mask > 0 for mask in masks])


class Spot6ClassifyAlgorithm(Spot6Algorithm):
    PUBLIC_IN_TOOLBOX = True

    INPUT = "INPUT"
    CLASSES = "CLASSES"
    BRIGHT_MARGIN = "BRIGHT_MARGIN"
    MAX_CAGE_FRACTION = "MAX_CAGE_FRACTION"
    OUTPUT = "OUTPUT"

    def name(self):
        return "classify_kmeans"

    def displayName(self):
        return self.tr("03 - Phân loại / phân đoạn ảnh truyền thống (K-means)")

    def shortHelpString(self):
        return self.tr(
            "Phân cụm phổ ảnh RGB thành k lớp bằng k-means, rồi tự chọn lớp lồng bè "
            "và lớp mặt nước theo độ sáng trung bình của tâm cụm.\n\n"
            "Đầu ra là raster phân lớp 1 băng (giá trị 1..k, 0 = NoData) dùng làm đầu vào cho "
            "bước 04. Hai chuỗi nhãn lớp được ghi ra nhật ký và trả về ở khóa "
            "CAGE_LABELS / WATER_LABELS để nối thẳng sang bước 04."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterRasterLayer(self.INPUT, self.tr("Ảnh RGB đầu vào"))
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.CLASSES,
                self.tr("Số lớp k"),
                QgsProcessingParameterNumber.Integer,
                defaultValue=6,
                minValue=3,
                maxValue=24,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.BRIGHT_MARGIN,
                self.tr("Độ sáng vượt lớp nước tối thiểu (mức xám)"),
                QgsProcessingParameterNumber.Double,
                defaultValue=14.0,
                minValue=0.0,
                maxValue=128.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MAX_CAGE_FRACTION,
                self.tr("Tỷ lệ diện tích tối đa của nhóm lớp lồng bè"),
                QgsProcessingParameterNumber.Double,
                defaultValue=0.05,
                minValue=0.005,
                maxValue=0.5,
            )
        )
        self.addParameter(
            QgsProcessingParameterRasterDestination(
                self.OUTPUT, self.tr("Raster phân lớp đầu ra")
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        layer = self.parameterAsRasterLayer(parameters, self.INPUT, context)
        if layer is None:
            raise QgsProcessingException("Không đọc được raster đầu vào.")
        k = self.parameterAsInt(parameters, self.CLASSES, context)
        margin = self.parameterAsDouble(parameters, self.BRIGHT_MARGIN, context)
        cap = self.parameterAsDouble(parameters, self.MAX_CAGE_FRACTION, context)
        out_path = self.parameterAsOutputLayer(parameters, self.OUTPUT, context)

        src = gdal.Open(str(layer.source()).split("|", 1)[0], gdal.GA_ReadOnly)
        if src is None:
            raise QgsProcessingException("GDAL không mở được raster đầu vào.")
        if src.RasterCount < 3:
            src = None
            raise QgsProcessingException("Ảnh đầu vào phải có tối thiểu 3 băng RGB.")
        spatial_ref = src.GetSpatialRef()
        try:
            linear_units_to_metre = float(spatial_ref.GetLinearUnits()) if spatial_ref else 0.0
        except (TypeError, ValueError):
            linear_units_to_metre = 0.0
        if (
            spatial_ref is None
            or not spatial_ref.IsProjected()
            or abs(linear_units_to_metre - 1.0) > 1e-6
        ):
            src = None
            raise QgsProcessingException(
                "Phân loại truyền thống yêu cầu raster có CRS chiếu và đơn vị mét."
            )
        geotransform = src.GetGeoTransform(can_return_null=True)
        if geotransform is None:
            src = None
            raise QgsProcessingException(
                "Raster không có GeoTransform địa lý; hãy georeference ảnh trước khi phân loại."
            )

        width = int(src.RasterXSize)
        height = int(src.RasterYSize)
        sample_scale = math.sqrt(SAMPLE_PX / float(max(width * height, 1)))
        sample_width = min(width, max(1, int(width * sample_scale)))
        sample_height = min(height, max(1, SAMPLE_PX // sample_width))
        sample_rgb = np.dstack(
            [
                src.GetRasterBand(index).ReadAsArray(
                    buf_xsize=sample_width,
                    buf_ysize=sample_height,
                )
                for index in (1, 2, 3)
            ]
        ).astype(np.float32, copy=False)
        sample_valid = np.logical_and.reduce(
            [
                src.GetRasterBand(index)
                .GetMaskBand()
                .ReadAsArray(buf_xsize=sample_width, buf_ysize=sample_height) > 0
                for index in (1, 2, 3)
            ]
        )
        valid_samples = sample_rgb[sample_valid]
        if valid_samples.size == 0:
            src = None
            raise QgsProcessingException(
                "Raster không có pixel RGB hợp lệ sau khi áp dụng NoData/alpha mask."
            )

        rng = np.random.default_rng(20260829)
        n = min(SAMPLE_PX, len(valid_samples))
        sample = valid_samples[
            rng.choice(len(valid_samples), size=n, replace=False)
        ]
        feedback.pushInfo(f"Phân cụm {k} lớp trên {n} điểm ảnh hợp lệ được lấy mẫu.")
        centers = kmeans_centers(sample, k)
        if feedback.isCanceled():
            src = None
            raise QgsProcessingException("Đã hủy.")

        block_count = math.ceil(height / ROW_BLOCK) * math.ceil(width / COL_BLOCK)
        class_counts = np.zeros(k, dtype=np.int64)
        completed = 0
        # Pass 1: count classes over the entire scene without keeping labels in RAM.
        for yoff in range(0, height, ROW_BLOCK):
            win_height = min(ROW_BLOCK, height - yoff)
            for xoff in range(0, width, COL_BLOCK):
                if feedback.isCanceled():
                    src = None
                    raise QgsProcessingException("Đã hủy trong khi thống kê lớp.")
                win_width = min(COL_BLOCK, width - xoff)
                rgb = _read_rgb_window(src, xoff, yoff, win_width, win_height)
                valid = _read_valid_window(src, xoff, yoff, win_width, win_height)
                if valid.any():
                    labels = assign_labels(rgb, centers)
                    class_counts += np.bincount(
                        labels[valid].astype(np.int64) - 1,
                        minlength=k,
                    )
                completed += 1
                feedback.setProgress(int(45 * completed / max(block_count, 1)))

        cage, water, lum, counts, cum = split_classes_from_counts(
            class_counts, centers, margin, cap
        )
        for c in range(k):
            feedback.pushInfo(
                "  lớp %2d: độ sáng %6.1f · %6.2f %% diện tích%s"
                % (
                    c + 1,
                    float(lum[c]),
                    100.0 * counts[c] / max(1, counts.sum()),
                    "  <- lồng bè" if (c + 1) in cage else "",
                )
            )
        if not cage:
            feedback.reportError(
                "Không có lớp nào sáng hơn lớp nước quá ngưỡng - hãy giảm "
                "'Độ sáng vượt lớp nước tối thiểu'.",
                fatalError=False,
            )
        cage_labels = ",".join(str(c) for c in cage)
        water_labels = ",".join(str(c) for c in water)
        feedback.pushInfo(f"Nhãn lồng bè: {cage_labels or '(rỗng)'}")
        feedback.pushInfo(f"Nhãn mặt nước: {water_labels}")
        feedback.pushInfo(f"Diện tích nhóm lồng bè: {100.0 * cum:.2f} %")

        drv = gdal.GetDriverByName("GTiff")
        dst = drv.Create(
            out_path,
            width,
            height,
            1,
            gdal.GDT_Byte,
            options=["COMPRESS=DEFLATE", "TILED=YES", "BIGTIFF=IF_SAFER"],
        )
        if dst is None:
            src = None
            raise QgsProcessingException("Không tạo được raster phân lớp đầu ra.")
        dst.SetGeoTransform(geotransform)
        dst.SetProjection(src.GetProjection())
        output_band = dst.GetRasterBand(1)
        output_band.SetNoDataValue(0)

        try:
            # Pass 2: classify and write bounded windows; invalid pixels remain NoData=0.
            for yoff in range(0, height, ROW_BLOCK):
                win_height = min(ROW_BLOCK, height - yoff)
                for xoff in range(0, width, COL_BLOCK):
                    if feedback.isCanceled():
                        raise QgsProcessingException("Đã hủy khi đang ghi raster phân lớp.")
                    win_width = min(COL_BLOCK, width - xoff)
                    rgb = _read_rgb_window(src, xoff, yoff, win_width, win_height)
                    valid = _read_valid_window(src, xoff, yoff, win_width, win_height)
                    labels = assign_labels(rgb, centers)
                    labels[~valid] = 0
                    output_band.WriteArray(labels, xoff, yoff)
                    completed += 1
                    feedback.setProgress(
                        45 + int(55 * (completed - block_count) / max(block_count, 1))
                    )
            dst.FlushCache()
        except Exception:
            dst = None
            src = None
            try:
                Path(out_path).unlink(missing_ok=True)
            except OSError:
                pass
            raise
        finally:
            dst = None
            src = None

        return {
            self.OUTPUT: out_path,
            "CAGE_LABELS": cage_labels,
            "WATER_LABELS": water_labels,
            "CAGE_FRACTION": round(float(cum), 4),
        }
