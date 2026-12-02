"""Small, dependency-free contract shared by the provider and release builder."""

from __future__ import annotations

from copy import deepcopy

RELEASE_VERSION = "0.6.0"
AUTHOR = "Nguyễn Đức Toàn"

EDITION_TRADITIONAL = "traditional"
EDITION_AI = "ai"
EDITION_DEVELOPMENT = "development"

_LEGACY_IDENTITY = {
    "parallel": False,
    "plugin_id": "spot6_cage_detection",
    "provider_id": "spot6cage",
    "data_dir_name": "SPOT6CageDetection",
    "menu_name": "SPOT6 Cage Detection",
    "display_name": "SPOT6 Cage Detection",
    "app_name": "SPOT6 Cage Detection",
    "registry_key": "Software\\SPOT6CageDetection",
    "app_id": "{6E46C72B-A9D4-438B-AF6F-864A08F251F4}",
}

_PARALLEL_IDENTITIES = {
    EDITION_AI: {
        "parallel": True,
        "plugin_id": "spot6_cage_detection_ai",
        "provider_id": "spot6cage_ai",
        "data_dir_name": "SPOT6CageDetection-AI",
        "menu_name": "SPOT6 Cage Detection (AI)",
        "display_name": "SPOT6 Cage Detection (AI)",
        "app_name": "SPOT6 Cage Detection AI (Parallel)",
        "registry_key": "Software\\SPOT6CageDetectionAI",
        "app_id": "{34D8A3D1-4F61-4E8B-9C2E-7B5A1D6F83C4}",
    },
    EDITION_TRADITIONAL: {
        "parallel": True,
        "plugin_id": "spot6_cage_detection_traditional",
        "provider_id": "spot6cage_traditional",
        "data_dir_name": "SPOT6CageDetection-Traditional",
        "menu_name": "SPOT6 Cage Detection (Traditional)",
        "display_name": "SPOT6 Cage Detection (Traditional)",
        "app_name": "SPOT6 Cage Detection Traditional (Parallel)",
        "registry_key": "Software\\SPOT6CageDetectionTraditional",
        "app_id": "{F2D6C978-0E5E-4B5C-8D24-7C22B2DB9A11}",
    },
}

_ALL_ALGORITHMS = (
    (".algorithms.alg00_quick_run", "Spot6QuickRunAlgorithm"),
    (".algorithms.alg01_preflight", "Spot6PreflightAlgorithm"),
    (".algorithms.alg02_detect", "Spot6DetectAlgorithm"),
    (".algorithms.alg03_classify", "Spot6ClassifyAlgorithm"),
    (".algorithms.alg04_raster_to_vector", "Spot6RasterToVectorAlgorithm"),
    (".algorithms.alg05_split_area", "Spot6SplitByAreaAlgorithm"),
    (".algorithms.alg06_smooth", "Spot6SmoothAlgorithm"),
    (".algorithms.alg07_bbox_label", "Spot6BoundingBoxLabelAlgorithm"),
    (".algorithms.alg08_export_qc", "Spot6ExportQcAlgorithm"),
    (".algorithms.alg99_full_chain", "Spot6FullChainAlgorithm"),
)

_TRADITIONAL_ALGORITHMS = tuple(
    item
    for item in _ALL_ALGORITHMS
    if item[0]
    in {
        ".algorithms.alg01_preflight",
        ".algorithms.alg03_classify",
        ".algorithms.alg04_raster_to_vector",
        ".algorithms.alg05_split_area",
        ".algorithms.alg06_smooth",
        ".algorithms.alg07_bbox_label",
        ".algorithms.alg08_export_qc",
        ".algorithms.alg99_full_chain",
    }
)

_AI_ALGORITHMS = tuple(
    item
    for item in _ALL_ALGORITHMS
    if item[0]
    in {
        ".algorithms.alg00_quick_run",
        ".algorithms.alg01_preflight",
        ".algorithms.alg02_detect",
        ".algorithms.alg04_raster_to_vector",
        ".algorithms.alg05_split_area",
        ".algorithms.alg06_smooth",
        ".algorithms.alg07_bbox_label",
        ".algorithms.alg08_export_qc",
        ".algorithms.alg99_full_chain",
    }
)


def validate_edition(edition: str) -> str:
    value = str(edition).strip().lower()
    if value not in {EDITION_TRADITIONAL, EDITION_AI, EDITION_DEVELOPMENT}:
        raise ValueError(f"unknown SPOT6 edition: {edition!r}")
    return value


def identity_for_edition(edition: str, parallel: bool = False) -> dict[str, object]:
    """Return the immutable install identity for one release variant."""
    value = validate_edition(edition)
    if not parallel or value == EDITION_DEVELOPMENT:
        identity = deepcopy(_LEGACY_IDENTITY)
    else:
        identity = deepcopy(_PARALLEL_IDENTITIES[value])
    identity["edition"] = value
    return identity


def algorithms_for_edition(edition: str) -> tuple[tuple[str, str], ...]:
    value = validate_edition(edition)
    if value == EDITION_TRADITIONAL:
        return _TRADITIONAL_ALGORITHMS
    if value == EDITION_AI:
        return _AI_ALGORITHMS
    return _ALL_ALGORITHMS


def entry_modes_for_edition(edition: str) -> tuple[str, ...]:
    value = validate_edition(edition)
    if value == EDITION_TRADITIONAL:
        return ("traditional", "segmented")
    if value == EDITION_AI:
        return ("ai", "segmented")
    return ("ai", "segmented", "traditional")
