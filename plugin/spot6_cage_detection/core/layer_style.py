"""Nap dau ra cua cong cu nhan dien vao du an, to dung mau.

Thuat toan Processing chay o LUONG PHU. Cham `QgsProject.instance()` tu do la treo hoac
sap QGIS, khong phai lau lau moi bi. Duong dung duy nhat la
`context.addLayerToLoadOnCompletion(...)`: QGIS tu nap o luong chinh khi thuat toan xong,
va `postProcessor` cua no cung chay o luong chinh nen to mau o day moi an toan.

Mau lay tu `review_core.DETECTION_STYLES` - cung mot bang voi bang duyet, khong dat so
rieng o day.
"""
from __future__ import annotations

import sys
from pathlib import Path

from qgis.core import (QgsFillSymbol, QgsProcessingContext, QgsProcessingLayerPostProcessorInterface)

DEFAULT_STYLE = ("#40e0ff", 0.3, True)


def detection_styles():
    """`review_core.DETECTION_STYLES`, hoac {} neu chua dong goi kem review_core."""
    here = Path(__file__).resolve()
    for base in (here.parent, here.parents[3] / "scripts"):
        if (base / "review_core.py").exists():
            if str(base) not in sys.path:
                sys.path.insert(0, str(base))
            try:
                import review_core
                return getattr(review_core, "DETECTION_STYLES", {})
            except ImportError:
                break
    return {}


def outline_symbol(color, width):
    return QgsFillSymbol.createSimple({"color": "0,0,0,0", "outline_color": color,
                                       "outline_width": str(width),
                                       "outline_style": "solid"})


class _Styler(QgsProcessingLayerPostProcessorInterface):
    """Giu tham chieu o cap module: QGIS khong giu ho, bi thu gom thi mat mau."""

    instances = []

    def __init__(self, color, width):
        super().__init__()
        self.color, self.width = color, width

    def postProcessLayer(self, layer, context, feedback):
        renderer = layer.renderer() if hasattr(layer, "renderer") else None
        if renderer is not None:
            renderer.setSymbol(outline_symbol(self.color, self.width))
            layer.triggerRepaint()


def load_on_completion(context, path, name, feedback=None):
    """Hen QGIS nap `path` thanh lop `name` khi thuat toan xong, to theo bang mau.

    Tra ve layer id da dang ky, hoac None neu khong mo duoc file.
    """
    from qgis.core import QgsVectorLayer

    layer = QgsVectorLayer(str(path), name, "ogr")
    if not layer.isValid():
        if feedback is not None:
            feedback.pushInfo(f"Khong mo duoc {path} de nap vao du an.")
        return None
    color, width, visible = detection_styles().get(name, DEFAULT_STYLE)
    styler = _Styler(color, width)
    _Styler.instances.append(styler)

    details = QgsProcessingContext.LayerDetails(name, context.project(), name)
    details.setPostProcessor(styler)
    context.temporaryLayerStore().addMapLayer(layer)
    context.addLayerToLoadOnCompletion(layer.id(), details)
    if feedback is not None:
        feedback.pushInfo(f"Se nap lop '{name}' vao du an (mau {color}).")
    return layer.id()
