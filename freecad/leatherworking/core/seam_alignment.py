"""Rigid placement for straight seams and gap inspection for placed seams."""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import groupby

from .paths import Point
from .patterns import AlignmentMark
from .transforms import Frame, RigidTransform, Vector3


@dataclass(frozen=True)
class StraightSeam:
    """Directed, nonzero 3D seam in mm, with a perpendicular face normal."""

    start: Vector3
    end: Vector3
    normal: Vector3
    length: float = field(init=False)
    _frame: Frame = field(init=False, repr=False)

    def __post_init__(self) -> None:
        length = math.dist(self.start, self.end)
        if not 0 < length < math.inf:
            raise ValueError("Straight seam length must be finite and positive")
        x0, y0, z0 = self.start
        x1, y1, z1 = self.end
        direction = (x1 - x0, y1 - y0, z1 - z0)
        frame = Frame(self.start, direction, self.normal)
        cosine = sum(
            (component / length) * normal for component, normal in zip(direction, frame.z_axis)
        )
        if abs(cosine) > 1e-12:
            raise ValueError("Seam face normal must be perpendicular to the span")
        object.__setattr__(self, "length", length)
        object.__setattr__(self, "_frame", frame)


def align_straight_seam(
    fixed: StraightSeam,
    moving: StraightSeam,
    *,
    angle: float,
    reverse_moving: bool,
    tolerance: float,
) -> RigidTransform:
    """Anchor a moving seam to a fixed one without changing either length.

    At zero angle the normals agree. Positive radians rotate the moving
    normal by the right-hand rule about the fixed start-to-end direction.
    If reversed, the moving end is anchored to the fixed start.
    """
    if not math.isfinite(angle):
        raise ValueError("Seam angle must be finite")
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("Seam length tolerance must be finite and nonnegative")
    if abs(fixed.length - moving.length) > tolerance:
        raise ValueError(
            f"Fixed seam ({fixed.length:g} mm) and moving seam ({moving.length:g} mm) "
            f"differ by more than {tolerance:g} mm"
        )

    source = moving._frame
    if reverse_moving:
        x, y, z = source.x_axis
        source = Frame(moving.end, (-x, -y, -z), source.z_axis)

    hinge = fixed._frame
    cosine, sine = math.cos(angle), math.sin(angle)
    yz_x, yz_y, yz_z = hinge.y_axis
    nx, ny, nz = hinge.z_axis
    target_normal = (
        cosine * nx - sine * yz_x,
        cosine * ny - sine * yz_y,
        cosine * nz - sine * yz_z,
    )
    return RigidTransform.between(source, Frame(fixed.start, hinge.x_axis, target_normal))


def seam_endpoint_gaps(
    fixed: StraightSeam, placed: StraightSeam, *, reverse_moving: bool
) -> tuple[float, float]:
    """Measure gaps in mm at the fixed start and end, without placing anything."""
    first, last = (placed.end, placed.start) if reverse_moving else (placed.start, placed.end)
    gaps = math.dist(fixed.start, first), math.dist(fixed.end, last)
    if not all(math.isfinite(gap) for gap in gaps):
        raise ValueError("Seam endpoint gaps must be finite")
    return gaps


@dataclass(frozen=True)
class PunchPairCheck:
    """World positions and millimetre gap for one pair in seam order."""

    first: Vector3
    second: Vector3
    gap: float
    outside_tolerance: bool


def inspect_punch_pairs(
    pairs: Sequence[tuple[Point, Point]],
    first_pose: RigidTransform,
    second_pose: RigidTransform,
    *,
    tolerance: float,
) -> tuple[PunchPairCheck, ...]:
    """Measure existing XY correspondences without changing their order or poses."""
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("Punch gap tolerance must be finite and nonnegative")
    if not pairs:
        raise ValueError("Provide at least one punch pair to inspect")
    checks = []
    for index, (first, second) in enumerate(pairs, start=1):
        a = first_pose.apply_point((*first, 0))
        b = second_pose.apply_point((*second, 0))
        gap = math.dist(a, b)
        if not math.isfinite(gap):
            raise ValueError(f"Punch pair {index}: gap must be finite")
        checks.append(PunchPairCheck(a, b, gap, gap > tolerance))
    return tuple(checks)


@dataclass(frozen=True)
class PunchGapRun:
    first_pair: int
    last_pair: int
    worst_pair: int
    worst_gap: float


def summarize_punch_gaps(checks: Sequence[PunchPairCheck]) -> tuple[PunchGapRun, ...]:
    """Report one-based failing runs in original seam order."""
    runs = []
    for outside, group in groupby(
        enumerate(checks, start=1), key=lambda entry: entry[1].outside_tolerance
    ):
        if outside:
            failures = list(group)
            worst_index, worst = max(failures, key=lambda entry: entry[1].gap)
            runs.append(PunchGapRun(failures[0][0], failures[-1][0], worst_index, worst.gap))
    return tuple(runs)


@dataclass(frozen=True)
class SeamOrientationCheck:
    seam_id: str
    first_mark_id: str
    second_mark_id: str
    first_pair: int
    second_pair: int

    @property
    def matches(self) -> bool:
        return self.first_pair == self.second_pair


def check_seam_orientation(
    seam_id: str,
    pairs: Sequence[tuple[Point, Point]],
    *,
    registration: tuple[AlignmentMark, AlignmentMark] | None = None,
    tolerance: float,
) -> SeamOrientationCheck | None:
    """Compare designated local marks against existing one-based punch pair numbers."""
    if not seam_id.strip():
        raise ValueError("Seam ID must not be blank")
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError(f"{seam_id}: registration tolerance must be finite and nonnegative")
    if registration is None:
        return None

    def pair_number(mark: AlignmentMark, side: int) -> int:
        matches = [
            index
            for index, pair in enumerate(pairs, start=1)
            if math.dist(pair[side], mark.center) <= tolerance
        ]
        if len(matches) != 1:
            problem = "no punch" if not matches else "more than one punch"
            raise ValueError(
                f"{seam_id}, Side {'AB'[side]}: registration mark {mark.mark_id!r} matches {problem}"
            )
        return matches[0]

    first, second = registration
    return SeamOrientationCheck(
        seam_id, first.mark_id, second.mark_id, pair_number(first, 0), pair_number(second, 1)
    )
