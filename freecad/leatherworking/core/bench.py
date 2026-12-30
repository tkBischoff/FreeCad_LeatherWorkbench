"""Bench aids for existing manufacturing marks."""

import math
from dataclasses import dataclass

from .paths import Line
from .patterns import StitchRow

_TOLERANCE_MM = 1e-9


@dataclass(frozen=True)
class IronPlan:
    placements: tuple[tuple[int, int], ...]
    leftover_holes: tuple[int, ...]


def plan_pricking_iron(row: StitchRow, *, teeth: int, pitch: float) -> IronPlan:
    """Return full placements as inclusive, one-based hole ranges without adding marks."""
    if type(teeth) is not int or teeth < 2:
        raise ValueError(f"{row.mark_id}: an iron must have at least two teeth")
    if not math.isfinite(pitch) or pitch <= 0:
        raise ValueError(f"{row.mark_id}: iron pitch must be finite and positive")
    segments = row.path.segments
    start, end = segments[0].start, segments[-1].end
    length = math.dist(start, end)
    if row.path.is_closed or not math.isfinite(length) or length <= 0:
        raise ValueError(f"{row.mark_id}: pricking iron requires a straight row")
    dx, dy = (end[0] - start[0]) / length, (end[1] - start[1]) / length
    travel = 0.0
    for segment in segments:
        expected_start = (start[0] + travel * dx, start[1] + travel * dy)
        travel += segment.length
        expected_end = (start[0] + travel * dx, start[1] + travel * dy)
        if (
            not isinstance(segment, Line)
            or math.dist(segment.start, expected_start) > _TOLERANCE_MM
            or math.dist(segment.end, expected_end) > _TOLERANCE_MM
        ):
            raise ValueError(f"{row.mark_id}: pricking iron requires a straight row")

    distances = tuple(row.distances())
    if any(abs(b - a - pitch) > _TOLERANCE_MM for a, b in zip(distances, distances[1:])):
        raise ValueError(f"{row.mark_id}: hole spacing does not match the iron pitch")
    placements = tuple(
        (start, start + teeth - 1) for start in range(1, len(distances) - teeth + 2, teeth - 1)
    )
    last = placements[-1][1] if placements else 0
    return IronPlan(placements, tuple(range(last + 1, len(distances) + 1)))
