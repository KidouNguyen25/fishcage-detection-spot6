from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from osgeo import gdal, osr
from qgis.core import QgsApplication, QgsRasterLayer


def main() -> int:
    plugin_parent = Path(sys.argv[1]).resolve()
    float_path = Path(sys.argv[2]).resolve()
    output_path = Path(sys.argv[3]).resolve()
    qgis_prefix = os.environ.get("QGIS_PREFIX_PATH")
    if qgis_prefix:
        sys.path.insert(0, str(Path(qgis_prefix) / "python" / "plugins"))
    sys.path.insert(0, str(plugin_parent))

    import processing
    from processing.core.Processing import Processing
    from spot6_cage_detection.plugin import Spot6CageDetectionPlugin

    app = QgsApplication([], False)
    app.initQgis()
    Processing.initialize()
    plugin = Spot6CageDetectionPlugin(None)
    plugin.initProcessing()

    driver = gdal.GetDriverByName("GTiff")
    dataset = driver.Create(str(float_path), 64, 64, 1, gdal.GDT_Float32)
    dataset.SetGeoTransform((100.0, 0.0001, 0.0, 20.0, 0.0, -0.0001))
    spatial_ref = osr.SpatialReference()
    spatial_ref.ImportFromEPSG(4326)
    dataset.SetProjection(spatial_ref.ExportToWkt())
    dataset.GetRasterBand(1).Fill(0.5)
    dataset.FlushCache()
    dataset = None

    raster = QgsRasterLayer(str(float_path), "float_labels", "gdal")
    rejected = False
    message = ""
    try:
        processing.run(
            "spot6cage:raster_to_vector",
            {"INPUT": raster, "OUTPUT": str(output_path)},
        )
    except Exception as exc:
        message = str(exc)
        rejected = "integer segmented-label" in message.lower()

    result = {
        "input": str(float_path),
        "datatype": "Float32",
        "rejected": rejected,
        "message": message,
        "output_created": output_path.exists(),
    }
    print(json.dumps(result, ensure_ascii=False))
    return 0 if rejected and not output_path.exists() else 1


if __name__ == "__main__":
    raise SystemExit(main())
