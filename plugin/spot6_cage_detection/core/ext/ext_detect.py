"""Chay trong venv AI: tile raster + YOLO OBB + global NMS -> candidates.geojson.

In 'PROGRESS <pct>' de plugin cap nhat thanh tien trinh.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

# Mac dinh = ban dong bang V1 (configs/spot6_v1.yaml). Plugin luon truyen tham so
# xuong tu core/params.py; cac so o day chi la luoi an toan khi chay tay CLI.
V1_TILE_M = 768.0
V1_OVERLAP = 0.25
V1_CONF = 0.15
V1_NMS_IOU = 0.30
V1_MIN_VALID = 0.6


class ModelContractError(RuntimeError):
    """The selected weights do not state how their input pixels were prepared."""


def _validate_input_contract(spec: dict) -> None:
    if str(spec.get("channel_order", "")).lower() != "bgr":
        raise ModelContractError("preprocess channel_order phai la 'bgr'")
    if str(spec.get("resample", "")) != "INTER_CUBIC":
        raise ModelContractError("preprocess resample phai la 'INTER_CUBIC'")
    try:
        out_size = int(spec["out_size"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ModelContractError("preprocess out_size phai la so nguyen duong") from exc
    if out_size <= 0:
        raise ModelContractError("preprocess out_size phai la so nguyen duong")


def load_model_preprocess(weights: Path) -> dict:
    """Read the preprocessing contract frozen beside a release model."""
    path = Path(weights).with_name("model.json")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModelContractError(f"Khong doc duoc model.json cua weights: {path}: {exc}") from exc
    spec = doc.get("preprocess")
    if not isinstance(spec, dict) or not isinstance(spec.get("normalize"), dict):
        raise ModelContractError(
            f"model.json khong co preprocess contract: {path}. Tu choi chay voi pixel thô."
        )
    mode = str(spec["normalize"].get("mode", "")).lower()
    if mode not in {"none", "percentile"}:
        raise ModelContractError(f"preprocess normalize.mode khong duoc ho tro: {mode!r}")
    if mode == "percentile":
        for key in ("p_low", "p_high"):
            if key not in spec["normalize"]:
                raise ModelContractError(f"preprocess percentile thieu {key}: {path}")
    _validate_input_contract(spec)
    return spec


def apply_percentile_normalization(rgb, *, low, high):
    """Map RGB uint8 through the model's scene percentile range without mutating it."""
    import numpy as np

    span = np.maximum(np.asarray(high, dtype=np.float32) - np.asarray(low, dtype=np.float32), 1.0)
    normalized = (rgb.astype(np.float32) - np.asarray(low, dtype=np.float32)) / span * 255.0
    return np.clip(normalized, 0, 255).astype(np.uint8)


def prepare_model_input(rgb, preprocess: dict):
    """Convert normalized RGB tile into the exact BGR/cubic model input contract."""
    import cv2
    import numpy as np

    _validate_input_contract(preprocess)
    bgr = np.ascontiguousarray(rgb[:, :, ::-1])
    return cv2.resize(
        bgr,
        (int(preprocess["out_size"]), int(preprocess["out_size"])),
        interpolation=cv2.INTER_CUBIC,
    )


def scale_polygon_to_tile(poly_px, *, input_size: int, tile_width: float, tile_height: float):
    """Map model-input coordinates back to the original raster window pixels."""
    import numpy as np

    polygon = np.asarray(poly_px, dtype=np.float64).copy()
    polygon[:, 0] *= float(tile_width) / input_size
    polygon[:, 1] *= float(tile_height) / input_size
    return polygon


