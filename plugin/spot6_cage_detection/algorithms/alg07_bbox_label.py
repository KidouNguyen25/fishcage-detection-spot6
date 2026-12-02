import math

import numpy as np
from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    QgsFillSymbol,
    QgsFeature,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsPalLayerSettings,
    QgsPointXY,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingLayerPostProcessorInterface,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterDistance,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterNumber,
    QgsProcessingParameterString,
    QgsTextBufferSettings,
    QgsTextFormat,
    QgsVectorLayerSimpleLabeling,
    QgsWkbTypes,
)

from .base import Spot6Algorithm
from ..core import geometry as geom_core
from ..core.geo_contract import is_projected_metre_crs


class AreaLabelStylePostProcessor(QgsProcessingLayerPostProcessorInterface):
    INSTANCE = None

    def __init__(self, label_field):
        super().__init__()
        self.label_field = label_field

    @staticmethod
    def create(label_field):
        AreaLabelStylePostProcessor.INSTANCE = AreaLabelStylePostProcessor(label_field)
        return AreaLabelStylePostProcessor.INSTANCE

    def postProcessLayer(self, layer, context, feedback):
        if layer is None or not layer.isValid():
            return

        symbol = QgsFillSymbol.createSimple(
            {
                "style": "no",
                "color": "0,0,0,0",
                "outline_style": "solid",
                "outline_color": "255,0,0,255",
                "outline_width": "0.5",
                "outline_width_unit": "MM",
            }
        )
        renderer = layer.renderer()
        if renderer is not None:
            renderer.setSymbol(symbol)

        text_format = QgsTextFormat()
        text_format.setColor(QColor(255, 255, 255))
        text_format.setSize(10)

        buffer_settings = QgsTextBufferSettings()
        buffer_settings.setEnabled(True)
        buffer_settings.setColor(QColor(0, 0, 0))
        buffer_settings.setSize(1.0)
        text_format.setBuffer(buffer_settings)

        label_settings = QgsPalLayerSettings()
        label_settings.fieldName = self.label_field
        label_settings.enabled = True
        label_settings.setFormat(text_format)
        layer.setLabeling(QgsVectorLayerSimpleLabeling(label_settings))
        layer.setLabelsEnabled(True)
        layer.triggerRepaint()


