"""Shared CRS guards for algorithms that report metric distances and areas."""

from __future__ import annotations


def is_projected_metre_crs(crs) -> bool:
    """Return True only for a valid projected CRS whose map units are metres.

    QGIS 3.28 exposes DistanceMeters through QgsUnitTypes. Newer QGIS APIs
    expose the equivalent enum through Qgis.DistanceUnit.Meters.
    """
    if crs is None:
        return False
    try:
        if not crs.isValid() or crs.isGeographic():
            return False
        map_units = crs.mapUnits()
    except (AttributeError, RuntimeError):
        return False

    try:
        from qgis.core import QgsUnitTypes

        metres = getattr(QgsUnitTypes, "DistanceMeters", None)
        if metres is not None:
            return map_units == metres
    except (ImportError, AttributeError):
        pass

    try:
        from qgis.core import Qgis

        distance_unit = getattr(Qgis, "DistanceUnit", None)
        metres = getattr(distance_unit, "Meters", None) if distance_unit else None
        return metres is not None and map_units == metres
    except (ImportError, AttributeError):
        return False
