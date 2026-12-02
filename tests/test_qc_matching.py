from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin" / "spot6_cage_detection"))

from core.qc_matching import optimal_iou_matching


def test_matching_maximizes_true_positives_before_total_iou():
    # Greedy picks (d0, r0)=0.90 and gets stuck with one TP. The optimal
    # assignment picks (d0, r1)=0.80 and (d1, r0)=0.85.
    matches = optimal_iou_matching(
        2,
        2,
        [(0, 0, 0.90), (0, 1, 0.80), (1, 0, 0.85)],
        0.30,
    )

    assert matches == [(0, 1, 0.80), (1, 0, 0.85)]


def test_matching_filters_below_threshold_and_enforces_one_to_one():
    matches = optimal_iou_matching(
        3,
        2,
        [(0, 0, 0.29), (1, 0, 0.70), (2, 0, 0.80), (2, 1, 0.60)],
        0.30,
    )

    assert len(matches) == 2
    assert len({match[0] for match in matches}) == 2
    assert len({match[1] for match in matches}) == 2
    assert all(match[2] >= 0.30 for match in matches)


def test_matching_handles_empty_inputs():
    assert optimal_iou_matching(0, 4, [], 0.30) == []
    assert optimal_iou_matching(4, 0, [], 0.30) == []


@pytest.mark.parametrize(
    ("detection_count", "reference_count", "edges", "threshold"),
    [
        (-1, 0, [], 0.3),
        (1, 1, [(1, 0, 0.5)], 0.3),
        (1, 1, [(0, 1, 0.5)], 0.3),
        (1, 1, [(0, 0, float("nan"))], 0.3),
        (1, 1, [], 1.1),
    ],
)
def test_matching_rejects_invalid_contract(
    detection_count, reference_count, edges, threshold
):
    with pytest.raises(ValueError):
        optimal_iou_matching(
            detection_count, reference_count, edges, threshold
        )
