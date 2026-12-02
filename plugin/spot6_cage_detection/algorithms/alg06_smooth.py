import math
from qgis.core import (
    QgsFeature,
    QgsFields,
    QgsProcessing,
    QgsProcessingException,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterNumber,
)

from .base import Spot6Algorithm
from ..core.geo_contract import is_projected_metre_crs


class Spot6SmoothAlgorithm(Spot6Algorithm):
    PUBLIC_IN_TOOLBOX = True
    INPUT = "INPUT"
    SMOOTHING_METHOD = "SMOOTHING_METHOD"
    SIMPLIFY_TOL = "SIMPLIFY_TOL"
    OUTPUT = "OUTPUT"

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.INPUT,
                "Lớp vector đầu vào (các đa giác viễn thám thô)"
            )
        )

        self.addParameter(
            QgsProcessingParameterEnum(
                self.SMOOTHING_METHOD,
                "Phương pháp xử lý viền răng cưa",
                options=[
                    "1. Làm phẳng cơ bản (Douglas-Peucker)",
                    "2. Bo tròn mềm mại (Chaikin Smooth)",
                    "3. Vuông góc hóa (Orthogonalize - cho nhà cửa/lồng bè)"
                ],
                defaultValue=2,
            )
        )

        self.addParameter(
            QgsProcessingParameterNumber(
                self.SIMPLIFY_TOL,
                "Dung sai xử lý ranh giới (Khoảng cách dung sai, VD: 0.5 - 1.5)",
                type=QgsProcessingParameterNumber.Double,
                defaultValue=1.0,
                minValue=0.0,
            )
        )

        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT,
                "Đa giác đã làm mềm ranh giới",
                QgsProcessing.TypeVectorPolygon,
            )
        )

    def _apply_smoothing(self, geom, method, tolerance):
        """Hàm phụ trợ áp dụng phương pháp khử răng cưa tương ứng"""
        if geom is None or geom.isEmpty():
            return geom

        if method == 0 and tolerance > 0:
            # 1. Douglas-Peucker: Giảm điểm neo, tạo đường thẳng nối tiếp
            return geom.simplify(tolerance)

        elif method == 1:
            # 2. Chaikin Smoothing: Bo tròn các góc nhọn
            iterations = 3
            offset = 0.25
            return geom.smooth(iterations, offset, 0, 180)

        elif method == 2 and tolerance > 0:
            # 3. Orthogonalize: Vuông góc hóa các góc (dành cho nhân tạo)
            angle_tolerance_rad = 15.0 * math.pi / 180.0
            max_iterations = 1000

            # Cần simplify nhẹ trước khi vuông góc để loại bỏ các nhiễu pixel nhỏ quá
            geom_simplified = geom.simplify(tolerance * 0.5)

            # Khởi chạy thuật toán vuông góc hóa của QGIS (yêu cầu QGIS >= 3.14)
            try:
                return geom_simplified.orthogonalize(tolerance, max_iterations, angle_tolerance_rad)
            except (AttributeError, TypeError):
                # Bản QGIS cũ không có orthogonalize / đổi chữ ký hàm -> chỉ simplify.
                # Không bắt Exception trần: lỗi hình học thật phải nổi lên, không nuốt.
                return geom.simplify(tolerance)

        return geom

    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, self.INPUT, context)
        if source is None:
            raise QgsProcessingException("Vui lòng chọn lớp đầu vào.")
        if not is_projected_metre_crs(source.sourceCrs()):
            raise QgsProcessingException(
                "Bước 06 yêu cầu lớp vector có CRS chiếu theo mét để áp dụng dung sai làm mượt."
            )

        smoothing_method = self.parameterAsEnum(parameters, self.SMOOTHING_METHOD, context)
        simplify_tol = self.parameterAsDouble(parameters, self.SIMPLIFY_TOL, context)

        fields = QgsFields()
        for field in source.fields():
            if field.name().lower() != "fid":
                fields.append(field)
        sink, dest_id = self.parameterAsSink(
            parameters, self.OUTPUT, context, fields, source.wkbType(), source.sourceCrs()
        )
        if sink is None:
            raise QgsProcessingException("Không thể tạo output sink.")

        feedback.pushInfo("Đang tiến hành làm mềm ranh giới các đối tượng...")
        total = 100.0 / source.featureCount() if source.featureCount() > 0 else 0

        for current, feature in enumerate(source.getFeatures()):
            if feedback.isCanceled():
                break

            orig_geom = feature.geometry()

            if orig_geom is not None and not orig_geom.isEmpty():
                # Áp dụng thuật toán làm mượt/vuông góc đã chọn
                processed_geom = self._apply_smoothing(orig_geom, smoothing_method, simplify_tol)
                self._add_feat(sink, processed_geom, feature, fields)
            else:
                self._add_feat(sink, orig_geom, feature, fields)

            feedback.setProgress(int(current * total))

        feedback.pushInfo(f"HOÀN TẤT: Đã xử lý {source.featureCount()} đối tượng.")
        return {self.OUTPUT: dest_id}

    def _add_feat(self, sink, geom, feature, fields):
        feat = QgsFeature(fields)
        feat.setId(QgsFeature().id())
        if geom is not None:
            feat.setGeometry(geom)
        for field in fields:
            feat.setAttribute(field.name(), feature[field.name()])
        sink.addFeature(feat)

    def name(self):
        return "vector_smoothing"

    def displayName(self):
        return self.tr("06 - Làm mềm ranh giới (khử răng cưa)")

    def shortHelpString(self):
        return self.tr(
            "Thuật toán chuyên dụng để khử răng cưa và làm mềm ranh giới đa giác từ ảnh viễn thám.\n\n"
            "Cho phép chọn 3 phương pháp xử lý răng cưa:\n"
            "- Douglas-Peucker: Chỉ giảm điểm neo, làm phẳng viền.\n"
            "- Chaikin Smooth: Bo tròn các góc nhọn (thích hợp với ranh giới tự nhiên, ao hồ).\n"
            "- Orthogonalize: Vuông góc hóa hình học (thích hợp với công trình nhân tạo, nhà cửa, lồng bè)."
        )