import math

import numpy as np
from qgis.PyQt.QtCore import QVariant
from qgis.core import (
    QgsFeature,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsPointXY,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterDistance,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterNumber,
    QgsWkbTypes,
)

from .base import Spot6Algorithm
from ..core import geometry as geom_core
from ..core.geo_contract import is_projected_metre_crs


class Spot6SplitByAreaAlgorithm(Spot6Algorithm):
    PUBLIC_IN_TOOLBOX = True
    """Tach polygon dinh chum ma khong lam mat dien tich nguon."""

    INPUT = "INPUT"
    PIXEL_SIZE = "PIXEL_SIZE"
    REFERENCE_AREA = "REFERENCE_AREA"
    MIN_PART_RATIO = "MIN_PART_RATIO"
    MAX_PARTS = "MAX_PARTS"
    STRICT_PIXEL_CHECK = "STRICT_PIXEL_CHECK"
    OUTPUT = "OUTPUT"

    SUCCESS = 0

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.INPUT,
                "Polygon lồng bè đầu vào (bước 03 hoặc 04)",
                [QgsProcessing.TypeVectorPolygon],
            )
        )
        self.addParameter(
            QgsProcessingParameterDistance(
                self.PIXEL_SIZE,
                "Kích thước pixel dùng để kiểm tra mất dữ liệu",
                defaultValue=1.5,
                minValue=0.000001,
                parentParameterName=self.INPUT,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.REFERENCE_AREA,
                "Diện tích bè hạng A thủ công (0 = tự học từ input)",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_PART_RATIO,
                "Không chấp nhận mảnh cắt nhỏ hơn A x",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.45,
                minValue=0.15,
                maxValue=0.95,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MAX_PARTS,
                "Số mảnh tối đa được tách từ một polygon",
                type=QgsProcessingParameterNumber.Integer,
                defaultValue=8,
                minValue=2,
                maxValue=24,
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.STRICT_PIXEL_CHECK,
                "Bật kiểm tra bảo toàn pixel/diện tích nghiêm ngặt",
                defaultValue=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT,
                "Polygon sau tách đối tượng",
                QgsProcessing.TypeVectorPolygon,
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, self.INPUT, context)
        if source is None:
            raise QgsProcessingException("Cần lớp polygon đầu vào (kết quả bước 03 hoặc 04).")
        if not is_projected_metre_crs(source.sourceCrs()):
            raise QgsProcessingException(
                "Bước 05 yêu cầu lớp polygon có CRS chiếu theo mét để tính diện tích và kích thước bè."
            )

        pixel_size = self.parameterAsDouble(parameters, self.PIXEL_SIZE, context)
        pixel_area = max(float(pixel_size) * float(pixel_size), 1e-12)
        manual_reference_area = self.parameterAsDouble(
            parameters, self.REFERENCE_AREA, context
        )
        min_part_ratio = self.parameterAsDouble(parameters, self.MIN_PART_RATIO, context)
        max_parts = self.parameterAsInt(parameters, self.MAX_PARTS, context)
        strict_pixel_check = self.parameterAsBool(
            parameters, self.STRICT_PIXEL_CHECK, context
        )

        feedback.pushInfo("Đang học mẫu bè hạng A từ lớp đầu vào...")
        profile = self._measure_reference_profile(
            source=source,
            manual_reference_area=manual_reference_area,
            pixel_area=pixel_area,
        )
        if profile["count"] == 0 and source.featureCount() != 0:
            raise QgsProcessingException("Không tìm thấy polygon hợp lệ để tách.")
        if profile["count"] == 0:
            feedback.pushInfo("Lớp đầu vào rỗng; giữ nguyên schema và xuất lớp polygon rỗng.")
        else:
            feedback.pushInfo(
                "Mẫu A: "
                f"count={profile['ref_count']}, "
                f"area={profile['area']:.3f}, "
                f"length={profile['length']:.3f}, "
                f"width={profile['width']:.3f}, "
                f"ratio={profile['ratio']:.3f}"
            )

        fields = self._output_fields(source.fields())
        sink, dest_id = self.parameterAsSink(
            parameters,
            self.OUTPUT,
            context,
            fields,
            QgsWkbTypes.Polygon,
            source.sourceCrs(),
        )
        if sink is None:
            raise QgsProcessingException("Không tạo được lớp kết quả.")

        total = source.featureCount()
        progress_step = 100.0 / total if total else 0.0
        stats = {
            "input_area": 0.0,
            "output_area": 0.0,
            "split_features": 0,
            "created_parts": 0,
            "rejected": 0,
        }

        for feature_index, feature in enumerate(source.getFeatures()):
            if feedback.isCanceled():
                break

            geometry = feature.geometry()
            if geometry is None or geometry.isEmpty():
                continue
            geometry = self._make_valid(geometry)
            source_parts = self._single_polygon_parts(geometry)
            if not source_parts:
                source_parts = [geometry]

            for part_index, part_geometry in enumerate(source_parts, start=1):
                if part_geometry is None or part_geometry.isEmpty():
                    continue

                metrics = self._geometry_metrics(part_geometry)
                if metrics is None:
                    continue

                stats["input_area"] += metrics["area"]
                reference = self._local_reference_profile(profile, metrics)
                split_parts, split_meta = self._split_geometry_by_reference(
                    geometry=part_geometry,
                    metrics=metrics,
                    reference=reference,
                    pixel_area=pixel_area,
                    min_part_ratio=min_part_ratio,
                    max_parts=max_parts,
                    strict_pixel_check=strict_pixel_check,
                )
                if len(split_parts) < 2:
                    split_parts = [part_geometry]
                    split_meta["note"] = split_meta.get("note", "khong_tach")
                else:
                    stats["split_features"] += 1
                    stats["created_parts"] += len(split_parts)

                if split_meta.get("rejected"):
                    stats["rejected"] += 1

                split_count = len(split_parts)
                for split_index, split_geometry in enumerate(split_parts, start=1):
                    if split_geometry is None or split_geometry.isEmpty():
                        continue
                    stats["output_area"] += split_geometry.area()
                    self._add_output_feature(
                        sink=sink,
                        fields=fields,
                        source_fields=source.fields(),
                        source_feature=feature,
                        geometry=split_geometry,
                        part_index=part_index,
                        split_index=split_index,
                        split_count=split_count,
                        split_meta=split_meta,
                        pixel_area=pixel_area,
                    )

            feedback.setProgress(int((feature_index + 1) * progress_step))

        area_delta = stats["input_area"] - stats["output_area"]
        lost_px_est = area_delta / pixel_area
        feedback.pushInfo(
            "Kiểm tra bảo toàn sau split: "
            f"input_area={stats['input_area']:.3f}, "
            f"output_area={stats['output_area']:.3f}, "
            f"delta_area={area_delta:.6f}, "
            f"delta_px={lost_px_est:.3f}, "
            f"split_features={stats['split_features']}, "
            f"created_parts={stats['created_parts']}, "
            f"rejected={stats['rejected']}"
        )

        if strict_pixel_check and abs(lost_px_est) > 0.25:
            raise QgsProcessingException(
                "Split làm lệch diện tích tương đương hơn 0.25 pixel. "
                "Kết quả bị hủy để tránh mất dữ liệu từ output 4.2."
            )

        return {self.OUTPUT: dest_id}

    def name(self):
        return "split_objects_area"

    def displayName(self):
        return self.tr("05 - Tách đối tượng theo diện tích và hình học bè")

    def shortHelpString(self):
        return self.tr(
            "Dùng sau bước 02 (khung xoay YOLO) hoặc bước 04 (polygon từ raster phân đoạn). "
            "Công cụ tự học mẫu bè hạng A "
            "từ các polygon dài-hẹp, rõ hình chữ nhật, sau đó tách các polygon "
            "dính chùm theo chiều dài/rộng/hướng của mẫu lân cận. Mỗi phép cắt "
            "phải giữ nguyên tổng diện tích theo ngưỡng pixel, nên không bỏ mảnh "
            "nhỏ và không làm mất dữ liệu trước các bước smoothing, bounding, labeling."
        )

    def _measure_reference_profile(self, source, manual_reference_area, pixel_area):
        metrics = []
        for feature in source.getFeatures():
            geometry = feature.geometry()
            if geometry is None or geometry.isEmpty():
                continue
            geometry = self._make_valid(geometry)
            parts = self._single_polygon_parts(geometry)
            if not parts:
                parts = [geometry]
            for part in parts:
                item = self._geometry_metrics(part)
                if item is not None:
                    metrics.append(item)

        if not metrics:
            return self._fallback_profile(pixel_area)

        area_values = np.asarray([item["area"] for item in metrics], dtype=float)
        area_floor = max(
            pixel_area * 20.0,
            float(np.percentile(area_values, 25)) * 0.65,
            float(np.median(area_values)) * 0.22,
        )
        pixel_size = math.sqrt(max(pixel_area, 1e-12))
        min_reference_width = pixel_size * 5.0
        min_reference_length = pixel_size * 12.0
        shape_candidates = [
            item
            for item in metrics
            if item["area"] >= max(area_floor, 1e-9)
            and item["width"] >= min_reference_width
            and item["length"] >= min_reference_length
            and 1.25 <= item["aspect"] <= 12.0
            and item["rectangularity"] >= 0.42
        ]
        if not shape_candidates:
            shape_candidates = metrics

        if manual_reference_area > 0:
            reference_area = float(manual_reference_area)
        else:
            candidate_areas = np.asarray(
                [item["area"] for item in shape_candidates], dtype=float
            )
            reference_area = self._estimate_unit_area(candidate_areas)

        reference_samples = [
            item
            for item in shape_candidates
            if 0.55 * reference_area <= item["area"] <= 1.65 * reference_area
            and item["rectangularity"] >= 0.50
            and 1.35 <= item["aspect"] <= 10.0
        ]
        if len(reference_samples) < 5:
            ranked = sorted(
                shape_candidates,
                key=lambda item: (
                    abs(math.log(max(item["area"], 1e-9) / max(reference_area, 1e-9))),
                    -item["rectangularity"],
                ),
            )
            reference_samples = ranked[: min(max(5, len(ranked)), 25)]

        lengths = np.asarray([item["length"] for item in reference_samples], dtype=float)
        widths = np.asarray([item["width"] for item in reference_samples], dtype=float)
        areas = np.asarray([item["area"] for item in reference_samples], dtype=float)
        angles = np.asarray([item["angle"] for item in reference_samples], dtype=float)

        ref_length = float(np.median(lengths)) if lengths.size else math.sqrt(reference_area)
        ref_width = float(np.median(widths)) if widths.size else math.sqrt(reference_area)
        if ref_length < ref_width:
            ref_length, ref_width = ref_width, ref_length

        return {
            "count": len(metrics),
            "ref_count": len(reference_samples),
            "area": float(np.median(areas)) if areas.size else float(reference_area),
            "length": max(ref_length, math.sqrt(max(reference_area, pixel_area))),
            "width": max(ref_width, math.sqrt(max(reference_area, pixel_area)) * 0.12),
            "ratio": max(ref_length / max(ref_width, 1e-9), 1.0),
            "angle": self._axial_mean_angle(angles) if angles.size else 0.0,
            "samples": reference_samples,
            "all": metrics,
        }

    @staticmethod
    def _estimate_unit_area(area_values):
        positive = np.asarray(area_values[area_values > 0], dtype=float)
        if positive.size == 0:
            return 1.0
        if positive.size < 8:
            return float(np.median(positive))

        floor = max(float(np.percentile(positive, 20)), float(np.median(positive)) * 0.25)
        trimmed_positive = positive[positive >= floor]
        if trimmed_positive.size >= 8:
            positive = trimmed_positive

        sorted_area = np.sort(positive)
        window = max(5, int(round(sorted_area.size * 0.18)))
        best_score = None
        best_value = float(np.percentile(sorted_area, 35))
        for start in range(0, sorted_area.size - window + 1):
            chunk = sorted_area[start : start + window]
            median = float(np.median(chunk))
            if median <= 0:
                continue
            spread = float(np.percentile(chunk, 75) - np.percentile(chunk, 25)) / median
            low_bias = start / float(max(sorted_area.size - 1, 1))
            score = spread + 0.18 * low_bias
            if best_score is None or score < best_score:
                best_score = score
                best_value = median
        return max(best_value, 1e-9)

    @staticmethod
    def _fallback_profile(pixel_area):
        side = math.sqrt(max(pixel_area, 1e-9))
        return {
            "count": 0,
            "ref_count": 0,
            "area": pixel_area,
            "length": side,
            "width": side,
            "ratio": 1.0,
            "angle": 0.0,
            "samples": [],
            "all": [],
        }

    def _local_reference_profile(self, profile, metrics):
        samples = profile.get("samples") or []
        if not samples:
            return dict(profile)

        center = metrics["center_xy"]
        base_radius = max(profile["length"] * 8.0, math.sqrt(profile["area"]) * 12.0)
        ranked = []
        for sample in samples:
            distance = math.hypot(
                sample["center_xy"][0] - center[0],
                sample["center_xy"][1] - center[1],
            )
            angle_diff = self._axial_angle_diff(sample["angle"], metrics["angle"])
            ranked.append((distance, angle_diff, sample))

        local = [item for dist, diff, item in ranked if dist <= base_radius and diff <= 42.0]
        if len(local) < 3:
            ranked.sort(key=lambda item: (item[0], item[1]))
            local = [item[2] for item in ranked[: min(8, len(ranked))]]
        if len(local) < 2:
            return dict(profile)

        lengths = np.asarray([item["length"] for item in local], dtype=float)
        widths = np.asarray([item["width"] for item in local], dtype=float)
        areas = np.asarray([item["area"] for item in local], dtype=float)
        angles = np.asarray([item["angle"] for item in local], dtype=float)
        length = float(np.median(lengths))
        width = float(np.median(widths))
        if length < width:
            length, width = width, length
        reference = dict(profile)
        reference.update(
            {
                "area": float(np.median(areas)),
                "length": max(length, 1e-9),
                "width": max(width, 1e-9),
                "ratio": max(length / max(width, 1e-9), 1.0),
                "angle": self._axial_mean_angle(angles),
                "ref_count": len(local),
            }
        )
        return reference

    def _split_geometry_by_reference(
        self,
        geometry,
        metrics,
        reference,
        pixel_area,
        min_part_ratio,
        max_parts,
        strict_pixel_check,
    ):
        plan = self._choose_split_plan(
            geometry=geometry,
            metrics=metrics,
            reference=reference,
            min_part_ratio=min_part_ratio,
            max_parts=max_parts,
        )
        meta = {
            "note": "khong_tach",
            "axis": "none",
            "target": 1,
            "area_ratio": plan["area_ratio"],
            "length_ratio": plan["length_ratio"],
            "width_ratio": plan["width_ratio"],
            "ref_area": reference["area"],
            "ref_length": reference["length"],
            "ref_width": reference["width"],
            "ref_ratio": reference["ratio"],
            "ref_angle": reference["angle"],
            "area_delta": 0.0,
            "lost_px_est": 0.0,
            "rejected": 0,
        }
        if plan["target"] < 2:
            meta["note"] = plan["note"]
            return [geometry], meta

        split_parts = self._apply_split_plan(
            geometry=geometry,
            plan=plan,
            reference=reference,
            pixel_area=pixel_area,
            min_part_ratio=min_part_ratio,
            strict_pixel_check=strict_pixel_check,
        )
        if len(split_parts) < 2:
            meta["note"] = "giu_nguyen_cat_khong_dat"
            meta["axis"] = plan["axis"]
            meta["target"] = plan["target"]
            meta["rejected"] = 1
            return [geometry], meta

        output_area = sum(part.area() for part in split_parts)
        area_delta = geometry.area() - output_area
        meta.update(
            {
                "note": "tach_theo_mau_A",
                "axis": plan["axis"],
                "target": plan["target"],
                "area_delta": area_delta,
                "lost_px_est": area_delta / max(pixel_area, 1e-12),
            }
        )
        return split_parts, meta

    def _choose_split_plan(self, geometry, metrics, reference, min_part_ratio, max_parts):
        major_axis, minor_axis = self._axes_from_angle(reference["angle"])
        projected = self._projected_bounds(geometry, major_axis, minor_axis)
        ref_area = max(reference["area"], 1e-9)
        ref_length = max(reference["length"], 1e-9)
        ref_width = max(reference["width"], 1e-9)

        area_ratio = metrics["area"] / ref_area
        length_ratio = projected["length"] / ref_length
        width_ratio = projected["width"] / ref_width
        base = {
            "target": 1,
            "length_count": 1,
            "width_count": 1,
            "axis": "none",
            "score": 0.0,
            "note": "khong_du_lon_de_tach",
            "area_ratio": area_ratio,
            "length_ratio": length_ratio,
            "width_ratio": width_ratio,
            "bounds": projected,
            "major_axis": major_axis,
            "minor_axis": minor_axis,
        }

        single_like = (
            area_ratio <= 1.55
            and length_ratio <= 1.45
            and width_ratio <= 1.45
            and metrics["rectangularity"] >= 0.48
            and metrics["aspect"] >= 1.20
        )
        if single_like:
            base["note"] = "giu_mau_A_don"
            return base

        max_by_area = int(math.floor(area_ratio / max(min_part_ratio, 1e-6)))
        max_by_area = max(1, min(int(max_parts), max_by_area))
        if max_by_area < 2:
            base["note"] = "khong_tach_vi_manh_nho"
            return base

        best = None
        for length_count in range(1, max_by_area + 1):
            for width_count in range(1, max_by_area + 1):
                target = length_count * width_count
                if target < 2 or target > max_by_area:
                    continue
                if length_count > 1 and length_ratio < max(1.32, length_count * 0.70):
                    continue
                if width_count > 1 and width_ratio < max(1.28, width_count * 0.68):
                    continue

                per_part_area_ratio = area_ratio / float(target)
                if per_part_area_ratio < min_part_ratio:
                    continue

                area_score = abs(math.log(max(per_part_area_ratio, 1e-6)))
                length_score = abs(math.log(max(length_ratio / length_count, 1e-6)))
                width_score = abs(math.log(max(width_ratio / width_count, 1e-6)))
                shape_penalty = 0.0
                if length_count > 1 and width_count > 1:
                    shape_penalty += 0.08
                if per_part_area_ratio < 0.72:
                    shape_penalty += (0.72 - per_part_area_ratio) * 0.35
                if target > max(2, int(round(area_ratio)) + 2):
                    shape_penalty += 0.18

                score = (
                    0.44 * area_score
                    + 0.25 * length_score
                    + 0.25 * width_score
                    + shape_penalty
                    + 0.012 * target
                )
                if best is None or score < best["score"]:
                    if length_count > 1 and width_count > 1:
                        axis = "grid"
                    elif width_count > 1:
                        axis = "width"
                    else:
                        axis = "length"
                    best = {
                        **base,
                        "target": target,
                        "length_count": length_count,
                        "width_count": width_count,
                        "axis": axis,
                        "score": score,
                        "note": "can_tach",
                    }

        if best is None:
            base["note"] = "khong_tim_duoc_ke_hoach_cat"
            return base

        if best["score"] > 0.58 and area_ratio < 2.35:
            base["note"] = "hinh_hoc_chua_du_tin_cay"
            return base
        return best

    def _apply_split_plan(
        self,
        geometry,
        plan,
        reference,
        pixel_area,
        min_part_ratio,
        strict_pixel_check,
    ):
        pieces = [geometry]
        if plan["width_count"] > 1:
            pieces = self._apply_axis_splits(
                pieces=pieces,
                original_geometry=geometry,
                plan=plan,
                split_axis="width",
                count=plan["width_count"],
                reference=reference,
                pixel_area=pixel_area,
            )
        if pieces and plan["length_count"] > 1:
            pieces = self._apply_axis_splits(
                pieces=pieces,
                original_geometry=geometry,
                plan=plan,
                split_axis="length",
                count=plan["length_count"],
                reference=reference,
                pixel_area=pixel_area,
            )

        return self._validate_split_result(
            original_geometry=geometry,
            pieces=pieces,
            target=plan["target"],
            reference=reference,
            pixel_area=pixel_area,
            min_part_ratio=min_part_ratio,
            strict_pixel_check=strict_pixel_check,
        )

    def _apply_axis_splits(
        self,
        pieces,
        original_geometry,
        plan,
        split_axis,
        count,
        reference,
        pixel_area,
    ):
        if count <= 1:
            return pieces

        major_axis = plan["major_axis"]
        minor_axis = plan["minor_axis"]
        bounds = plan["bounds"]
        if split_axis == "width":
            normal_axis = minor_axis
            direction_axis = major_axis
            normal_bounds = (bounds["v_min"], bounds["v_max"])
            direction_bounds = (bounds["u_min"], bounds["u_max"])
            ref_spacing = reference["width"]
        else:
            normal_axis = major_axis
            direction_axis = minor_axis
            normal_bounds = (bounds["u_min"], bounds["u_max"])
            direction_bounds = (bounds["v_min"], bounds["v_max"])
            ref_spacing = reference["length"]

        offsets = []
        n_min, n_max = normal_bounds
        span = max(n_max - n_min, 1e-9)
        for cut_index in range(1, int(count)):
            expected = n_min + span * cut_index / float(count)
            offset = self._best_cut_offset(
                geometry=original_geometry,
                normal_axis=normal_axis,
                direction_axis=direction_axis,
                normal_bounds=normal_bounds,
                direction_bounds=direction_bounds,
                expected_offset=expected,
                expected_fraction=cut_index / float(count),
                ref_spacing=ref_spacing,
                pixel_area=pixel_area,
            )
            offsets.append(offset)

        for offset in sorted(offsets):
            line = self._cut_line_at_projection(
                normal_axis=normal_axis,
                direction_axis=direction_axis,
                normal_offset=offset,
                direction_bounds=direction_bounds,
                extra_length=max(reference["length"], reference["width"]) * 3.0,
            )
            next_pieces = []
            changed = False
            for piece in pieces:
                result = self._split_geometry_with_line(piece, line)
                if result is None or len(result) <= 1:
                    next_pieces.append(piece)
                    continue
                next_pieces.extend(result)
                changed = True
            pieces = next_pieces
            if not changed:
                return []

        return pieces

    def _best_cut_offset(
        self,
        geometry,
        normal_axis,
        direction_axis,
        normal_bounds,
        direction_bounds,
        expected_offset,
        expected_fraction,
        ref_spacing,
        pixel_area,
    ):
        n_min, n_max = normal_bounds
        span = max(n_max - n_min, 1e-9)
        pixel_size = math.sqrt(max(pixel_area, 1e-12))
        radius = min(max(ref_spacing * 0.35, pixel_size * 2.0), span * 0.28)
        step = max(pixel_size, ref_spacing * 0.08)
        steps = max(1, int(math.ceil(radius / step)))
        candidates = [expected_offset]
        for idx in range(1, steps + 1):
            delta = idx * step
            candidates.append(expected_offset - delta)
            candidates.append(expected_offset + delta)

        best_offset = expected_offset
        best_score = None
        base_area = max(geometry.area(), pixel_area)
        dir_span = max(direction_bounds[1] - direction_bounds[0], pixel_size)
        for offset in candidates:
            if offset <= n_min + pixel_size * 0.5 or offset >= n_max - pixel_size * 0.5:
                continue
            line = self._cut_line_at_projection(
                normal_axis=normal_axis,
                direction_axis=direction_axis,
                normal_offset=offset,
                direction_bounds=direction_bounds,
                extra_length=dir_span * 0.5,
            )
            result = self._split_geometry_with_line(geometry, line)
            if result is None or len(result) < 2:
                continue

            lower_area = 0.0
            min_piece_area = None
            for piece in result:
                area = max(piece.area(), 0.0)
                min_piece_area = area if min_piece_area is None else min(min_piece_area, area)
                centroid = piece.centroid().asPoint()
                projection = centroid.x() * normal_axis[0] + centroid.y() * normal_axis[1]
                if projection < offset:
                    lower_area += area

            if min_piece_area is None or min_piece_area < pixel_area * 1.5:
                continue

            line_length = self._intersection_line_length(geometry, line)
            balance_score = abs(lower_area / base_area - expected_fraction)
            cut_score = min(line_length / dir_span, 2.0)
            distance_score = abs(offset - expected_offset) / max(radius, pixel_size)
            score = 0.58 * balance_score + 0.27 * cut_score + 0.15 * distance_score
            if best_score is None or score < best_score:
                best_score = score
                best_offset = offset

        return best_offset

    @staticmethod
    def _cut_line_at_projection(
        normal_axis,
        direction_axis,
        normal_offset,
        direction_bounds,
        extra_length,
    ):
        d_min, d_max = direction_bounds
        d_center = (d_min + d_max) * 0.5
        half_length = (d_max - d_min) * 0.5 + max(extra_length, 1.0)
        center_x = normal_axis[0] * normal_offset + direction_axis[0] * d_center
        center_y = normal_axis[1] * normal_offset + direction_axis[1] * d_center
        return [
            QgsPointXY(
                center_x - direction_axis[0] * half_length,
                center_y - direction_axis[1] * half_length,
            ),
            QgsPointXY(
                center_x + direction_axis[0] * half_length,
                center_y + direction_axis[1] * half_length,
            ),
        ]

    def _validate_split_result(
        self,
        original_geometry,
        pieces,
        target,
        reference,
        pixel_area,
        min_part_ratio,
        strict_pixel_check,
    ):
        if not pieces:
            return []

        clean_parts = []
        for piece in pieces:
            for part in self._single_polygon_parts(self._make_valid(piece)):
                if part.area() > max(pixel_area * 0.25, 1e-12):
                    clean_parts.append(part)

        if len(clean_parts) < 2:
            return []
        if len(clean_parts) > max(int(target) + 2, int(target) * 2):
            return []

        base_area = original_geometry.area()
        split_area = sum(part.area() for part in clean_parts)
        area_delta = base_area - split_area
        tolerance = max(base_area * 1e-7, pixel_area * (0.05 if strict_pixel_check else 0.50))
        if abs(area_delta) > tolerance:
            return []

        min_part_area = max(reference["area"] * float(min_part_ratio), pixel_area * 2.0)
        smallest = min(part.area() for part in clean_parts)
        if smallest < min_part_area:
            return []

        max_reasonable_parts = max(2, int(math.floor(base_area / min_part_area)))
        if len(clean_parts) > max_reasonable_parts:
            return []

        return clean_parts

    def _split_geometry_with_line(self, geometry, line):
        split_geometry = QgsGeometry(geometry)
        try:
            result = split_geometry.splitGeometry(line, False)
        except TypeError:
            result = split_geometry.splitGeometry(line, False, False)

        if isinstance(result, tuple):
            code = result[0]
            new_geometries = result[1] if len(result) > 1 else []
        else:
            code = result
            new_geometries = []

        if code != self.SUCCESS or not new_geometries:
            return None

        pieces = [split_geometry]
        for new_geometry in new_geometries:
            pieces.append(QgsGeometry(new_geometry))
        return pieces

    @staticmethod
    def _intersection_line_length(geometry, line):
        try:
            line_geometry = QgsGeometry.fromPolylineXY(line)
            intersection = geometry.intersection(line_geometry)
            if intersection is None or intersection.isEmpty():
                return 0.0
            return float(intersection.length())
        except Exception:
            return 0.0

    def _geometry_metrics(self, geometry):
        if geometry is None or geometry.isEmpty():
            return None
        geometry = self._make_valid(geometry)
        area = float(geometry.area())
        perimeter = float(geometry.length())
        if area <= 0 or perimeter <= 0:
            return None

        box = self._oriented_box(geometry)
        if box is None:
            return None

        length = max(float(box["length"]), 1e-9)
        width = max(float(box["width"]), 1e-9)
        if length < width:
            length, width = width, length
        bbox_area = max(length * width, 1e-9)
        centroid = geometry.centroid().asPoint()
        angle = math.degrees(math.atan2(box["axis_x"][1], box["axis_x"][0]))
        return {
            "geometry": geometry,
            "area": area,
            "perimeter": perimeter,
            "length": length,
            "width": width,
            "aspect": length / max(width, 1e-9),
            "rectangularity": min(area / bbox_area, 1.0),
            "compactness": 4.0 * math.pi * area / max(perimeter * perimeter, 1e-9),
            "angle": angle,
            "center": box["center"],
            "center_xy": (float(centroid.x()), float(centroid.y())),
        }

    def _oriented_box(self, geometry):
        try:
            result = geometry.orientedMinimumBoundingBox()
        except Exception:
            result = None

        if result is not None:
            box_geometry = result[0] if isinstance(result, tuple) else result
            if box_geometry is not None and not box_geometry.isEmpty():
                points = self._polygon_outer_points(box_geometry)
                measured = self._measure_rectangle(points)
                if measured is not None:
                    center = box_geometry.centroid().asPoint()
                    return {
                        "center": QgsPointXY(center.x(), center.y()),
                        "length": measured["length"],
                        "width": measured["width"],
                        "axis_x": measured["axis_x"],
                        "axis_y": measured["axis_y"],
                    }

        return self._pca_box(geometry)

    def _pca_box(self, geometry):
        points = self._geometry_vertices(geometry)
        if not points:
            centroid = geometry.centroid().asPoint()
            return {
                "center": QgsPointXY(centroid.x(), centroid.y()),
                "length": 1e-9,
                "width": 1e-9,
                "axis_x": (1.0, 0.0),
                "axis_y": (0.0, 1.0),
            }

        center_x = sum(point.x() for point in points) / float(len(points))
        center_y = sum(point.y() for point in points) / float(len(points))
        cov_xx = 0.0
        cov_xy = 0.0
        cov_yy = 0.0
        for point in points:
            dx = point.x() - center_x
            dy = point.y() - center_y
            cov_xx += dx * dx
            cov_xy += dx * dy
            cov_yy += dy * dy

        angle = 0.5 * math.atan2(2.0 * cov_xy, cov_xx - cov_yy)
        axis_x = (math.cos(angle), math.sin(angle))
        axis_y = (-math.sin(angle), math.cos(angle))
        values_x = []
        values_y = []
        for point in points:
            dx = point.x() - center_x
            dy = point.y() - center_y
            values_x.append(dx * axis_x[0] + dy * axis_x[1])
            values_y.append(dx * axis_y[0] + dy * axis_y[1])

        min_x = min(values_x)
        max_x = max(values_x)
        min_y = min(values_y)
        max_y = max(values_y)
        center_major = (min_x + max_x) * 0.5
        center_minor = (min_y + max_y) * 0.5
        frame_center = QgsPointXY(
            center_x + center_major * axis_x[0] + center_minor * axis_y[0],
            center_y + center_major * axis_x[1] + center_minor * axis_y[1],
        )
        return {
            "center": frame_center,
            "length": max(max_x - min_x, 1e-9),
            "width": max(max_y - min_y, 1e-9),
            "axis_x": axis_x,
            "axis_y": axis_y,
        }

    def _projected_bounds(self, geometry, major_axis, minor_axis):
        points = self._geometry_vertices(geometry)
        if not points:
            centroid = geometry.centroid().asPoint()
            u = centroid.x() * major_axis[0] + centroid.y() * major_axis[1]
            v = centroid.x() * minor_axis[0] + centroid.y() * minor_axis[1]
            return {
                "u_min": u,
                "u_max": u,
                "v_min": v,
                "v_max": v,
                "length": 1e-9,
                "width": 1e-9,
            }

        u_values = []
        v_values = []
        for point in points:
            u_values.append(point.x() * major_axis[0] + point.y() * major_axis[1])
            v_values.append(point.x() * minor_axis[0] + point.y() * minor_axis[1])
        u_min = min(u_values)
        u_max = max(u_values)
        v_min = min(v_values)
        v_max = max(v_values)
        return {
            "u_min": u_min,
            "u_max": u_max,
            "v_min": v_min,
            "v_max": v_max,
            "length": max(u_max - u_min, 1e-9),
            "width": max(v_max - v_min, 1e-9),
        }

    @staticmethod
    def _measure_rectangle(points):
        if not points:
            return None
        unique = (
            points[:-1]
            if Spot6SplitByAreaAlgorithm._same_point(points[0], points[-1])
            else points
        )
        if len(unique) < 4:
            return None

        edges = []
        for index, start in enumerate(unique[:4]):
            end = unique[(index + 1) % 4]
            length = Spot6SplitByAreaAlgorithm._distance(start, end)
            if length <= 1e-12:
                continue
            axis = ((end.x() - start.x()) / length, (end.y() - start.y()) / length)
            edges.append((length, axis))
        if len(edges) < 2:
            return None

        longest_index = max(range(len(edges)), key=lambda idx: edges[idx][0])
        length, axis_x = edges[longest_index]
        width, axis_y = edges[(longest_index + 1) % len(edges)]
        return {
            "length": max(length, 1e-9),
            "width": max(width, 1e-9),
            "axis_x": axis_x,
            "axis_y": axis_y,
        }

    @staticmethod
    def _axes_from_angle(angle):
        radians = math.radians(float(angle))
        major_axis = (math.cos(radians), math.sin(radians))
        minor_axis = (-math.sin(radians), math.cos(radians))
        return major_axis, minor_axis

    @staticmethod
    def _axial_mean_angle(angles):
        if len(angles) == 0:
            return 0.0
        radians = np.radians(np.asarray(angles, dtype=float) * 2.0)
        sin_mean = float(np.mean(np.sin(radians)))
        cos_mean = float(np.mean(np.cos(radians)))
        return math.degrees(math.atan2(sin_mean, cos_mean)) / 2.0

    # Hinh hoc dung chung voi alg07: xem core/geometry.py (mot ban duy nhat)
    _axial_angle_diff = staticmethod(geom_core.axial_angle_difference)
    _make_valid = staticmethod(geom_core.make_valid)
    _single_polygon_parts = staticmethod(geom_core.single_polygon_parts)
    _geometry_vertices = staticmethod(geom_core.geometry_vertices)
    _polygon_outer_points = staticmethod(geom_core.polygon_outer_points)
    _distance = staticmethod(geom_core.distance)
    _same_point = staticmethod(geom_core.same_point)

    @staticmethod
    def _output_fields(source_fields):
        fields = QgsFields()
        for field in source_fields:
            if field.name().lower() != "fid":
                fields.append(field)

        for name, variant, length in (
            ("__split_orig_fid", QVariant.LongLong, 0),
            ("__split_part_id", QVariant.Int, 0),
            ("__split_id", QVariant.Int, 0),
            ("__split_count", QVariant.Int, 0),
            ("__split_target", QVariant.Int, 0),
            ("__split_axis", QVariant.String, 16),
            ("__split_note", QVariant.String, 48),
            ("__ref_area", QVariant.Double, 0),
            ("__ref_len_m", QVariant.Double, 0),
            ("__ref_w_m", QVariant.Double, 0),
            ("__ref_ratio", QVariant.Double, 0),
            ("__ref_angle", QVariant.Double, 0),
            ("__area_ratio", QVariant.Double, 0),
            ("__len_ratio", QVariant.Double, 0),
            ("__wid_ratio", QVariant.Double, 0),
            ("__area_delta", QVariant.Double, 0),
            ("__lost_px", QVariant.Double, 0),
        ):
            if variant == QVariant.String:
                fields.append(QgsField(name, variant, "", length))
            else:
                fields.append(QgsField(name, variant))
        return fields

    @staticmethod
    def _add_output_feature(
        sink,
        fields,
        source_fields,
        source_feature,
        geometry,
        part_index,
        split_index,
        split_count,
        split_meta,
        pixel_area,
    ):
        output_feature = QgsFeature(fields)
        output_feature.setId(QgsFeature().id())
        output_feature.setGeometry(geometry)

        for field in source_fields:
            if field.name().lower() == "fid":
                continue
            output_feature[field.name()] = source_feature[field.name()]

        output_feature["__split_orig_fid"] = int(source_feature.id())
        output_feature["__split_part_id"] = int(part_index)
        output_feature["__split_id"] = int(split_index)
        output_feature["__split_count"] = int(split_count)
        output_feature["__split_target"] = int(split_meta.get("target", split_count))
        output_feature["__split_axis"] = split_meta.get("axis", "none")
        output_feature["__split_note"] = split_meta.get("note", "")
        output_feature["__ref_area"] = round(float(split_meta.get("ref_area", 0.0)), 6)
        output_feature["__ref_len_m"] = round(float(split_meta.get("ref_length", 0.0)), 6)
        output_feature["__ref_w_m"] = round(float(split_meta.get("ref_width", 0.0)), 6)
        output_feature["__ref_ratio"] = round(float(split_meta.get("ref_ratio", 0.0)), 6)
        output_feature["__ref_angle"] = round(float(split_meta.get("ref_angle", 0.0)), 6)
        output_feature["__area_ratio"] = round(float(split_meta.get("area_ratio", 0.0)), 6)
        output_feature["__len_ratio"] = round(float(split_meta.get("length_ratio", 0.0)), 6)
        output_feature["__wid_ratio"] = round(float(split_meta.get("width_ratio", 0.0)), 6)
        area_delta = float(split_meta.get("area_delta", 0.0))
        output_feature["__area_delta"] = round(area_delta, 9)
        output_feature["__lost_px"] = round(area_delta / max(pixel_area, 1e-12), 6)
        sink.addFeature(output_feature)
