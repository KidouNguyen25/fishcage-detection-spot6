"""Ham hinh hoc dung chung cho cac algorithm QGIS.

Truoc day alg05 va alg07 moi cai giu mot ban sao y het cua `_single_polygon_parts`,
`_geometry_vertices`, `_polygon_outer_points`, `_distance`, `_same_point`. Sua bug o
mot ban thi ban kia van sai - nen gom ve day.
"""
from __future__ import annotations

import math

from qgis.core import QgsGeometry, QgsPointXY, QgsWkbTypes

POINT_TOLERANCE = 1e-12


def make_valid(geometry):
    """Sua hinh hoc loi; tra lai hinh goc neu khong sua duoc."""
    if geometry is None or geometry.isEmpty():
        return geometry
    try:
        if geometry.isGeosValid():
            return geometry
    except (AttributeError, RuntimeError):
        return geometry
    fixed = geometry.makeValid()
    if fixed is None or fixed.isEmpty():
        return geometry
    return fixed


def single_polygon_parts(geometry):
    """Tach ve danh sach polygon don (giu DU cac phan cua multipart)."""
    if geometry is None or geometry.isEmpty():
        return []

    if QgsWkbTypes.geometryType(geometry.wkbType()) != QgsWkbTypes.PolygonGeometry:
        return [
            item
            for item in geometry.asGeometryCollection()
            if QgsWkbTypes.geometryType(item.wkbType()) == QgsWkbTypes.PolygonGeometry
            and not item.isEmpty()
        ]

    if geometry.isMultipart():
        parts = []
        for polygon in geometry.asMultiPolygon():
            if polygon:
                part = QgsGeometry.fromPolygonXY(polygon)
                if not part.isEmpty():
                    parts.append(part)
        return parts

    polygon = geometry.asPolygon()
    if not polygon:
        return []
    return [QgsGeometry.fromPolygonXY(polygon)]


def geometry_vertices(geometry):
    """Moi dinh cua moi vong (ca vong trong) trong hinh."""
    vertices = []
    for part in single_polygon_parts(geometry):
        polygon = part.asPolygon()
        if not polygon:
            continue
        for ring in polygon:
            vertices.extend(QgsPointXY(point.x(), point.y()) for point in ring)
    return vertices


def polygon_outer_points(geometry):
    """Vong ngoai cua polygon (hoac cua phan dau tien neu multipart)."""
    polygon = geometry.asPolygon()
    if polygon and polygon[0]:
        return [QgsPointXY(point.x(), point.y()) for point in polygon[0]]
    if geometry.isMultipart():
        multi = geometry.asMultiPolygon()
        if multi and multi[0] and multi[0][0]:
            return [QgsPointXY(point.x(), point.y()) for point in multi[0][0]]
    return []


def distance(first, second):
    return math.hypot(first.x() - second.x(), first.y() - second.y())


def same_point(first, second, tolerance=POINT_TOLERANCE):
    return (abs(first.x() - second.x()) <= tolerance
            and abs(first.y() - second.y()) <= tolerance)


def axial_angle_difference(angle_a, angle_b):
    """Khoang cach goc cho vat the doi xung 180 do (gian be nam ngang = nam doc)."""
    diff = abs(angle_a - angle_b) % 180.0
    return min(diff, 180.0 - diff)
