"""SPOT6 Cage Detection - QGIS Processing plugin (HP/QN)."""


def classFactory(iface):
    from .plugin import Spot6CageDetectionPlugin
    return Spot6CageDetectionPlugin(iface)
