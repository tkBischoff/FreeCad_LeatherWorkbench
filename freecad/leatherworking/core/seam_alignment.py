"""Rigid placement and endpoint gap checks for straight edge joins."""

from dataclasses import dataclass, field
import math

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
        cosine = sum((component / length) * normal for component, normal in zip(direction, frame.z_axis))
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
