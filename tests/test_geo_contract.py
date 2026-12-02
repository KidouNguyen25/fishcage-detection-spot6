from __future__ import annotations

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin" / "spot6_cage_detection"))

from core.geo_contract import is_projected_metre_crs


class FakeCrs:
    def __init__(self, valid=True, geographic=False, units=1):
        self.valid = valid
        self.geographic = geographic
        self.units = units

    def isValid(self):
        return self.valid

    def isGeographic(self):
        return self.geographic

    def mapUnits(self):
        return self.units


def _install_qgis_core(monkeypatch, core_module):
    qgis_module = types.ModuleType("qgis")
    qgis_module.core = core_module
    monkeypatch.setitem(sys.modules, "qgis", qgis_module)
    monkeypatch.setitem(sys.modules, "qgis.core", core_module)


def test_metric_crs_guard_supports_qgis_3_unit_enum(monkeypatch):
    core = types.ModuleType("qgis.core")
    core.QgsUnitTypes = types.SimpleNamespace(DistanceMeters=1)
    _install_qgis_core(monkeypatch, core)

    assert is_projected_metre_crs(FakeCrs(units=1))
    assert not is_projected_metre_crs(FakeCrs(units=3))


def test_metric_crs_guard_supports_new_qgis_unit_enum(monkeypatch):
    core = types.ModuleType("qgis.core")
    core.QgsUnitTypes = types.SimpleNamespace()
    core.Qgis = types.SimpleNamespace(
        DistanceUnit=types.SimpleNamespace(Meters=7)
    )
    _install_qgis_core(monkeypatch, core)

    assert is_projected_metre_crs(FakeCrs(units=7))


def test_metric_crs_guard_rejects_invalid_or_geographic_crs(monkeypatch):
    core = types.ModuleType("qgis.core")
    core.QgsUnitTypes = types.SimpleNamespace(DistanceMeters=1)
    _install_qgis_core(monkeypatch, core)

    assert not is_projected_metre_crs(FakeCrs(valid=False))
    assert not is_projected_metre_crs(FakeCrs(geographic=True))
