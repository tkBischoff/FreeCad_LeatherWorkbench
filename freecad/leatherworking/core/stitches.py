"""Stitch marks sampled by distance along a directed planar path."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from fractions import Fraction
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
    distances = pitch_distances(path, pitch=pitch, start_inset=start_inset, end_inset=end_inset)
    return (path.point_at_distance(distance) for distance in distances)


def pitch_distances(
    path: Path, *, pitch: float, start_inset: float = 0, end_inset: float = 0
) -> Iterator[float]:
    """Return absolute path distances using the fixed-pitch row policy."""
    if not math.isfinite(pitch) or pitch <= 0:
        raise ValueError("Stitch pitch must be finite and positive")
    if any(not math.isfinite(inset) or inset < 0 for inset in (start_inset, end_inset)):
        raise ValueError("Stitch insets must be finite and nonnegative")
    limit = path.length - end_inset
    if start_inset > limit:
        raise ValueError("Stitch insets must not exceed the path length")

    return _stitch_distances(start_inset, limit, pitch)


def loop_pitch_travel(path: Path, *, pitch: float) -> Iterator[float]:
    """Return travel from a closed row's datum, excluding the return trip endpoint."""
    if not path.is_closed:
        raise ValueError("Loop stitches require a closed path")
    if not math.isfinite(pitch) or pitch <= 0:
        raise ValueError("Stitch pitch must be finite and positive")
    return _stitch_distances(0, path.length, pitch, include_limit=False)


def _stitch_distances(
    start: float, limit: float, pitch: float, *, include_limit: bool = True,
) -> Iterator[float]:
    yield start
    if start == limit:
        return

    cutoff = limit if include_limit else math.nextafter(limit, -math.inf)
    previous = start
    for index in count(1):
        distance = start + index * pitch
        if distance <= previous:
            raise ValueError("Stitch pitch is too small to advance along the path")
        if distance >= cutoff:
            # Permit one floating-point step of overshoot at a nominal endpoint.
            if include_limit and math.isfinite(distance) and distance <= math.nextafter(limit, math.inf):
                yield limit
            return
        yield distance
        previous = distance


@dataclass(frozen=True)
class SeamSpan:
    """Named, directed interval given by absolute path distances in mm."""

    name: str
    path: Path
    start: float
    end: float

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("A seam span must have a name")
        if not (0 <= self.start <= self.path.length and 0 <= self.end <= self.path.length):
            raise ValueError(f"{self.name}: seam endpoints must lie on the source path")
        if self.start == self.end:
            raise ValueError(f"{self.name}: seam endpoints must be distinct")

    @property
    def length(self) -> float:
        return abs(self.end - self.start)


@dataclass(frozen=True)
class StitchCountOption:
    count: int
    first_pitch: float
    second_pitch: float


def feasible_stitch_counts(
    first: SeamSpan, second: SeamSpan, *, min_pitch: float, max_pitch: float, tolerance: float,
) -> Iterator[StitchCountOption]:
    """List ascending shared counts whose reported pitches are in the inclusive mm interval."""
    _validate_seam_lengths(first, second, tolerance)
    if not (0 < min_pitch <= max_pitch < math.inf):
        raise ValueError("Pitch range must be finite, positive and ordered")
    a, b = Fraction(first.length), Fraction(second.length)
    # Include exact ratios that round to a boundary; check midpoint ties on conversion.
    lower = (Fraction(math.nextafter(min_pitch, 0)) + Fraction(min_pitch)) / 2
    upper = Fraction(max_pitch)
    next_pitch = math.nextafter(max_pitch, math.inf)
    if math.isfinite(next_pitch):
        upper = (upper + Fraction(next_pitch)) / 2
    min_gaps = max(1, math.ceil(max(a, b) / upper))
    max_gaps = math.floor(min(a, b) / lower)

    def options() -> Iterator[StitchCountOption]:
        for gaps in range(min_gaps, max_gaps + 1):
            first_pitch, second_pitch = float(a / gaps), float(b / gaps)
            if min_pitch <= min(first_pitch, second_pitch) and max(first_pitch, second_pitch) <= max_pitch:
                yield StitchCountOption(gaps + 1, first_pitch, second_pitch)

    return options()


def _validate_seam_lengths(first: SeamSpan, second: SeamSpan, tolerance: float) -> None:
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("Seam tolerance must be finite and nonnegative")
    if abs(first.length - second.length) > tolerance:
        raise ValueError(
            f"Seam span lengths differ by more than {tolerance:g} mm: "
            f"{first.name} ({first.length:g} mm), {second.name} ({second.length:g} mm)"
        )


def pair_seam_stitches(
    first: SeamSpan,
    second: SeamSpan,
    *,
    stitch_count: int,
    reverse_second: bool,
    tolerance: float,
    first_manual: Sequence[float] | None = None,
    second_manual: Sequence[float] | None = None,
) -> tuple[tuple[Point, Point], ...]:
    """Return pairs of local XY marks without changing either source path.

    Generate evenly spaced marks including both endpoints for a side without
    manual marks. Supply manual marks as absolute path distances in the span's
    original direction, even when reversing correspondence. Manual marks are
    kept only if the count, endpoints, and paired travel from each selected
    start agree within the absolute tolerance in mm (count must match exactly).
    """
    if type(stitch_count) is not int or stitch_count < 2:
        raise ValueError("Seam stitch count must be an integer of at least two")
    _validate_seam_lengths(first, second, tolerance)

    first_positions = _seam_positions(first, stitch_count, tolerance, first_manual)
    second_positions = _seam_positions(second, stitch_count, tolerance, second_manual)
    second_start = second.start
    if reverse_second:
        second_positions = second_positions[::-1]
        second_start = second.end

    if first_manual is not None or second_manual is not None:
        for index, (a, b) in enumerate(zip(first_positions, second_positions), start=1):
            if abs(abs(a - first.start) - abs(b - second_start)) > tolerance:
                raise ValueError(
                    f"{first.name} and {second.name}: stitch {index} "
                    f"travel distances differ by more than {tolerance:g} mm"
                )

    return tuple(
        (first.path.point_at_distance(a), second.path.point_at_distance(b))
        for a, b in zip(first_positions, second_positions)
    )


def _seam_positions(
    span: SeamSpan, stitch_count: int, tolerance: float, manual: Sequence[float] | None
) -> tuple[float, ...]:
    if manual is None:
        delta = span.end - span.start
        positions = (
            span.start,
            *(span.start + delta * (index / (stitch_count - 1))
              for index in range(1, stitch_count - 1)),
            span.end,
        )
    else:
        positions = tuple(manual)
        if len(positions) != stitch_count:
            raise ValueError(f"{span.name}: expected {stitch_count} manual stitch marks")
        low, high = sorted((span.start, span.end))
        if any(not low <= position <= high for position in positions):
            raise ValueError(f"{span.name}: manual stitch marks must lie within the seam span")
        if abs(positions[0] - span.start) > tolerance or abs(positions[-1] - span.end) > tolerance:
            raise ValueError(f"{span.name}: manual stitch endpoints do not match the seam span")

    direction = 1 if span.start < span.end else -1
    if any((b - a) * direction <= 0 for a, b in zip(positions, positions[1:])):
        raise ValueError(f"{span.name}: stitch marks must be distinct and in span order")
    return positions
