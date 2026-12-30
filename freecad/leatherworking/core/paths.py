"""Directed planar geometry in millimetres, independent of FreeCAD.

Construct a Line from two XY points, an Arc from a centre, radius, start
angle and signed sweep, or a Path from an ordered tuple of segments.
Angles are in radians; positive sweeps turn counterclockwise in XY.
Each exposes length and point_at_distance() over the inclusive range
from zero to its length. Invalid geometry and distances raise ValueError.
"""

from bisect import bisect_left
from dataclasses import dataclass, field
import math


Point = tuple[float, float]
_JOIN_TOLERANCE_MM = 1e-9


def _validate_point(point: Point) -> None:
    x, y = point
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError("Point coordinates must be finite")


def _validate_length(length: float, description: str) -> None:
    if not math.isfinite(length) or length <= 0:
        raise ValueError(f"{description} length must be finite and positive")


def _validate_distance(distance: float, length: float) -> None:
    if not 0 <= distance <= length:
        raise ValueError(f"Distance must be between 0 and {length} mm inclusive")


@dataclass(frozen=True)
class Line:
    start: Point
    end: Point
    length: float = field(init=False)

    def __post_init__(self) -> None:
        _validate_point(self.start)
        _validate_point(self.end)
        length = math.dist(self.start, self.end)
        _validate_length(length, "Line")
        object.__setattr__(self, "length", length)

    def point_at_distance(self, distance: float) -> Point:
        _validate_distance(distance, self.length)
        if distance == self.length:
            return self.end
        x0, y0 = self.start
        x1, y1 = self.end
        fraction = distance / self.length
        return x0 + (x1 - x0) * fraction, y0 + (y1 - y0) * fraction


@dataclass(frozen=True)
class Arc:
    center: Point
    radius: float
    start_angle: float
    sweep: float
    length: float = field(init=False)

    def __post_init__(self) -> None:
        _validate_point(self.center)
        if not math.isfinite(self.radius) or self.radius <= 0:
            raise ValueError("Arc radius must be finite and positive")
        if not math.isfinite(self.start_angle):
            raise ValueError("Arc start angle must be finite")
        if not 0 < abs(self.sweep) <= math.tau:
            raise ValueError("Arc sweep must be nonzero and at most one full turn")
        length = self.radius * abs(self.sweep)
        _validate_length(length, "Arc")
        object.__setattr__(self, "length", length)
        _validate_point(self.start)
        _validate_point(self.end)

    @property
    def start(self) -> Point:
        return self._point_at_fraction(0)

    @property
    def end(self) -> Point:
        return self._point_at_fraction(1)

    def _point_at_fraction(self, fraction: float) -> Point:
        x, y = self.center
        angle = math.remainder(self.start_angle, math.tau) + self.sweep * fraction
        return x + self.radius * math.cos(angle), y + self.radius * math.sin(angle)

    def point_at_distance(self, distance: float) -> Point:
        _validate_distance(distance, self.length)
        point = self._point_at_fraction(distance / self.length)
        _validate_point(point)
        return point


@dataclass(frozen=True)
class Path:
    """Nonempty path whose successive endpoints meet within 1e-9 mm."""

    segments: tuple[Line | Arc, ...]
    _end_distances: tuple[float, ...] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if not self.segments:
            raise ValueError("Path must have at least one segment")

        end_distances = []
        total = 0.0
        previous = None
        for index, segment in enumerate(self.segments, start=1):
            if previous is not None and math.dist(previous.end, segment.start) > _JOIN_TOLERANCE_MM:
                raise ValueError(f"Path is discontinuous before segment {index}")
            end = total + segment.length
            if not math.isfinite(end) or end <= total:
                raise ValueError(f"Path distance is not representable at segment {index}")
            end_distances.append(end)
            total = end
            previous = segment
        object.__setattr__(self, "_end_distances", tuple(end_distances))

    @property
    def length(self) -> float:
        return self._end_distances[-1]

    @property
    def is_closed(self) -> bool:
        return math.dist(self.segments[0].start, self.segments[-1].end) <= _JOIN_TOLERANCE_MM

    def point_at_distance(self, distance: float) -> Point:
        _validate_distance(distance, self.length)
        index = bisect_left(self._end_distances, distance)
        segment = self.segments[index]
        if distance == self._end_distances[index]:
            return segment.end
        start = self._end_distances[index - 1] if index else 0.0
        return segment.point_at_distance(distance - start)
