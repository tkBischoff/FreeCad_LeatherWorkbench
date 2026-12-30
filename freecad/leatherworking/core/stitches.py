"""Stitch marks sampled by distance along a directed planar path."""

from collections.abc import Iterator
from itertools import count
import math

from .paths import Path, Point


def sample_stitch_row(
    path: Path, *, pitch: float, start_inset: float = 0, end_inset: float = 0
) -> Iterator[Point]:
    """Validate millimetre settings and yield XY points starting at start_inset.

    The far inset limits the row; a leftover distance shorter than the pitch
    does not create another stitch.
    """
    if not math.isfinite(pitch) or pitch <= 0:
        raise ValueError("Stitch pitch must be finite and positive")
    if any(not math.isfinite(inset) or inset < 0 for inset in (start_inset, end_inset)):
        raise ValueError("Stitch insets must be finite and nonnegative")
    limit = path.length - end_inset
    if start_inset > limit:
        raise ValueError("Stitch insets must not exceed the path length")

    return (
        path.point_at_distance(distance)
        for distance in _stitch_distances(start_inset, limit, pitch)
    )


def _stitch_distances(start: float, limit: float, pitch: float) -> Iterator[float]:
    yield start
    if start == limit:
        return

    previous = start
    for index in count(1):
        distance = start + index * pitch
        if distance <= previous:
            raise ValueError("Stitch pitch is too small to advance along the path")
        if distance >= limit:
            # Permit one floating-point step of overshoot at a nominal endpoint.
            if math.isfinite(distance) and distance <= math.nextafter(limit, math.inf):
                yield limit
            return
        yield distance
        previous = distance