class Spot6BoundingBoxLabelAlgorithm(Spot6Algorithm):
    PUBLIC_IN_TOOLBOX = True
    """Khung bao xoay + nhan theo boi so dien tich, tu polygon da tach."""

    INPUT = "INPUT"
    FRAME_PADDING = "FRAME_PADDING"
    FORCE_SQUARE = "FORCE_SQUARE"
    REFERENCE_METHOD = "REFERENCE_METHOD"
    REFERENCE_AREA = "REFERENCE_AREA"
    MIN_AREA_RATIO = "MIN_AREA_RATIO"
    LABEL_STYLE = "LABEL_STYLE"
    LABEL_FIELD = "LABEL_FIELD"
    OUTPUT = "OUTPUT"

    METHOD_MEAN = 0
    METHOD_MEDIAN = 1
    METHOD_TRIMMED_MEAN = 2
    STYLE_LETTERS = 0
    STYLE_NUMBERS = 1

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.INPUT,
                "Lớp polygon đã tách (bước 05) hoặc đã làm mềm (bước 06)",
                [QgsProcessing.TypeVectorPolygon],
            )
        )
        self.addParameter(
            QgsProcessingParameterDistance(
                self.FRAME_PADDING,
                "Khoảng đệm khung bao",
                defaultValue=0.0,
                minValue=0.0,
                parentParameterName=self.INPUT,
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.FORCE_SQUARE,
                "Ép khung thành hình vuông",
                defaultValue=False,
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.REFERENCE_METHOD,
                "Diện tích chuẩn dùng cho lớp A",
                options=[
                    "Diện tích trung bình",
                    "Diện tích trung vị",
                    "Trung bình cắt ngưỡng (10-90%)",
                ],
                defaultValue=self.METHOD_MEAN,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.REFERENCE_AREA,
                "Diện tích chuẩn nhập tay (0 = tự tính từ khung bao)",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_AREA_RATIO,
                "Loại khung nhỏ hơn diện tích chuẩn nhân tỷ lệ này",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.5,
                minValue=0.0,
                maxValue=1.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.LABEL_STYLE,
                "Kiểu nhãn",
                options=[
                    "Chữ cái (A, B, C)",
                    "Số (1, 2, 3)",
                ],
                defaultValue=self.STYLE_LETTERS,
            )
        )
        self.addParameter(
            QgsProcessingParameterString(
                self.LABEL_FIELD,
                "Tên trường nhãn đầu ra",
                defaultValue="size_cls",
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT,
                "Khung bao đã gắn nhãn đầu ra",
                QgsProcessing.TypeVectorPolygon,
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, self.INPUT, context)
        if source is None:
            raise QgsProcessingException("Input split polygon layer is required.")
        if not is_projected_metre_crs(source.sourceCrs()):
            raise QgsProcessingException(
                "Bước 07 yêu cầu lớp polygon có CRS chiếu theo mét để tính khung và diện tích."
            )

        padding = self.parameterAsDouble(parameters, self.FRAME_PADDING, context)
        force_square = self.parameterAsBool(parameters, self.FORCE_SQUARE, context)
        reference_method = self.parameterAsEnum(
            parameters, self.REFERENCE_METHOD, context
        )
        reference_area = self.parameterAsDouble(
            parameters, self.REFERENCE_AREA, context
        )
        min_area_ratio = self.parameterAsDouble(
            parameters, self.MIN_AREA_RATIO, context
        )
        label_style = self.parameterAsEnum(parameters, self.LABEL_STYLE, context)
        label_field = self.parameterAsString(parameters, self.LABEL_FIELD, context)
        label_field = self._clean_field_name(label_field or "size_cls")

        fields, label_field = self._output_fields(source.fields(), label_field)
        sink, dest_id = self.parameterAsSink(
            parameters,
            self.OUTPUT,
            context,
            fields,
            QgsWkbTypes.Polygon,
            source.sourceCrs(),
        )
        if sink is None:
            raise QgsProcessingException("Could not create the output sink.")

        total = source.featureCount()
        progress_step = 100.0 / total if total else 0.0
        feedback.pushInfo("Creating oriented bounding frames from split polygons.")

        frame_features = []
        for index, feature in enumerate(source.getFeatures()):
            if feedback.isCanceled():
                break

            geometry = feature.geometry()
            if geometry is None or geometry.isEmpty():
                continue

            geometry = self._make_valid(geometry)
            parts = self._single_polygon_parts(geometry)
            if not parts:
                parts = [geometry]

            for part_index, part_geometry in enumerate(parts, start=1):
                if part_geometry is None or part_geometry.isEmpty():
                    continue

                frame = self._frame_from_geometry(part_geometry, padding, force_square)
                if frame is None:
                    continue

                output_feature = QgsFeature(fields)
                output_feature.setId(QgsFeature().id())
                output_feature.setGeometry(frame["geometry"])
                for field in source.fields():
                    if field.name().lower() == "fid":
                        continue
                    output_feature[field.name()] = feature[field.name()]

                output_feature["__bbox_orig_fid"] = int(feature.id())
                output_feature["__bbox_part_id"] = int(part_index)
                output_feature["__bbox_src_area"] = round(part_geometry.area(), 6)
                output_feature["__bbox_src_perim"] = round(part_geometry.length(), 6)
                output_feature["__bbox_w_m"] = round(frame["width"], 6)
                output_feature["__bbox_h_m"] = round(frame["height"], 6)
                output_feature["__bbox_angle"] = round(frame["angle"], 6)
                output_feature["__bbox_area"] = round(frame["geometry"].area(), 6)
                frame_features.append(output_feature)

            feedback.setProgress(int((index + 1) * progress_step))

        areas = [
            float(feature.geometry().area())
            for feature in frame_features
            if feature.geometry() is not None and not feature.geometry().isEmpty()
        ]
        if not areas:
            if total != 0:
                raise QgsProcessingException("No valid bounding frames were created.")
            feedback.pushInfo("Lớp đầu vào rỗng; xuất lớp khung bao rỗng với schema đầy đủ.")
            self._register_output_style(context, dest_id, label_field)
            return {self.OUTPUT: dest_id}

        area_values = np.asarray(areas, dtype=float)
        if reference_area <= 0:
            reference_area = self._reference_area(area_values, reference_method)
        if reference_area <= 0:
            raise QgsProcessingException("Reference area must be greater than 0.")

        feedback.pushInfo(
            "Area label reference: "
            f"area_A={reference_area:.3f}, "
            f"min_keep={reference_area * min_area_ratio:.3f}, "
            f"input_count={len(area_values)}, "
            f"mean={float(np.mean(area_values)):.3f}, "
            f"median={float(np.median(area_values)):.3f}"
        )

        area_field = fields.indexFromName("obj_area")
        ref_field = fields.indexFromName("ref_area")
        mult_field = fields.indexFromName("area_mult")
        class_n_field = fields.indexFromName("size_n")
        label_field_index = fields.indexFromName(label_field)

        kept_count = 0
        skipped_small = 0
        min_keep_area = reference_area * min_area_ratio
        total_frames = max(len(frame_features), 1)
        for index, output_feature in enumerate(frame_features, start=1):
            if feedback.isCanceled():
                break

            geometry = output_feature.geometry()
            area = float(geometry.area()) if geometry and not geometry.isEmpty() else 0.0
            if min_area_ratio > 0 and area < min_keep_area:
                skipped_small += 1
                feedback.setProgress(int(100 * index / total_frames))
                continue

            multiple = area / reference_area if reference_area > 0 else 0.0
            class_number = max(1, int(math.floor(multiple + 0.5)))
            attributes = list(output_feature.attributes())
            attributes[area_field] = round(area, 3)
            attributes[ref_field] = round(reference_area, 3)
            attributes[mult_field] = round(multiple, 4)
            attributes[class_n_field] = class_number
            attributes[label_field_index] = self._format_label(class_number, label_style)
            output_feature.setAttributes(attributes)
            sink.addFeature(output_feature)
            kept_count += 1
            feedback.setProgress(int(100 * index / total_frames))

        feedback.pushInfo(
            f"Bounding label result: kept={kept_count}, removed_small={skipped_small}"
        )
        self._register_output_style(context, dest_id, label_field)
        return {self.OUTPUT: dest_id}

    def name(self):
        return "bounding_box_label"

    def displayName(self):
        return self.tr("07 - Tạo khung bao và gắn nhãn theo diện tích")

    def shortHelpString(self):
        return self.tr(
            "Tạo khung bao chữ nhật xoay cho từng polygon từ "
            "lớp/SHP đã tách. Thuộc tính gốc được giữ lại và "
            "bổ sung thông số khung bao. Dùng khoảng đệm để nới khung; "
            "bật ép hình vuông nếu cần khung vuông. Sau khi tạo khung, công cụ "
            "tính diện tích chuẩn, lọc khung quá nhỏ và gắn nhãn theo bội số "
            "diện tích."
        )

    def _frame_from_geometry(self, geometry, padding, force_square):
        box = self._minimum_rotated_box(geometry)
        if box is None:
            return None

        center = box["center"]
        width = max(box["width"] + 2.0 * padding, 1e-9)
        height = max(box["height"] + 2.0 * padding, 1e-9)
        if force_square:
            side = max(width, height)
            width = side
            height = side

        frame_geometry = self._rotated_frame_geometry(
            center.x(),
            center.y(),
            width,
            height,
            box["angle"],
        )
        return {
            "geometry": frame_geometry,
            "width": width,
            "height": height,
            "angle": box["angle"],
        }

    def _minimum_rotated_box(self, geometry):
        try:
            result = geometry.orientedMinimumBoundingBox()
        except Exception:
            result = None

        if result is not None:
            if isinstance(result, tuple):
                box_geometry = result[0] if result else None
            else:
                box_geometry = result

            if box_geometry is not None and not box_geometry.isEmpty():
                points = self._polygon_outer_points(box_geometry)
                if len(points) >= 4:
                    measured = self._measure_rectangle(points)
                    center = box_geometry.centroid().asPoint()
                    return {
                        "center": QgsPointXY(center.x(), center.y()),
                        "width": max(measured["width"], 1e-9),
                        "height": max(measured["height"], 1e-9),
                        "angle": measured["angle"],
                    }

        return self._pca_box(geometry)

    def _pca_box(self, geometry):
        points = self._geometry_vertices(geometry)
        if not points:
            centroid = geometry.centroid().asPoint()
            return {
                "center": QgsPointXY(centroid.x(), centroid.y()),
                "width": 1e-9,
                "height": 1e-9,
                "angle": 0.0,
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
        cos_a = math.cos(angle)
        sin_a = math.sin(angle)
        major_values = []
        minor_values = []
        for point in points:
            dx = point.x() - center_x
            dy = point.y() - center_y
            major_values.append(dx * cos_a + dy * sin_a)
            minor_values.append(-dx * sin_a + dy * cos_a)

        min_major = min(major_values)
        max_major = max(major_values)
        min_minor = min(minor_values)
        max_minor = max(minor_values)
        center_major = (min_major + max_major) * 0.5
        center_minor = (min_minor + max_minor) * 0.5
        frame_center_x = center_x + center_major * cos_a - center_minor * sin_a
        frame_center_y = center_y + center_major * sin_a + center_minor * cos_a

        return {
            "center": QgsPointXY(frame_center_x, frame_center_y),
            "width": max(max_major - min_major, 1e-9),
            "height": max(max_minor - min_minor, 1e-9),
            "angle": math.degrees(angle),
        }

    @staticmethod
    def _rotated_frame_geometry(center_x, center_y, width, height, angle_deg):
        angle_rad = math.radians(float(angle_deg))
        axis_x = (math.cos(angle_rad), math.sin(angle_rad))
        axis_y = (-math.sin(angle_rad), math.cos(angle_rad))
        half_width = float(width) * 0.5
        half_height = float(height) * 0.5

        corners = []
        for sign_x, sign_y in ((-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0)):
            x = center_x + sign_x * half_width * axis_x[0] + sign_y * half_height * axis_y[0]
            y = center_y + sign_x * half_width * axis_x[1] + sign_y * half_height * axis_y[1]
            corners.append(QgsPointXY(x, y))
        corners.append(QgsPointXY(corners[0].x(), corners[0].y()))
        return QgsGeometry.fromPolygonXY([corners])

    @staticmethod
    def _measure_rectangle(points):
        unique = points[:-1] if Spot6BoundingBoxLabelAlgorithm._same_point(points[0], points[-1]) else points
        if len(unique) < 4:
            return {"width": 0.0, "height": 0.0, "angle": 0.0}

        edges = []
        for index, start in enumerate(unique[:4]):
            end = unique[(index + 1) % 4]
            length = Spot6BoundingBoxLabelAlgorithm._distance(start, end)
            if length <= 1e-12:
                continue
            angle = math.degrees(math.atan2(end.y() - start.y(), end.x() - start.x()))
            edges.append((length, angle))

        if len(edges) < 2:
            return {"width": 0.0, "height": 0.0, "angle": 0.0}

        # Use the longest rectangle edge as the frame's local X axis. This
        # avoids the QGIS angle-return convention mismatch that can rotate
        # reconstructed boxes away from the source polygon.
        longest_index = max(range(len(edges)), key=lambda idx: edges[idx][0])
        width = edges[longest_index][0]
        height = edges[(longest_index + 1) % len(edges)][0]
        angle = edges[longest_index][1]
        return {"width": width, "height": height, "angle": angle}

    # Hinh hoc dung chung voi alg05: xem core/geometry.py (mot ban duy nhat)
    _geometry_vertices = staticmethod(geom_core.geometry_vertices)
    _polygon_outer_points = staticmethod(geom_core.polygon_outer_points)
    _make_valid = staticmethod(geom_core.make_valid)
    _single_polygon_parts = staticmethod(geom_core.single_polygon_parts)

    @staticmethod
    def _register_output_style(context, dest_id, label_field):
        if context is None or not dest_id:
            return
        try:
            details = context.layerToLoadOnCompletionDetails(dest_id)
            details.setPostProcessor(AreaLabelStylePostProcessor.create(label_field))
        except Exception:
            pass

    @staticmethod
    def _reference_area(area_values, method):
        if method == Spot6BoundingBoxLabelAlgorithm.METHOD_MEDIAN:
            return float(np.median(area_values))
        if (
            method == Spot6BoundingBoxLabelAlgorithm.METHOD_TRIMMED_MEAN
            and area_values.size >= 5
        ):
            low = np.percentile(area_values, 10)
            high = np.percentile(area_values, 90)
            trimmed = area_values[(area_values >= low) & (area_values <= high)]
            if trimmed.size > 0:
                return float(np.mean(trimmed))
        return float(np.mean(area_values))

    @staticmethod
    def _number_to_letters(value):
        value = max(1, int(value))
        letters = []
        while value > 0:
            value, remainder = divmod(value - 1, 26)
            letters.append(chr(65 + remainder))
        return "".join(reversed(letters))

    @staticmethod
    def _format_label(class_number, label_style):
        if label_style == Spot6BoundingBoxLabelAlgorithm.STYLE_NUMBERS:
            return str(max(1, int(class_number)))
        return Spot6BoundingBoxLabelAlgorithm._number_to_letters(class_number)

    @staticmethod
    def _clean_field_name(name):
        cleaned = "".join(ch for ch in str(name).strip() if ch.isalnum() or ch == "_")
        if not cleaned:
            cleaned = "size_cls"
        if cleaned[0].isdigit():
            cleaned = "f_" + cleaned
        return cleaned[:10]

    @staticmethod
    def _ensure_field(fields, preferred_name, variant_type, length=0):
        field_name = Spot6BoundingBoxLabelAlgorithm._clean_field_name(preferred_name)
        if fields.indexFromName(field_name) >= 0:
            return field_name

        base = field_name[:10]
        candidate = base
        suffix = 1
        while fields.indexFromName(candidate) >= 0:
            suffix_text = str(suffix)
            candidate = f"{base[: 10 - len(suffix_text)]}{suffix_text}"
            suffix += 1

        if variant_type == QVariant.String:
            fields.append(QgsField(candidate, variant_type, "", length))
        else:
            fields.append(QgsField(candidate, variant_type))
        return candidate

    @staticmethod
    def _output_fields(source_fields, label_field):
        fields = QgsFields()
        for field in source_fields:
            if field.name().lower() != "fid":
                fields.append(field)

        for name, variant, length in (
            ("__bbox_orig_fid", QVariant.LongLong, 0),
            ("__bbox_part_id", QVariant.Int, 0),
            ("__bbox_src_area", QVariant.Double, 0),
            ("__bbox_src_perim", QVariant.Double, 0),
            ("__bbox_w_m", QVariant.Double, 0),
            ("__bbox_h_m", QVariant.Double, 0),
            ("__bbox_angle", QVariant.Double, 0),
            ("__bbox_area", QVariant.Double, 0),
        ):
            if variant == QVariant.String:
                fields.append(QgsField(name, variant, "", length))
            else:
                fields.append(QgsField(name, variant))

        Spot6BoundingBoxLabelAlgorithm._ensure_field(fields, "obj_area", QVariant.Double)
        Spot6BoundingBoxLabelAlgorithm._ensure_field(fields, "ref_area", QVariant.Double)
        Spot6BoundingBoxLabelAlgorithm._ensure_field(fields, "area_mult", QVariant.Double)
        Spot6BoundingBoxLabelAlgorithm._ensure_field(fields, "size_n", QVariant.Int)
        label_field = Spot6BoundingBoxLabelAlgorithm._ensure_field(
            fields, label_field, QVariant.String, 16
        )
        return fields, label_field

    _distance = staticmethod(geom_core.distance)
    _same_point = staticmethod(geom_core.same_point)
