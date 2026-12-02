import math
import re

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import (
    QgsFeature,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsProcessing,
    QgsProcessingException,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterNumber,
    QgsProcessingParameterRasterLayer,
    QgsProcessingParameterString,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QVariant
from scipy import ndimage as ndi

from ..core.raster_contract import (
    SegmentedRasterContractError,
    validate_segmented_label_raster,
)
from .base import Spot6Algorithm


class Spot6RasterToVectorAlgorithm(Spot6Algorithm):
    PUBLIC_IN_TOOLBOX = True

    INPUT = "INPUT"
    CAGE_LABELS = "CAGE_LABELS"
    WATER_LABELS = "WATER_LABELS"
    STATUS_LABELS = "STATUS_LABELS"
    MIN_COMPONENT_PIXELS = "MIN_COMPONENT_PIXELS"
    FUSION_DISTANCE = "FUSION_DISTANCE"
    MAX_HOLE_AREA = "MAX_HOLE_AREA"
    MIN_OBJECT_AREA = "MIN_OBJECT_AREA"
    MIN_RECTANGULARITY = "MIN_RECTANGULARITY"
    MIN_COMPACTNESS = "MIN_COMPACTNESS"
    MIN_CAGE_RATIO = "MIN_CAGE_RATIO"
    MIN_THICKNESS = "MIN_THICKNESS"
    EMPTY_WATER_RATIO = "EMPTY_WATER_RATIO"
    OCCUPIED_RATIO = "OCCUPIED_RATIO"
    DENSITY_RADIUS = "DENSITY_RADIUS"
    MIN_SCORE = "MIN_SCORE"
    OUTPUT = "OUTPUT"

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterRasterLayer(self.INPUT, "Input segmented raster")
        )
        self.addParameter(
            QgsProcessingParameterString(
                self.CAGE_LABELS,
                "Cage labels (comma separated, e.g. 3,4)",
                defaultValue="2,4,7,11,15",
            )
        )
        self.addParameter(
            QgsProcessingParameterString(
                self.WATER_LABELS,
                "Water labels used to estimate empty cages",
                defaultValue="1,3,6,8,10",
            )
        )
        self.addParameter(
            QgsProcessingParameterString(
                self.STATUS_LABELS,
                "Inner-water / occupied labels used for status hint (leave empty to auto-detect)",
                defaultValue="",
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_COMPONENT_PIXELS,
                "Minimum raw cage fragment size (pixels, 0 = auto)",
                type=QgsProcessingParameterNumber.Integer,
                defaultValue=0,
                minValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.FUSION_DISTANCE,
                "Fusion distance to bridge fragmented frames (map units, 0 = auto)",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MAX_HOLE_AREA,
                "Maximum inner-hole area to fill (map units^2, 0 = auto)",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_OBJECT_AREA,
                "Minimum fused object area (map units^2, 0 = auto)",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_RECTANGULARITY,
                "Minimum rectangularity (0 = auto)",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.0,
                minValue=0.0,
                maxValue=1.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_COMPACTNESS,
                "Minimum compactness (0 = auto)",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.0,
                minValue=0.0,
                maxValue=1.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_CAGE_RATIO,
                "Minimum cage-material ratio inside fused hull (0 = auto)",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.0,
                minValue=0.0,
                maxValue=1.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_THICKNESS,
                "Minimum effective thickness (map units, 0 = auto)",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.EMPTY_WATER_RATIO,
                "Water ratio threshold for empty-cage hint (0 = auto)",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.0,
                minValue=0.0,
                maxValue=1.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.OCCUPIED_RATIO,
                "Status-label ratio threshold for occupied-cage hint (0 = auto)",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.0,
                minValue=0.0,
                maxValue=1.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.DENSITY_RADIUS,
                "Neighborhood radius used for cage density (map units, 0 = auto)",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_SCORE,
                "Minimum confidence score (0 = auto)",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.0,
                minValue=0.0,
                maxValue=1.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT,
                "Detected cage polygons",
                QgsProcessing.TypeVectorPolygon,
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        raster_layer = self.parameterAsRasterLayer(parameters, self.INPUT, context)
        if raster_layer is None:
            raise QgsProcessingException("Input raster layer is required.")

        source_path = raster_layer.source().split("|")[0]
        dataset = gdal.Open(source_path, gdal.GA_ReadOnly)
        if dataset is None:
            raise QgsProcessingException(
                "Could not open the raster source with GDAL. Use a local raster path."
            )

        spatial_ref = dataset.GetSpatialRef()
        try:
            linear_units_to_metre = float(spatial_ref.GetLinearUnits()) if spatial_ref else 0.0
        except (TypeError, ValueError):
            linear_units_to_metre = 0.0
        if (
            spatial_ref is None
            or not spatial_ref.IsProjected()
            or abs(linear_units_to_metre - 1.0) > 1e-6
        ):
            dataset = None
            raise QgsProcessingException(
                "Bước 04 yêu cầu raster có CRS chiếu và đơn vị mét. "
                "Hãy chuyển raster sang CRS mét trước khi polygon hóa."
            )
        geotransform = dataset.GetGeoTransform(can_return_null=True)
        if geotransform is None:
            dataset = None
            raise QgsProcessingException(
                "Raster không có GeoTransform địa lý; hãy georeference ảnh trước khi polygon hóa."
            )

        band_count = int(getattr(dataset, "RasterCount", 0) or 0)
        band = dataset.GetRasterBand(1) if band_count == 1 else None
        data_type_name = gdal.GetDataTypeName(band.DataType) if band is not None else ""
        try:
            validate_segmented_label_raster(
                raster_count=band_count,
                data_type_name=data_type_name,
            )
        except SegmentedRasterContractError as exc:
            raise QgsProcessingException(str(exc)) from exc

        assert band is not None
        labels = band.ReadAsArray()
        if labels is None:
            raise QgsProcessingException("Could not read the raster band into memory.")

        projection = dataset.GetProjection()
        nodata = band.GetNoDataValue()

        pixel_width = self._axis_pixel_size(geotransform[1], geotransform[2])
        pixel_height = self._axis_pixel_size(geotransform[4], geotransform[5])
        pixel_area = abs(geotransform[1] * geotransform[5] - geotransform[2] * geotransform[4])
        if pixel_area <= 0:
            pixel_area = pixel_width * pixel_height

        cage_labels = self._parse_labels(
            self.parameterAsString(parameters, self.CAGE_LABELS, context)
        )
        water_labels = self._parse_labels(
            self.parameterAsString(parameters, self.WATER_LABELS, context)
        )
        status_labels = self._parse_labels(
            self.parameterAsString(parameters, self.STATUS_LABELS, context)
        )
        if not cage_labels:
            raise QgsProcessingException("At least one cage label must be provided.")
        if not water_labels:
            raise QgsProcessingException("At least one water label must be provided.")

        min_component_pixels = self.parameterAsInt(
            parameters, self.MIN_COMPONENT_PIXELS, context
        )
        fusion_distance = self.parameterAsDouble(parameters, self.FUSION_DISTANCE, context)
        max_hole_area = self.parameterAsDouble(parameters, self.MAX_HOLE_AREA, context)
        min_object_area = self.parameterAsDouble(parameters, self.MIN_OBJECT_AREA, context)
        min_rectangularity = self.parameterAsDouble(
            parameters, self.MIN_RECTANGULARITY, context
        )
        min_compactness = self.parameterAsDouble(
            parameters, self.MIN_COMPACTNESS, context
        )
        min_cage_ratio = self.parameterAsDouble(parameters, self.MIN_CAGE_RATIO, context)
        min_thickness = self.parameterAsDouble(parameters, self.MIN_THICKNESS, context)
        empty_water_ratio = self.parameterAsDouble(
            parameters, self.EMPTY_WATER_RATIO, context
        )
        occupied_ratio = self.parameterAsDouble(parameters, self.OCCUPIED_RATIO, context)
        density_radius = self.parameterAsDouble(parameters, self.DENSITY_RADIUS, context)
        min_score = self.parameterAsDouble(parameters, self.MIN_SCORE, context)

        feedback.pushInfo("Building multi-class cage mask...")
        valid_mask = np.ones(labels.shape, dtype=bool)
        if nodata is not None:
            valid_mask &= labels != nodata

        auto_settings = None
        if (
            min_component_pixels <= 0
            or fusion_distance <= 0
            or max_hole_area <= 0
            or min_object_area <= 0
            or min_rectangularity <= 0
            or min_compactness <= 0
            or min_cage_ratio <= 0
            or min_thickness <= 0
            or empty_water_ratio <= 0
            or occupied_ratio <= 0
            or density_radius <= 0
            or min_score <= 0
            or not status_labels
        ):
            auto_settings = self._auto_calibrate_parameters(
                source_labels=labels,
                valid_mask=valid_mask,
                cage_labels=cage_labels,
                water_labels=water_labels,
                pixel_width=pixel_width,
                pixel_height=pixel_height,
                pixel_area=pixel_area,
                geotransform=geotransform,
                requested={
                    "min_component_pixels": min_component_pixels,
                    "fusion_distance": fusion_distance,
                    "max_hole_area": max_hole_area,
                    "min_object_area": min_object_area,
                    "min_rectangularity": min_rectangularity,
                    "min_compactness": min_compactness,
                    "min_cage_ratio": min_cage_ratio,
                    "min_thickness": min_thickness,
                    "empty_water_ratio": empty_water_ratio,
                    "occupied_ratio": occupied_ratio,
                    "density_radius": density_radius,
                    "min_score": min_score,
                },
                feedback=feedback,
            )
            min_component_pixels = int(
                auto_settings["min_component_pixels"]
                if min_component_pixels <= 0
                else min_component_pixels
            )
            fusion_distance = (
                auto_settings["fusion_distance"]
                if fusion_distance <= 0
                else fusion_distance
            )
            max_hole_area = (
                auto_settings["max_hole_area"]
                if max_hole_area <= 0
                else max_hole_area
            )
            min_object_area = (
                auto_settings["min_object_area"]
                if min_object_area <= 0
                else min_object_area
            )
            min_rectangularity = (
                auto_settings["min_rectangularity"]
                if min_rectangularity <= 0
                else min_rectangularity
            )
            min_compactness = (
                auto_settings["min_compactness"]
                if min_compactness <= 0
                else min_compactness
            )
            min_cage_ratio = (
                auto_settings["min_cage_ratio"]
                if min_cage_ratio <= 0
                else min_cage_ratio
            )
            min_thickness = (
                auto_settings["min_thickness"]
                if min_thickness <= 0
                else min_thickness
            )
            empty_water_ratio = (
                auto_settings["empty_water_ratio"]
                if empty_water_ratio <= 0
                else empty_water_ratio
            )
            occupied_ratio = (
                auto_settings["occupied_ratio"]
                if occupied_ratio <= 0
                else occupied_ratio
            )
            density_radius = (
                auto_settings["density_radius"]
                if density_radius <= 0
                else density_radius
            )
            min_score = auto_settings["min_score"] if min_score <= 0 else min_score
            if not status_labels:
                status_labels = auto_settings["status_labels"]

        feedback.pushInfo(
            "Auto/active parameters: "
            f"fusion={fusion_distance:.2f}, min_area={min_object_area:.2f}, "
            f"min_thickness={min_thickness:.2f}, min_rect={min_rectangularity:.2f}, "
            f"min_compact={min_compactness:.2f}, min_ratio={min_cage_ratio:.2f}, "
            f"density_radius={density_radius:.2f}, min_score={min_score:.2f}"
        )
        if status_labels:
            feedback.pushInfo(
                "Active status labels: " + ",".join(str(value) for value in status_labels)
            )

        cage_mask = self._build_class_mask(labels, cage_labels, valid_mask)
        cage_mask = self._suppress_isolated_noise(
            cage_mask, pixel_width, pixel_height, fusion_distance
        )
        cage_mask = self._remove_small_components(cage_mask, min_component_pixels)

        if not cage_mask.any():
            return self._create_empty_sink(parameters, context, raster_layer)

        feedback.setProgress(15)
        feedback.pushInfo("Fusing fragmented cage materials...")
        fused_mask = cage_mask.copy()
        if fusion_distance > 0:
            structure = self._build_metric_structure(
                fusion_distance, pixel_width, pixel_height
            )
            fused_mask = ndi.binary_closing(fused_mask, structure=structure)
            fused_mask &= valid_mask

        max_hole_pixels = int(round(max_hole_area / pixel_area)) if max_hole_area > 0 else 0
        fused_mask = self._fill_small_holes(fused_mask, max_hole_pixels)
        fused_mask &= valid_mask

        if not fused_mask.any():
            return self._create_empty_sink(parameters, context, raster_layer)

        feedback.setProgress(35)
        feedback.pushInfo("Labelling fused candidates...")
        labeled_mask, object_count = ndi.label(
            fused_mask, structure=ndi.generate_binary_structure(2, 2)
        )
        if object_count == 0:
            return self._create_empty_sink(parameters, context, raster_layer)

        component_slices = ndi.find_objects(labeled_mask)
        raw_metrics = self._collect_component_metrics(
            labeled_mask=labeled_mask,
            component_slices=component_slices,
            cage_mask=cage_mask,
            source_labels=labels,
            cage_labels=cage_labels,
            water_labels=water_labels,
            status_labels=status_labels,
            geotransform=geotransform,
            pixel_width=pixel_width,
            pixel_height=pixel_height,
            pixel_area=pixel_area,
        )

        if not raw_metrics:
            return self._create_empty_sink(parameters, context, raster_layer)

        feedback.setProgress(55)
        feedback.pushInfo("Vectorizing fused candidates...")
        geometries = self._polygonize_labels(labeled_mask, geotransform, projection)

        candidates = []
        for obj_id, metric in raw_metrics.items():
            geometry = geometries.get(obj_id)
            if geometry is None or geometry.isEmpty():
                continue

            area = geometry.area()
            perimeter = geometry.length()
            if area <= 0 or perimeter <= 0:
                continue

            compactness = 4.0 * math.pi * area / (perimeter * perimeter)
            bbox_area = max(metric["bbox_area"], pixel_area)
            rectangularity = min(area / bbox_area, 1.0)
            thickness_m = area / max(metric["width"], metric["height"], pixel_width)
            shape_type = self._classify_shape(rectangularity, compactness, metric["aspect"])
            centroid = geometry.centroid().asPoint()

            candidate = {
                "obj_id": obj_id,
                "geometry": geometry,
                "src_px": metric["src_pixels"],
                "hull_px": metric["hull_pixels"],
                "frags": metric["fragments"],
                "lbl_count": metric["label_count"],
                "dom_share": metric["dominant_share"],
                "gap_rt": metric["gap_ratio"],
                "area_m2": area,
                "perim_m": perimeter,
                "width_m": metric["width"],
                "height_m": metric["height"],
                "angle_deg": metric["angle"],
                "aspect": metric["aspect"],
                "rectang": rectangularity,
                "compact": compactness,
                "cage_ratio": metric["cage_ratio"],
                "water_ratio": metric["water_ratio"],
                "status_ratio": metric["status_ratio"],
                "thick_m": thickness_m,
                "shape": shape_type,
                "centroid_x": centroid.x(),
                "centroid_y": centroid.y(),
            }
            candidates.append(candidate)

        if not candidates:
            return self._create_empty_sink(parameters, context, raster_layer)

        feedback.setProgress(72)
        feedback.pushInfo("Scoring structural cage evidence...")
        centroids = np.empty((len(candidates), 2), dtype=float)
        for idx, candidate in enumerate(candidates):
            centroids[idx, 0] = candidate["centroid_x"]
            centroids[idx, 1] = candidate["centroid_y"]

        density_area_ha = math.pi * density_radius * density_radius / 10000.0
        multi_label_input = len(cage_labels) > 1
        for idx, candidate in enumerate(candidates):
            offsets = centroids - centroids[idx]
            distances = np.sqrt(np.sum(offsets * offsets, axis=1))
            neighbor_count = int(np.count_nonzero(distances <= density_radius)) - 1
            local_count = neighbor_count + 1
            density_ha = local_count / density_area_ha if density_area_ha > 0 else 0.0

            shape_score = max(
                self._normalize(candidate["rectang"], min_rectangularity, 1.0),
                self._normalize(candidate["compact"], min_compactness, 1.0),
            )
            thickness_score = min(
                candidate["thick_m"] / max(min_thickness, pixel_width * 2.0, 1e-6),
                1.0,
            )
            coverage_score = min(
                candidate["cage_ratio"] / max(min_cage_ratio, 1e-6), 1.0
            )
            cluster_score = min(local_count / 4.0, 1.0)
            fragment_score = min(candidate["frags"] / 3.0, 1.0)
            gap_score = min(candidate["gap_rt"] / 0.08, 1.0)

            if multi_label_input:
                label_score = max(
                    min(candidate["lbl_count"] / min(2.0, float(len(cage_labels))), 1.0),
                    min((1.0 - candidate["dom_share"]) / 0.35, 1.0),
                )
            else:
                label_score = 1.0

            structure_score = max(shape_score, thickness_score)
            score = (
                0.26 * structure_score
                + 0.18 * coverage_score
                + 0.16 * cluster_score
                + 0.16 * fragment_score
                + 0.14 * label_score
                + 0.10 * gap_score
            )

            structure_hint = (
                candidate["frags"] >= 2
                or candidate["gap_rt"] >= 0.03
                or candidate["lbl_count"] >= 2
            )
            if multi_label_input:
                diversity_ok = (
                    candidate["lbl_count"] >= 2
                    or structure_hint
                    or score >= max(min_score + 0.15, 0.60)
                )
            else:
                diversity_ok = True

            candidate["neighbors"] = neighbor_count
            candidate["density_ha"] = density_ha
            candidate["label_score"] = label_score
            candidate["score"] = score
            candidate["status"] = self._status_hint(
                water_ratio=candidate["water_ratio"],
                status_ratio=candidate["status_ratio"],
                empty_water_ratio=empty_water_ratio,
                occupied_ratio=occupied_ratio,
                has_water_labels=bool(water_labels),
                has_status_labels=bool(status_labels),
            )
            candidate["keep"] = int(
                candidate["area_m2"] >= min_object_area
                and candidate["cage_ratio"] >= min_cage_ratio
                and candidate["thick_m"] >= min_thickness
                and diversity_ok
                and (
                    candidate["rectang"] >= min_rectangularity
                    or candidate["compact"] >= min_compactness
                    or structure_hint
                )
                and candidate["score"] >= min_score
            )

        kept = [candidate for candidate in candidates if candidate["keep"] == 1]
        if not kept:
            feedback.pushInfo(
                "No fused objects passed the structural evidence filters."
            )
            return self._create_empty_sink(parameters, context, raster_layer)

        fields = self._output_fields()
        sink, dest_id = self.parameterAsSink(
            parameters,
            self.OUTPUT,
            context,
            fields,
            QgsWkbTypes.Polygon,
            raster_layer.crs(),
        )
        if sink is None:
            raise QgsProcessingException("Could not create the output sink.")

        total = len(kept)
        for index, candidate in enumerate(kept, start=1):
            if feedback.isCanceled():
                break

            feature = QgsFeature(fields)
            feature.setId(QgsFeature().id())
            feature.setGeometry(candidate["geometry"])
            feature["obj_id"] = candidate["obj_id"]
            feature["src_px"] = candidate["src_px"]
            feature["hull_px"] = candidate["hull_px"]
            feature["frags"] = candidate["frags"]
            feature["lbl_count"] = candidate["lbl_count"]
            feature["dom_share"] = round(candidate["dom_share"], 4)
            feature["gap_rt"] = round(candidate["gap_rt"], 4)
            feature["area_m2"] = round(candidate["area_m2"], 3)
            feature["perim_m"] = round(candidate["perim_m"], 3)
            feature["width_m"] = round(candidate["width_m"], 3)
            feature["height_m"] = round(candidate["height_m"], 3)
            feature["thick_m"] = round(candidate["thick_m"], 3)
            feature["angle_deg"] = round(candidate["angle_deg"], 3)
            feature["aspect"] = round(candidate["aspect"], 3)
            feature["rectang"] = round(candidate["rectang"], 4)
            feature["compact"] = round(candidate["compact"], 4)
            feature["cage_rt"] = round(candidate["cage_ratio"], 4)
            feature["water_rt"] = self._round_or_none(candidate["water_ratio"], 4)
            feature["status_rt"] = self._round_or_none(candidate["status_ratio"], 4)
            feature["neighbors"] = candidate["neighbors"]
            feature["density_ha"] = round(candidate["density_ha"], 4)
            feature["label_scr"] = round(candidate["label_score"], 4)
            feature["score"] = round(candidate["score"], 4)
            feature["shape"] = candidate["shape"]
            feature["status"] = candidate["status"]
            feature["cent_x"] = round(candidate["centroid_x"], 3)
            feature["cent_y"] = round(candidate["centroid_y"], 3)
            sink.addFeature(feature)
            feedback.setProgress(72 + int(28 * index / total))

        return {self.OUTPUT: dest_id}

    def name(self):
        return "raster_to_vector"

    def displayName(self):
        return self.tr("04 - Raster phân đoạn → polygon lồng bè")

    def shortHelpString(self):
        return self.tr(
            "Nhận raster đã phân đoạn n lớp (do bước 03 tạo ra hoặc do người dùng "
            "chuẩn bị sẵn) để chuyển thành polygon lồng bè. Input của bước này "
            "không phải ảnh SPOT6 RGB thô; ảnh RGB phải đi qua bước 03 hoặc 02 trước. "
            "Công cụ gộp "
            "đa lớp, lọc theo hỗ trợ cục bộ, dùng bằng chứng khe hở cấu trúc và chấm "
            "điểm hình học. Khi khai báo nhiều nhãn lồng bè, đối tượng chứa nhiều loại "
            "vật liệu được ưu tiên hơn nhiễu một nhãn.\n\n"
            "Để các ngưỡng số bằng 0 thì công cụ tự hiệu chuẩn từ chính raster. "
            "Kết quả là đầu vào cho bước 05."
        )

    @staticmethod
    def _output_fields():
        fields = QgsFields()
        fields.append(QgsField("obj_id", QVariant.Int))
        fields.append(QgsField("src_px", QVariant.Int))
        fields.append(QgsField("hull_px", QVariant.Int))
        fields.append(QgsField("frags", QVariant.Int))
        fields.append(QgsField("lbl_count", QVariant.Int))
        fields.append(QgsField("dom_share", QVariant.Double))
        fields.append(QgsField("gap_rt", QVariant.Double))
        fields.append(QgsField("area_m2", QVariant.Double))
        fields.append(QgsField("perim_m", QVariant.Double))
        fields.append(QgsField("width_m", QVariant.Double))
        fields.append(QgsField("height_m", QVariant.Double))
        fields.append(QgsField("thick_m", QVariant.Double))
        fields.append(QgsField("angle_deg", QVariant.Double))
        fields.append(QgsField("aspect", QVariant.Double))
        fields.append(QgsField("rectang", QVariant.Double))
        fields.append(QgsField("compact", QVariant.Double))
        fields.append(QgsField("cage_rt", QVariant.Double))
        fields.append(QgsField("water_rt", QVariant.Double))
        fields.append(QgsField("status_rt", QVariant.Double))
        fields.append(QgsField("neighbors", QVariant.Int))
        fields.append(QgsField("density_ha", QVariant.Double))
        fields.append(QgsField("label_scr", QVariant.Double))
        fields.append(QgsField("score", QVariant.Double))
        fields.append(QgsField("shape", QVariant.String, "", 16))
        fields.append(QgsField("status", QVariant.String, "", 24))
        fields.append(QgsField("cent_x", QVariant.Double))
        fields.append(QgsField("cent_y", QVariant.Double))
        return fields

    def _create_empty_sink(self, parameters, context, raster_layer):
        sink, dest_id = self.parameterAsSink(
            parameters,
            self.OUTPUT,
            context,
            self._output_fields(),
            QgsWkbTypes.Polygon,
            raster_layer.crs(),
        )
        if sink is None:
            raise QgsProcessingException("Could not create the output sink.")
        return {self.OUTPUT: dest_id}

    @staticmethod
    def _parse_labels(value):
        if value is None:
            return []
        if isinstance(value, (list, tuple)):
            return sorted({int(float(item)) for item in value})

        tokens = re.split(r"[\s,;]+", str(value).strip())
        labels = []
        for token in tokens:
            if token:
                labels.append(int(float(token)))
        return sorted(set(labels))

    @staticmethod
    def _build_class_mask(label_array, selected_labels, valid_mask):
        if not selected_labels:
            return np.zeros(label_array.shape, dtype=bool)

        if len(selected_labels) == 1:
            return valid_mask & (label_array == selected_labels[0])

        if np.issubdtype(label_array.dtype, np.integer):
            min_value = int(label_array.min())
            max_value = int(label_array.max())
            if min_value >= 0 and max_value <= 65535:
                lookup = np.zeros(max_value + 1, dtype=bool)
                bounded_labels = [
                    label for label in selected_labels if 0 <= int(label) <= max_value
                ]
                if not bounded_labels:
                    return np.zeros(label_array.shape, dtype=bool)
                lookup[np.asarray(bounded_labels, dtype=np.int64)] = True
                return valid_mask & lookup[label_array]

        return valid_mask & np.isin(label_array, selected_labels)

    @staticmethod
    def _axis_pixel_size(primary, secondary):
        return max(math.hypot(primary, secondary), 1e-9)

    @staticmethod
    def _build_metric_structure(distance_m, pixel_width, pixel_height):
        if distance_m <= 0:
            return np.ones((1, 1), dtype=bool)

        radius_x = max(1, int(math.ceil(distance_m / pixel_width)))
        radius_y = max(1, int(math.ceil(distance_m / pixel_height)))
        yy, xx = np.ogrid[-radius_y : radius_y + 1, -radius_x : radius_x + 1]
        structure = ((xx * pixel_width) ** 2 + (yy * pixel_height) ** 2) <= (
            distance_m * distance_m
        )
        structure[radius_y, radius_x] = True
        return structure

    def _suppress_isolated_noise(self, mask, pixel_width, pixel_height, fusion_distance):
        if not mask.any():
            return mask

        support_distance = max(
            min(max(fusion_distance * 0.45, pixel_width * 2.0), pixel_width * 3.5),
            min(pixel_width, pixel_height),
        )
        support_structure = self._build_metric_structure(
            support_distance, pixel_width, pixel_height
        )
        support_hits = ndi.convolve(
            mask.astype(np.uint8), support_structure.astype(np.uint8), mode="constant"
        )
        min_hits = 3 if int(support_structure.sum()) >= 9 else 2
        dense_core = mask & (support_hits >= min_hits)
        if not dense_core.any():
            return mask

        recover_structure = self._build_metric_structure(
            max(support_distance * 0.75, min(pixel_width, pixel_height)),
            pixel_width,
            pixel_height,
        )
        return mask & ndi.binary_dilation(dense_core, structure=recover_structure)

    @staticmethod
    def _remove_small_components(mask, min_pixels):
        if min_pixels <= 1:
            return mask

        labels, component_count = ndi.label(mask, structure=ndi.generate_binary_structure(2, 2))
        if component_count == 0:
            return mask

        sizes = np.bincount(labels.ravel())
        keep = sizes >= min_pixels
        keep[0] = False
        return keep[labels]

    @staticmethod
    def _fill_small_holes(mask, max_hole_pixels):
        if max_hole_pixels <= 0:
            return mask

        filled = ndi.binary_fill_holes(mask)
        holes = filled & ~mask
        if not holes.any():
            return mask

        hole_labels, hole_count = ndi.label(
            holes, structure=ndi.generate_binary_structure(2, 2)
        )
        if hole_count == 0:
            return mask

        sizes = np.bincount(hole_labels.ravel())
        keep = sizes <= max_hole_pixels
        keep[0] = False
        return mask | keep[hole_labels]

    def _auto_calibrate_parameters(
        self,
        source_labels,
        valid_mask,
        cage_labels,
        water_labels,
        pixel_width,
        pixel_height,
        pixel_area,
        geotransform,
        requested,
        feedback,
    ):
        base_mask = self._build_class_mask(source_labels, cage_labels, valid_mask)
        if not base_mask.any():
            raise QgsProcessingException("The supplied cage labels do not match any raster cells.")

        min_component_pixels = (
            int(requested["min_component_pixels"])
            if requested["min_component_pixels"] > 0
            else 4
        )
        fusion_distance = (
            float(requested["fusion_distance"])
            if requested["fusion_distance"] > 0
            else round(max(pixel_width, pixel_height) * 3.0, 3)
        )
        trial_hole_area = max(
            float(requested["max_hole_area"]) if requested["max_hole_area"] > 0 else 0.0,
            max(120.0, round(110.0 * pixel_area, 3)),
        )

        base_mask = self._suppress_isolated_noise(
            base_mask, pixel_width, pixel_height, fusion_distance
        )
        base_mask = self._remove_small_components(base_mask, min_component_pixels)

        fused_mask = base_mask.copy()
        if fusion_distance > 0:
            structure = self._build_metric_structure(
                fusion_distance, pixel_width, pixel_height
            )
            fused_mask = ndi.binary_closing(fused_mask, structure=structure)
            fused_mask &= valid_mask

        max_hole_pixels = int(round(trial_hole_area / pixel_area)) if trial_hole_area > 0 else 0
        fused_mask = self._fill_small_holes(fused_mask, max_hole_pixels)
        fused_mask &= valid_mask

        labeled_mask, object_count = ndi.label(
            fused_mask, structure=ndi.generate_binary_structure(2, 2)
        )
        if object_count == 0:
            raise QgsProcessingException("Auto calibration could not build any fused cage candidate.")

        component_slices = ndi.find_objects(labeled_mask)
        metrics = self._collect_component_metrics(
            labeled_mask=labeled_mask,
            component_slices=component_slices,
            cage_mask=base_mask,
            source_labels=source_labels,
            cage_labels=cage_labels,
            water_labels=water_labels,
            status_labels=[],
            geotransform=geotransform,
            pixel_width=pixel_width,
            pixel_height=pixel_height,
            pixel_area=pixel_area,
        )
        if not metrics:
            raise QgsProcessingException("Auto calibration found no valid cage metrics.")

        seed_ids = self._derive_seed_ids(metrics, pixel_width)
        if not seed_ids:
            seed_ids = list(metrics.keys())

        status_labels = self._estimate_status_labels(
            source_labels=source_labels,
            seed_ids=seed_ids,
            labeled_mask=labeled_mask,
            component_slices=component_slices,
            cage_labels=cage_labels,
            water_labels=water_labels,
        )

        areas = self._metric_array(metrics, "area_px_m2", seed_ids)
        widths = self._metric_array(metrics, "width", seed_ids)
        heights = self._metric_array(metrics, "height", seed_ids)
        rectang = np.minimum(
            areas / np.maximum(self._metric_array(metrics, "bbox_area", seed_ids), pixel_area),
            1.0,
        )
        bbox_perimeter = 2.0 * (widths + heights)
        bbox_compact = np.where(
            bbox_perimeter > 0,
            4.0 * math.pi * areas / (bbox_perimeter * bbox_perimeter),
            0.0,
        )
        thickness = areas / np.maximum(np.maximum(widths, heights), pixel_width)
        cage_ratio = self._metric_array(metrics, "cage_ratio", seed_ids)
        gap_area = self._metric_array(metrics, "gap_area", seed_ids)

        density_radius = float(requested["density_radius"])
        if density_radius <= 0:
            density_radius = self._estimate_density_radius(metrics, seed_ids)

        max_hole_area = float(requested["max_hole_area"])
        if max_hole_area <= 0:
            positive_gap_area = gap_area[gap_area > 0]
            if positive_gap_area.size > 0:
                max_hole_area = self._clamp(
                    np.percentile(positive_gap_area, 40) * 1.1,
                    120.0,
                    500.0,
                )
            else:
                max_hole_area = 250.0

        auto_params = {
            "min_component_pixels": min_component_pixels,
            "fusion_distance": fusion_distance,
            "max_hole_area": max_hole_area,
            "min_object_area": self._resolve_auto_value(
                requested["min_object_area"],
                self._clamp(np.percentile(areas, 10) * 0.80, 50.0, 250.0),
            ),
            "min_rectangularity": self._resolve_auto_value(
                requested["min_rectangularity"],
                self._clamp(np.percentile(rectang, 15) * 0.88, 0.25, 0.60),
            ),
            "min_compactness": self._resolve_auto_value(
                requested["min_compactness"],
                self._clamp(np.percentile(bbox_compact, 25) * 0.85, 0.18, 0.42),
            ),
            "min_cage_ratio": self._resolve_auto_value(
                requested["min_cage_ratio"],
                self._clamp(np.percentile(cage_ratio, 10) * 0.85, 0.35, 0.80),
            ),
            "min_thickness": self._resolve_auto_value(
                requested["min_thickness"],
                self._clamp(
                    np.percentile(thickness, 10) * 0.85,
                    pixel_width * 2.5,
                    pixel_width * 10.0,
                ),
            ),
            "empty_water_ratio": self._resolve_auto_value(
                requested["empty_water_ratio"],
                0.55,
            ),
            "occupied_ratio": self._resolve_auto_value(
                requested["occupied_ratio"],
                0.12 if status_labels else 0.18,
            ),
            "density_radius": self._resolve_auto_value(
                requested["density_radius"],
                density_radius,
            ),
            "min_score": self._resolve_auto_value(
                requested["min_score"],
                0.50 if len(cage_labels) >= 4 else 0.42,
            ),
            "status_labels": status_labels,
        }

        feedback.pushInfo(
            "Auto calibration measured "
            f"{len(seed_ids)} seed candidates from {object_count} fused objects."
        )
        return auto_params

    @staticmethod
    def _metric_array(metrics, field_name, object_ids):
        return np.array([metrics[obj_id][field_name] for obj_id in object_ids], dtype=float)

    def _derive_seed_ids(self, metrics, pixel_width):
        if not metrics:
            return []

        object_ids = sorted(metrics.keys())
        area = self._metric_array(metrics, "area_px_m2", object_ids)
        width = self._metric_array(metrics, "width", object_ids)
        height = self._metric_array(metrics, "height", object_ids)
        thickness = area / np.maximum(np.maximum(width, height), pixel_width)
        label_count = self._metric_array(metrics, "label_count", object_ids)
        fragments = self._metric_array(metrics, "fragments", object_ids)
        gap_ratio = self._metric_array(metrics, "gap_ratio", object_ids)

        seed_mask = (
            (area >= np.percentile(area, 55))
            & (area <= np.percentile(area, 98))
            & (thickness >= np.percentile(thickness, 35))
            & ((label_count >= 2) | (fragments >= 2) | (gap_ratio >= 0.03))
        )
        if int(seed_mask.sum()) < max(20, int(len(object_ids) * 0.03)):
            seed_mask = (
                (area >= np.percentile(area, 45))
                & (thickness >= np.percentile(thickness, 25))
                & ((label_count >= 2) | (fragments >= 2))
            )
        return [object_ids[idx] for idx, keep in enumerate(seed_mask.tolist()) if keep]

    def _estimate_status_labels(
        self,
        source_labels,
        seed_ids,
        labeled_mask,
        component_slices,
        cage_labels,
        water_labels,
    ):
        if not seed_ids:
            return []

        valid_values = source_labels[source_labels > 0]
        global_values, global_counts = np.unique(valid_values, return_counts=True)
        global_map = {int(v): int(c) for v, c in zip(global_values.tolist(), global_counts.tolist())}
        total_global = float(sum(global_map.values()))

        inside_map = {}
        total_inside = 0
        cage_set = set(cage_labels)
        water_set = set(water_labels)

        for obj_id in seed_ids:
            component_slice = component_slices[obj_id - 1]
            if component_slice is None:
                continue
            component = labeled_mask[component_slice] == obj_id
            local_values = source_labels[component_slice][component]
            local_labels, local_counts = np.unique(local_values, return_counts=True)
            for label, count in zip(local_labels.tolist(), local_counts.tolist()):
                inside_map[int(label)] = inside_map.get(int(label), 0) + int(count)
                total_inside += int(count)

        if total_inside == 0 or total_global == 0:
            return []

        inferred = []
        for label, count in inside_map.items():
            if label in cage_set or label in water_set or label <= 0:
                continue

            inside_share = count / float(total_inside)
            global_share = global_map.get(label, 0) / total_global
            enrichment = inside_share / global_share if global_share > 0 else 0.0
            if inside_share >= 0.015 and enrichment >= 1.8:
                inferred.append((label, inside_share * enrichment))

        inferred.sort(key=lambda item: item[1], reverse=True)
        return [label for label, _ in inferred[:3]]

    @staticmethod
    def _estimate_density_radius(metrics, seed_ids):
        if len(seed_ids) <= 1:
            return 75.0

        points = np.array(
            [[metrics[obj_id]["centroid_x"], metrics[obj_id]["centroid_y"]] for obj_id in seed_ids],
            dtype=float,
        )
        distances = np.sqrt(np.sum((points[:, None, :] - points[None, :, :]) ** 2, axis=2))
        np.fill_diagonal(distances, np.inf)
        nearest = np.min(distances, axis=1)
        return Spot6RasterToVectorAlgorithm._clamp(np.percentile(nearest, 50) * 1.2, 30.0, 150.0)

    @staticmethod
    def _resolve_auto_value(requested_value, auto_value):
        return auto_value if requested_value <= 0 else requested_value

    @staticmethod
    def _clamp(value, lower, upper):
        return min(max(float(value), float(lower)), float(upper))

    @staticmethod
    def _oriented_extent(x_coords, y_coords, pixel_width, pixel_height):
        if x_coords.size == 0:
            return pixel_width, pixel_height, 0.0
        if x_coords.size == 1:
            return pixel_width, pixel_height, 0.0

        coords = np.column_stack((x_coords, y_coords))
        center = coords.mean(axis=0)
        centered = coords - center
        covariance = np.cov(centered, rowvar=False)
        eigenvalues, eigenvectors = np.linalg.eigh(covariance)
        order = np.argsort(eigenvalues)[::-1]
        major_axis = eigenvectors[:, order[0]]
        minor_axis = eigenvectors[:, order[1]]

        major_extent = centered @ major_axis
        minor_extent = centered @ minor_axis
        width = float(major_extent.max() - major_extent.min() + pixel_width)
        height = float(minor_extent.max() - minor_extent.min() + pixel_height)
        angle = math.degrees(math.atan2(major_axis[1], major_axis[0]))
        return max(width, pixel_width), max(height, pixel_height), angle

    def _collect_component_metrics(
        self,
        labeled_mask,
        component_slices,
        cage_mask,
        source_labels,
        cage_labels,
        water_labels,
        status_labels,
        geotransform,
        pixel_width,
        pixel_height,
        pixel_area,
    ):
        metrics = {}
        connectivity = ndi.generate_binary_structure(2, 2)
        has_water_labels = bool(water_labels)
        has_status_labels = bool(status_labels)

        for obj_id, component_slice in enumerate(component_slices, start=1):
            if component_slice is None:
                continue

            component = labeled_mask[component_slice] == obj_id
            hull_pixels = int(component.sum())
            if hull_pixels == 0:
                continue

            local_cage = cage_mask[component_slice] & component
            src_pixels = int(local_cage.sum())
            if src_pixels == 0:
                continue

            local_cage_values = source_labels[component_slice][local_cage]
            present_labels, label_counts = np.unique(local_cage_values, return_counts=True)
            label_count = int(present_labels.size)
            dominant_share = float(label_counts.max()) / float(src_pixels)

            _, fragment_count = ndi.label(local_cage, structure=connectivity)

            local_values = None
            water_ratio = None
            status_ratio = None
            if has_water_labels or has_status_labels:
                local_values = source_labels[component_slice][component]

            if has_water_labels:
                water_ratio = float(np.isin(local_values, water_labels).sum()) / float(
                    hull_pixels
                )

            if has_status_labels:
                status_ratio = float(np.isin(local_values, status_labels).sum()) / float(
                    hull_pixels
                )

            filled_component = ndi.binary_fill_holes(component)
            filled_pixels = int(filled_component.sum())
            gap_pixels = max(filled_pixels - hull_pixels, 0)
            gap_ratio = float(gap_pixels) / float(max(filled_pixels, 1))
            gap_area = gap_pixels * pixel_area

            rows, cols = np.nonzero(component)
            global_rows = rows + component_slice[0].start
            global_cols = cols + component_slice[1].start
            x_coords = (
                geotransform[0]
                + (global_cols + 0.5) * geotransform[1]
                + (global_rows + 0.5) * geotransform[2]
            )
            y_coords = (
                geotransform[3]
                + (global_cols + 0.5) * geotransform[4]
                + (global_rows + 0.5) * geotransform[5]
            )
            width, height, angle = self._oriented_extent(
                x_coords, y_coords, pixel_width, pixel_height
            )
            bbox_area = max(width * height, pixel_area)

            metrics[obj_id] = {
                "src_pixels": src_pixels,
                "hull_pixels": hull_pixels,
                "fragments": int(fragment_count),
                "label_count": label_count,
                "dominant_share": dominant_share,
                "cage_ratio": float(src_pixels) / float(hull_pixels),
                "water_ratio": water_ratio,
                "status_ratio": status_ratio,
                "gap_ratio": gap_ratio,
                "gap_area": gap_area,
                "width": width,
                "height": height,
                "angle": angle,
                "bbox_area": bbox_area,
                "aspect": max(width, height) / max(min(width, height), 1e-6),
                "area_px_m2": hull_pixels * pixel_area,
                "centroid_x": float(np.mean(x_coords)),
                "centroid_y": float(np.mean(y_coords)),
                "multi_label_input": len(cage_labels) > 1,
            }

        return metrics

    @staticmethod
    def _polygonize_labels(label_array, geotransform, projection):
        rows, cols = label_array.shape

        raster_driver = gdal.GetDriverByName("MEM")
        raster_ds = raster_driver.Create("", cols, rows, 1, gdal.GDT_Int32)
        raster_ds.SetGeoTransform(geotransform)
        if projection:
            raster_ds.SetProjection(projection)

        band = raster_ds.GetRasterBand(1)
        band.WriteArray(label_array.astype(np.int32, copy=False))

        vector_driver = ogr.GetDriverByName("Memory")
        vector_ds = vector_driver.CreateDataSource("wrk")
        spatial_ref = None
        if projection:
            spatial_ref = osr.SpatialReference()
            spatial_ref.ImportFromWkt(projection)

        layer = vector_ds.CreateLayer("objects", srs=spatial_ref, geom_type=ogr.wkbPolygon)
        layer.CreateField(ogr.FieldDefn("obj_id", ogr.OFTInteger))
        gdal.Polygonize(band, None, layer, 0, [], callback=None)

        geometries = {}
        layer.ResetReading()
        feature = layer.GetNextFeature()
        while feature:
            obj_id = int(feature.GetField("obj_id") or 0)
            geometry_ref = feature.GetGeometryRef()
            if obj_id > 0 and geometry_ref is not None and not geometry_ref.IsEmpty():
                geometries[obj_id] = QgsGeometry.fromWkt(geometry_ref.ExportToWkt())
            feature = layer.GetNextFeature()

        vector_ds = None
        raster_ds = None
        return geometries

    @staticmethod
    def _normalize(value, lower, upper):
        if upper <= lower:
            return 1.0 if value >= upper else 0.0
        return min(max((value - lower) / (upper - lower), 0.0), 1.0)

    @staticmethod
    def _classify_shape(rectangularity, compactness, aspect_ratio):
        if rectangularity >= 0.72 and aspect_ratio <= 1.35:
            return "square"
        if rectangularity >= 0.55:
            return "rectangle"
        if compactness >= 0.72 and aspect_ratio <= 1.35:
            return "circle"
        return "irregular"

    @staticmethod
    def _status_hint(
        water_ratio,
        status_ratio,
        empty_water_ratio,
        occupied_ratio,
        has_water_labels,
        has_status_labels,
    ):
        if has_status_labels and status_ratio is not None and status_ratio >= occupied_ratio:
            return "occupied_hint"
        if has_water_labels and water_ratio is not None and water_ratio >= empty_water_ratio:
            return "empty_hint"
        if has_water_labels and water_ratio is not None:
            return "active_hint"
        return "unknown"

    @staticmethod
    def _round_or_none(value, digits):
        if value is None:
            return None
        return round(value, digits)
