"""Rest-space landmarks and piecewise-linear preview positions, without CAD topology."""

import math
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction

from .paths import Point
from .patterns import Face, PatternInstance
from .transforms import Vector3

type Triangle = tuple[int, int, int]
_LOCAL_TOLERANCE = 1e-12


def _basis(a: Point, b: Point, c: Point) -> tuple[Point, Point, float, float]:
    ux, uy = b[0] - a[0], b[1] - a[1]
    vx, vy = c[0] - a[0], c[1] - a[1]
    scale = max(abs(ux), abs(uy), abs(vx), abs(vy))
    if not 0 < scale < math.inf:
        raise ValueError("Rest triangle has no finite coordinate extent")
    ux, uy, vx, vy = ux / scale, uy / scale, vx / scale, vy / scale
    det = ux * vy - uy * vx
    if det <= _LOCAL_TOLERANCE:
        raise ValueError("Rest triangle must be nondegenerate and counterclockwise")
    return (ux, uy), (vx, vy), scale, det


@dataclass(frozen=True)
class RestMesh:
    """Host-supplied triangulation; cutout loops list vertex indices without a repeated start."""

    vertices: tuple[Point, ...]
    triangles: tuple[Triangle, ...]
    positive_face: Face
    cutout_loops: tuple[tuple[int, ...], ...] = ()

    def __post_init__(self) -> None:
        if self.positive_face not in ("grain", "flesh"):
            raise ValueError("Positive mesh face must be grain or flesh")
        if not self.triangles or not all(
            math.isfinite(v) for point in self.vertices for v in point
        ):
            raise ValueError("Rest mesh requires triangles and finite XY vertices")
        edges: Counter[tuple[int, int]] = Counter()
        for number, (i, j, k) in enumerate(self.triangles, 1):
            if any(type(idx) is not int or not 0 <= idx < len(self.vertices) for idx in (i, j, k)):
                raise ValueError(f"Rest triangle {number}: vertex index is out of range")
            try:
                _basis(self.vertices[i], self.vertices[j], self.vertices[k])
            except ValueError as error:
                raise ValueError(f"Rest triangle {number}: {error}") from error
            for a, b in ((i, j), (j, k), (k, i)):
                if edges[a, b]:
                    raise ValueError(f"Rest triangle {number}: edge has inconsistent adjacency")
                edges[a, b] += 1
        claimed: set[tuple[int, int]] = set()
        for loop in self.cutout_loops:
            if len(loop) < 3 or len(set(loop)) != len(loop):
                raise ValueError("Cutout loop needs at least three distinct vertex indices")
            forward = bool(edges[loop[0], loop[1]])
            for a, b in zip(loop, (*loop[1:], loop[0])):
                edge = (min(a, b), max(a, b))
                if edge in claimed or edges[a, b] + edges[b, a] != 1:
                    raise ValueError("Cutout loop must use unshared mesh boundary edges")
                if bool(edges[a, b]) != forward:
                    raise ValueError("Cutout loop must follow a consistent mesh boundary")
                claimed.add(edge)

            # With material on the left (CCW triangles), a hole turns clockwise
            # at its leftmost, then lowest, corner. Test that one turn exactly.
            corner = min(range(len(loop)), key=lambda i: self.vertices[loop[i]])
            ax, ay = map(Fraction, self.vertices[loop[corner - 1]])
            bx, by = map(Fraction, self.vertices[loop[corner]])
            cx, cy = map(Fraction, self.vertices[loop[(corner + 1) % len(loop)]])
            turn = (bx - ax) * (cy - by) - (by - ay) * (cx - bx)
            if (turn if forward else -turn) >= 0:
                raise ValueError("Cutout loop must enclose a hole, not material")


@dataclass(frozen=True)
class MeshedPanel:
    instance: PatternInstance
    mesh: RestMesh

    def bind(self, landmark_id: str, point: Point) -> "BoundLandmark":
        """Bind in XY; on a shared edge choose the first containing triangle."""
        if not landmark_id.strip() or not all(map(math.isfinite, point)):
            raise ValueError(f"{self.instance.instance_id}: landmark requires an ID and finite XY")
        for triangle in self.mesh.triangles:
            a, b, c = (self.mesh.vertices[i] for i in triangle)
            (ux, uy), (vx, vy), scale, det = _basis(a, b, c)
            dx, dy = (point[0] - a[0]) / scale, (point[1] - a[1]) / scale
            u, v = (dx * vy - dy * vx) / det, (ux * dy - uy * dx) / det
            w = 1 - u - v
            if all(-_LOCAL_TOLERANCE <= value <= 1 + _LOCAL_TOLERANCE for value in (w, u, v)):
                weights = tuple(max(0.0, value) for value in (w, u, v))
                total = sum(weights)
                return BoundLandmark(
                    self,
                    landmark_id,
                    point,
                    triangle,
                    (weights[0] / total, weights[1] / total, weights[2] / total),
                )
        raise ValueError(
            f"{self.instance.instance_id}: landmark {landmark_id!r} is outside meshed material"
        )


@dataclass(frozen=True)
class BoundLandmark:
    panel: MeshedPanel
    landmark_id: str
    rest_point: Point
    triangle: Triangle
    weights: tuple[float, float, float]


@dataclass(frozen=True)
class DeformedPanel:
    panel: MeshedPanel
    vertices: tuple[Vector3, ...]

    def __post_init__(self) -> None:
        if len(self.vertices) != len(self.panel.mesh.vertices) or not all(
            len(point) == 3 and all(map(math.isfinite, point)) for point in self.vertices
        ):
            raise ValueError(
                f"{self.panel.instance.instance_id}: supply one finite XYZ position per rest vertex"
            )

    def sample(self, landmark: BoundLandmark) -> Vector3:
        if landmark.panel is not self.panel:
            raise ValueError(
                f"{landmark.landmark_id}: landmark belongs to another instance or rest mesh; rebind it"
            )
        a, b, c = (self.vertices[i] for i in landmark.triangle)
        wa, wb, wc = landmark.weights
        return (
            wa * a[0] + wb * b[0] + wc * c[0],
            wa * a[1] + wb * b[1] + wc * c[1],
            wa * a[2] + wb * b[2] + wc * c[2],
        )
