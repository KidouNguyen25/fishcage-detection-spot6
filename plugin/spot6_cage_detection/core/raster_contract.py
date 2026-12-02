"""Input semantics shared by the public segmented-raster processing step."""

from __future__ import annotations


class SegmentedRasterContractError(ValueError):
    """The supplied raster cannot be interpreted as discrete class labels."""


_INTEGER_DATA_TYPES = frozenset(
    {
        "Byte",
        "UInt16",
        "Int16",
        "UInt32",
        "Int32",
        "UInt64",
        "Int64",
    }
)


def validate_segmented_label_raster(*, raster_count: int, data_type_name: str) -> None:
    """Validate the minimum semantic contract for step 04 input.

    Step 04 consumes a discrete class-label raster, not imagery. A strict
    integer-only rule prevents a single-band continuous reflectance raster
    from being silently polygonized as if its pixel values were labels.
    """
    try:
        band_count = int(raster_count)
    except (TypeError, ValueError) as exc:
        raise SegmentedRasterContractError(
            "Step 04 expects a single-band segmented-label raster."
        ) from exc

    if band_count != 1:
        raise SegmentedRasterContractError(
            "Step 04 expects a single-band segmented-label raster; "
            f"received a {band_count}-band raster. Run the segmentation step first."
        )

    normalized_type = str(data_type_name or "").strip()
    if normalized_type not in _INTEGER_DATA_TYPES:
        supported = ", ".join(sorted(_INTEGER_DATA_TYPES))
        raise SegmentedRasterContractError(
            "Step 04 expects an integer segmented-label raster; "
            f"received {normalized_type or 'an unknown'} data type "
            f"(supported: {supported})."
        )