def scene_normalizer(src, preprocess: dict):
    """Return the model-specific RGB normalizer and a compact provenance record."""
    mode = preprocess["normalize"]["mode"]
    if mode == "none":
        return (lambda rgb: rgb), {"mode": "none"}

    import numpy as np

    normalize = preprocess["normalize"]
    sample_px = 2_000_000
    step = max(1, int(math.sqrt(src.width * src.height / sample_px)))
    sampled = src.read(
        [1, 2, 3], out_shape=(3, max(1, src.height // step), max(1, src.width // step))
    ).astype(np.float32)
    valid = sampled.sum(axis=0) > 0
    lum = sampled.mean(axis=0)
    roi = valid
    if normalize.get("roi", "valid") == "water":
        water = valid & (lum < float(normalize.get("water_max_lum", 140.0)))
        if water.mean() > 0.02:
            roi = water
    if not roi.any():
        raise ModelContractError("Khong co pixel hop le de tinh preprocessing percentile.")
    low = np.array(
        [np.percentile(sampled[index][roi], float(normalize["p_low"])) for index in range(3)],
        dtype=np.float32,
    )
    high = np.array(
        [np.percentile(sampled[index][roi], float(normalize["p_high"])) for index in range(3)],
        dtype=np.float32,
    )
    return (
        lambda rgb: apply_percentile_normalization(rgb, low=low, high=high),
        {
            "mode": "percentile",
            "roi_frac": round(float(roi.mean()), 4),
            "p_low": low.tolist(),
            "p_high": high.tolist(),
        },
    )


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--raster", required=True)
    p.add_argument("--weights", required=True)
    p.add_argument("--output", required=True, help="duong dan .geojson")
    p.add_argument("--tile-ground-m", type=float, default=V1_TILE_M)
    p.add_argument("--overlap", type=float, default=V1_OVERLAP)
    p.add_argument("--imgsz", type=int, default=1024)
    p.add_argument("--conf", type=float, default=V1_CONF)
    p.add_argument("--iou", type=float, default=0.5, help="IoU NMS trong chinh YOLO")
    p.add_argument("--nms-iou", type=float, default=V1_NMS_IOU, help="IoU gop tile toan cuc")
    p.add_argument("--device", default="cpu", choices=["cpu"])
    p.add_argument("--min-valid-frac", type=float, default=V1_MIN_VALID)
    return p.parse_args()


def polygon_nms(records, iou_thr, cell_m=200.0):
    """Gop trung lap giua cac tile.

    So sanh moi ung vien voi TAT CA ban da giu la O(N^2) va moi cap con goi
    shapely.intersection - mot canh SPOT6 vai nghin ung vien la tac. Chia luoi
    khong gian truoc, chi so sanh trong 9 o lan can.
    """
    records = sorted(records, key=lambda r: r["conf"], reverse=True)
    kept = []
    buckets = {}
    for rec in records:
        geom = rec["geometry"]
        minx, miny, maxx, maxy = geom.bounds
        keys = {
            (ix, iy)
            for ix in range(int(minx // cell_m), int(maxx // cell_m) + 1)
            for iy in range(int(miny // cell_m), int(maxy // cell_m) + 1)
        }
        near = []
        for kx, ky in keys:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    near += buckets.get((kx + dx, ky + dy), [])
        dup = False
        for idx in set(near):
            g2 = kept[idx]["geometry"]
            inter = geom.intersection(g2).area
            if inter <= 0:
                continue
            iou = inter / (geom.area + g2.area - inter)
            if iou >= iou_thr or inter / min(geom.area, g2.area) >= 0.75:
                dup = True
                break
        if not dup:
            for key in keys:
                buckets.setdefault(key, []).append(len(kept))
            kept.append(rec)
    return kept


def main():
    args = parse_args()
    import rasterio
    from rasterio.windows import Window
    from shapely.geometry import Polygon
    from ultralytics import YOLO

    preprocess = load_model_preprocess(Path(args.weights))
    device = "cpu"
    print(f"device={device}", flush=True)
    model = YOLO(args.weights)
    with rasterio.open(args.raster) as src:
        normalize_rgb, normalization = scene_normalizer(src, preprocess)
        imgsz = int(preprocess.get("out_size", args.imgsz))
        px_m = src.res[0]
        tile_px = round(args.tile_ground_m / px_m)
        step = max(1, int(tile_px * (1.0 - args.overlap)))
        cols = max(1, math.ceil((src.width - tile_px) / step) + 1)
        rows = max(1, math.ceil((src.height - tile_px) / step) + 1)
        total = cols * rows
        print(
            f"tiles={total} tile_px={tile_px} conf={args.conf} nms={args.nms_iou} "
            f"preprocess={normalization['mode']} imgsz={imgsz}",
            flush=True,
        )

        has_alpha = src.count >= 4
        records = []
        done = 0
        for r in range(rows):
            for c in range(cols):
                done += 1
                x0 = min(c * step, max(0, src.width - tile_px))
                y0 = min(r * step, max(0, src.height - tile_px))
                win = Window(x0, y0, min(tile_px, src.width - x0), min(tile_px, src.height - y0))
                data = src.read(window=win)
                rgb = data[:3].transpose(1, 2, 0)
                valid = (data[3] > 0) if has_alpha else (rgb.sum(axis=2) > 0)
                if valid.mean() < args.min_valid_frac:
                    continue
                model_input = prepare_model_input(normalize_rgb(rgb), preprocess)
                res = model.predict(
                    model_input,
                    imgsz=imgsz,
                    conf=args.conf,
                    iou=args.iou,
                    device=device,
                    verbose=False,
                )[0]
                if res.obb is None or len(res.obb) == 0:
                    continue
                t = src.window_transform(win)
                for poly_px, cf in zip(
                    res.obb.xyxyxyxy.cpu().numpy(), res.obb.conf.cpu().numpy(), strict=False
                ):
                    poly_px = scale_polygon_to_tile(
                        poly_px,
                        input_size=imgsz,
                        tile_width=win.width,
                        tile_height=win.height,
                    )
                    margin = 4
                    on_edge = (
                        poly_px[:, 0].min() < margin
                        or poly_px[:, 1].min() < margin
                        or poly_px[:, 0].max() > win.width - margin
                        or poly_px[:, 1].max() > win.height - margin
                    )
                    pts = [t * (float(x), float(y)) for x, y in poly_px]
                    geom = Polygon(pts)
                    if not geom.is_valid or geom.area < 4.0:
                        continue
                    records.append(
                        {
                            "geometry": geom,
                            "conf": float(cf),
                            "tile": f"r{r}c{c}",
                            "on_edge": bool(on_edge),
                        }
                    )
            print(f"PROGRESS {100.0 * done / total:.1f}", flush=True)
        epsg = src.crs.to_epsg()

    non_edge = [x for x in records if not x["on_edge"]]
    edge = [x for x in records if x["on_edge"]]
    kept = polygon_nms(non_edge + edge, args.nms_iou)
    print(f"raw={len(records)} kept={len(kept)}", flush=True)

    feats = []
    for i, rec in enumerate(kept):
        feats.append(
            {
                "type": "Feature",
                "properties": {
                    "id": i + 1,
                    "conf": round(rec["conf"], 4),
                    "area_m2": round(rec["geometry"].area, 2),
                    "source_tile": rec["tile"],
                },
                "geometry": rec["geometry"].__geo_interface__,
            }
        )
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "crs": {"type": "name", "properties": {"name": f"urn:ogc:def:crs:EPSG::{epsg}"}},
                "features": feats,
            }
        ),
        encoding="utf-8",
    )
    print(f"wrote {out}", flush=True)


if __name__ == "__main__":
    main()
