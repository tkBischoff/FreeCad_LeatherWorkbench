"""Right-handed rigid transforms for preview geometry, in mm and radians."""

import math
from dataclasses import dataclass

Vector3 = tuple[float, float, float]
_PARALLEL_TOLERANCE = 1e-12


def _finite(vector: Vector3, label: str) -> Vector3:
    if not all(math.isfinite(value) for value in vector):
        raise ValueError(f"{label} must have finite coordinates")
    return vector


def _unit(vector: Vector3, label: str) -> Vector3:
    x, y, z = _finite(vector, label)
    scale = max(abs(x), abs(y), abs(z))
    if scale == 0:
        raise ValueError(f"{label} must be nonzero")
    x, y, z = x / scale, y / scale, z / scale
    length = math.hypot(x, y, z)
    return x / length, y / length, z / length


def _cross(a: Vector3, b: Vector3) -> Vector3:
    ax, ay, az = a
    bx, by, bz = b
    return ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx


def _dot(a: Vector3, b: Vector3) -> float:
    ax, ay, az = a
    bx, by, bz = b
    return ax * bx + ay * by + az * bz


def _add(a: Vector3, b: Vector3) -> Vector3:
    return a[0] + b[0], a[1] + b[1], a[2] + b[2]


@dataclass(frozen=True, init=False)
class Frame:
    """Orthonormal frame with Z along normal and X along projected direction.

    The direction need not lie in the plane, but the sine of its angle to the
    normal must exceed 1e-12 in magnitude.
    """

    origin: Vector3
    x_axis: Vector3
    y_axis: Vector3
    z_axis: Vector3

    def __init__(self, origin: Vector3, direction: Vector3, normal: Vector3) -> None:
        _finite(origin, "Frame origin")
        z_axis = _unit(normal, "Frame normal")
        side = _cross(z_axis, _unit(direction, "Frame direction"))
        if math.hypot(*side) <= _PARALLEL_TOLERANCE:
            raise ValueError("Frame direction must not be parallel to the normal")
        y_axis = _unit(side, "Frame Y axis")
        object.__setattr__(self, "origin", origin)
        object.__setattr__(self, "x_axis", _cross(y_axis, z_axis))
        object.__setattr__(self, "y_axis", y_axis)
        object.__setattr__(self, "z_axis", z_axis)


@dataclass(frozen=True)
class RigidTransform:
    """Map points and directions expressed in standard XYZ into a frame."""

    frame: Frame

    @classmethod
    def between(cls, source: Frame, target: Frame) -> "RigidTransform":
        """Map geometry on the source frame to matching coordinates on the target."""
        return cls(target).compose(cls(source).inverse())

    @classmethod
    def around_axis(cls, start: Vector3, end: Vector3, *, angle: float) -> "RigidTransform":
        """Rotate about the directed hinge from start to end by signed radians."""
        if not math.isfinite(angle):
            raise ValueError("Fold angle must be finite")
        x0, y0, z0 = _finite(start, "Fold axis start")
        x1, y1, z1 = _finite(end, "Fold axis end")
        axis = _unit((x1 - x0, y1 - y0, z1 - z0), "Fold axis")
        cosine, sine = math.cos(angle), math.sin(angle)

        def rotate(vector: Vector3) -> Vector3:
            x, y, z = vector
            ax, ay, az = axis
            cx, cy, cz = _cross(axis, vector)
            parallel = (1 - cosine) * _dot(axis, vector)
            return (
                cosine * x + sine * cx + parallel * ax,
                cosine * y + sine * cy + parallel * ay,
                cosine * z + sine * cz + parallel * az,
            )

        # Translate by p - R(p) so rotation leaves the hinge anchor p fixed.
        rx, ry, rz = rotate(start)
        return cls(
            Frame(
                (x0 - rx, y0 - ry, z0 - rz),
                rotate((1, 0, 0)),
                rotate((0, 0, 1)),
            )
        )

    def apply_point(self, point: Vector3) -> Vector3:
        """Apply rotation and translation to a point."""
        rotated = self.apply_direction(point)
        return _finite(_add(rotated, self.frame.origin), "Transformed point")

    def apply_direction(self, direction: Vector3) -> Vector3:
        """Apply rotation only; preserve the direction's magnitude."""
        _finite(direction, "Direction")
        x, y, z = self.frame.x_axis, self.frame.y_axis, self.frame.z_axis
        rotated = (
            _dot((x[0], y[0], z[0]), direction),
            _dot((x[1], y[1], z[1]), direction),
            _dot((x[2], y[2], z[2]), direction),
        )
        return _finite(rotated, "Transformed direction")

    def compose(self, before: "RigidTransform") -> "RigidTransform":
        """Return a transform that applies before, then self."""
        return RigidTransform(
            Frame(
                self.apply_point(before.frame.origin),
                self.apply_direction(before.frame.x_axis),
                self.apply_direction(before.frame.z_axis),
            )
        )

    def inverse(self) -> "RigidTransform":
        """Undo this rotation and translation."""
        frame = self.frame
        x, y, z = frame.x_axis, frame.y_axis, frame.z_axis
        origin = (-_dot(x, frame.origin), -_dot(y, frame.origin), -_dot(z, frame.origin))
        return RigidTransform(Frame(origin, (x[0], y[0], z[0]), (x[2], y[2], z[2])))


def align_flat_faces(fixed: Frame, moving: Frame, *, spacing: float = 0) -> RigidTransform:
    """Align the X reference directions and oppose the outward Z normals.

    Place the moving origin spacing millimetres along the fixed outward
    normal from the fixed origin. This computes placement, not face overlap.
    """
    if not math.isfinite(spacing) or spacing < 0:
        raise ValueError("Face spacing must be finite and nonnegative")
    nx, ny, nz = fixed.z_axis
    anchor = _add(fixed.origin, (spacing * nx, spacing * ny, spacing * nz))
    target = Frame(anchor, fixed.x_axis, (-nx, -ny, -nz))
    return RigidTransform.between(moving, target)
