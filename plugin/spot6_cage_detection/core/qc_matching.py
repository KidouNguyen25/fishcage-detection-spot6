"""Pure-Python one-to-one IoU matching used by SPOT6 QC reports."""

from __future__ import annotations

import math
from collections import defaultdict


def _hungarian_max(weights: list[list[float]]) -> list[tuple[int, int]]:
    """Return a maximum-weight rectangular assignment (rows, columns)."""
    if not weights or not weights[0]:
        return []
    row_count = len(weights)
    column_count = len(weights[0])
    if any(len(row) != column_count for row in weights):
        raise ValueError("weight matrix must be rectangular")

    transposed = row_count > column_count
    if transposed:
        matrix = [
            [weights[row][column] for row in range(row_count)]
            for column in range(column_count)
        ]
    else:
        matrix = weights

    n = len(matrix)
    m = len(matrix[0])
    # Hungarian algorithm for minimum cost; negate weights to maximize them.
    u = [0.0] * (n + 1)
    v = [0.0] * (m + 1)
    p = [0] * (m + 1)
    way = [0] * (m + 1)

    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        min_value = [math.inf] * (m + 1)
        used = [False] * (m + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = math.inf
            j1 = 0
            for j in range(1, m + 1):
                if used[j]:
                    continue
                current = -matrix[i0 - 1][j - 1] - u[i0] - v[j]
                if current < min_value[j]:
                    min_value[j] = current
                    way[j] = j0
                if min_value[j] < delta:
                    delta = min_value[j]
                    j1 = j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    min_value[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break

    assigned = [(p[j] - 1, j - 1) for j in range(1, m + 1) if p[j] != 0]
    if transposed:
        return [(column, row) for row, column in assigned]
    return assigned


def optimal_iou_matching(
    detection_count: int,
    reference_count: int,
    edges,
    iou_threshold: float,
) -> list[tuple[int, int, float]]:
    """Maximize valid match count first, then total IoU, without duplicate pairs.

    Edges are detection_index, reference_index, IoU tuples. Callers should use
    spatial indexing to keep this graph sparse. Independent connected components
    are assigned separately to avoid a scene-wide dense matrix.
    """
    detection_count = int(detection_count)
    reference_count = int(reference_count)
    threshold = float(iou_threshold)
    if detection_count < 0 or reference_count < 0:
        raise ValueError("feature counts cannot be negative")
    if not math.isfinite(threshold) or not 0.0 <= threshold <= 1.0:
        raise ValueError("IoU threshold must be between 0 and 1")

    edge_weights: dict[tuple[int, int], float] = {}
    for detection_index, reference_index, iou in edges:
        detection_index = int(detection_index)
        reference_index = int(reference_index)
        iou = float(iou)
        if not (0 <= detection_index < detection_count):
            raise ValueError("detection index is out of range")
        if not (0 <= reference_index < reference_count):
            raise ValueError("reference index is out of range")
        if not math.isfinite(iou) or not 0.0 <= iou <= 1.0:
            raise ValueError("IoU values must be finite and between 0 and 1")
        if iou >= threshold:
            key = (detection_index, reference_index)
            edge_weights[key] = max(iou, edge_weights.get(key, -math.inf))

    if not edge_weights:
        return []

    parent = list(range(detection_count + reference_count))

    def find(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def union(left: int, right: int) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    for detection_index, reference_index in edge_weights:
        union(detection_index, detection_count + reference_index)

    components: dict[int, list[tuple[int, int, float]]] = defaultdict(list)
    for (detection_index, reference_index), iou in edge_weights.items():
        components[find(detection_index)].append(
            (detection_index, reference_index, iou)
        )

    matches = []
    for component_edges in components.values():
        detections = sorted({edge[0] for edge in component_edges})
        references = sorted({edge[1] for edge in component_edges})
        detection_local = {value: index for index, value in enumerate(detections)}
        reference_local = {value: index for index, value in enumerate(references)}
        bonus = float(min(len(detections), len(references)) + 1)
        weights = [[0.0 for _ in references] for _ in detections]
        for detection_index, reference_index, iou in component_edges:
            weights[detection_local[detection_index]][reference_local[reference_index]] = (
                bonus + iou
            )

        for local_detection, local_reference in _hungarian_max(weights):
            detection_index = detections[local_detection]
            reference_index = references[local_reference]
            iou = edge_weights.get((detection_index, reference_index))
            if iou is not None:
                matches.append((detection_index, reference_index, iou))

    return sorted(matches, key=lambda match: (match[0], match[1]))
