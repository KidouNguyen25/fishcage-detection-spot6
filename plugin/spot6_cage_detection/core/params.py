"""Tham so V1 dung chung cho ca plugin - MOT nguon duy nhat.

Truoc day alg02 (tile 384 m, conf 0.25), alg99 (384 m, conf 0.30) va ext_detect
(64 m, conf 0.25) moi cho moi bo mac dinh khac nhau, trong khi `configs/spot6_v1.yaml`
dong bang 768 m / conf 0.15 / NMS 0.30. Cung mot anh chay ba nut khac nhau ra ba ket
qua khac nhau. Module nay doc YAML V1 neu tim thay, neu khong thi dung ban dong bang
o duoi (phai giu khop voi YAML).
"""

from __future__ import annotations

import os
from pathlib import Path

from . import install_identity

# Ban dong bang V1 - giu KHOP voi configs/spot6_v1.yaml
FROZEN = {
    "tile_m": 768.0,  # 512 px @1.5 m
    "overlap": 0.25,
    "out_size": 1024,
    "min_valid_frac": 0.6,
    "conf": 0.15,
    "iou_nms": 0.30,
    "gsd_m": 1.5,
    "config_version": "spot6_v1(frozen-fallback)",
}

_ENV_VAR = "SPOT6_V1_CONFIG"


def config_path() -> Path | None:
    """Use the hash-managed config for releases; allow overrides only in developer trees."""
    release_data = os.environ.get("SPOT6_CAGE_DATA_DIR")
    if release_data:
        data_root = Path(release_data)
    else:
        local_base = Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share"))
        data_root = local_base / install_identity.DATA_DIR_NAME
    managed = data_root / "managed" / "spot6_model.yaml"
    installed = (data_root / "release_manifest.json").is_file() or (
        data_root / "recovery" / "data" / "release_manifest.json"
    ).is_file()
    if installed:
        return managed
    env = os.environ.get(_ENV_VAR)
    if env and Path(env).exists():
        return Path(env)
    if managed.is_file():
        return managed
    here = Path(__file__).resolve()
    candidates = [
        here.parent.parent / "configs" / "spot6_v1.yaml",  # ban dong goi kem plugin
        here.parents[3] / "configs" / "spot6_v1.yaml",  # <repo>/configs (cay nguon)
    ]
    for cand in candidates:
        if cand.exists():
            return cand
    return None


def v1_params() -> dict:
    """Tham so V1 + `source` cho biet lay tu dau (de ghi vao manifest chay)."""
    out = dict(FROZEN)
    path = config_path()
    if path is None:
        out["source"] = "frozen_fallback"
        return out
    try:
        import yaml
    except ImportError as exc:
        out["source"] = f"frozen_fallback (PyYAML unavailable: {exc})"
        return out

    try:
        cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        out["source"] = f"frozen_fallback (doc {path} loi: {exc})"
        return out
    tiling = cfg.get("tiling") or {}
    infer = cfg.get("infer") or {}
    raster = cfg.get("raster") or {}
    out.update(
        tile_m=float(tiling.get("tile_m", out["tile_m"])),
        overlap=float(tiling.get("overlap", out["overlap"])),
        out_size=int(tiling.get("out_size", out["out_size"])),
        min_valid_frac=float(tiling.get("min_valid_frac", out["min_valid_frac"])),
        conf=float(infer.get("conf", out["conf"])),
        iou_nms=float(infer.get("iou_nms", out["iou_nms"])),
        gsd_m=float(raster.get("gsd_m", out["gsd_m"])),
        config_version=str((cfg.get("version") or {}).get("config") or "spot6_v1"),
        source=str(path),
    )
    return out


def demo():
    p = v1_params()
    assert p["tile_m"] >= 60.0 and 0.0 < p["conf"] < 1.0 and 0.0 < p["iou_nms"] < 1.0
    assert 0.0 <= p["overlap"] < 1.0
    print("params ok:", {k: p[k] for k in ("tile_m", "conf", "iou_nms", "source")})


if __name__ == "__main__":
    demo()
