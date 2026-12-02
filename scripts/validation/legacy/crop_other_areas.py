from osgeo import gdal
gdal.UseExceptions()
SRC = r"D:\01_Projects\Qgis_debug\_validation\spot6\other\SPOT6_202112230253547_HaiPhong.tif"
OUTDIR = r"D:\01_Projects\Qgis_debug\_validation\spot6\other"

crops = {
    "areaA_topright_fan": (3288, 88, 1024, 1024),
    "areaB_bottom_leftshift": (1208, 3288, 1024, 1024),
    "areaC_leftmid_cluster": (88, 1088, 1024, 1024),
}

for name, (x, y, w, h) in crops.items():
    out = f"{OUTDIR}\\{name}.tif"
    gdal.Translate(out, SRC, srcWin=[x, y, w, h], format="GTiff",
                    creationOptions=["COMPRESS=DEFLATE"])
    print("wrote", out)
