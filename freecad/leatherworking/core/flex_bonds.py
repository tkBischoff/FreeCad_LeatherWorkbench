"""Freeze a host-supplied adhesive patch and its material correspondence."""

import math
from dataclasses import dataclass

from .flex_mesh import BoundLandmark, MeshedPanel
from .glue_joints import BoundGlueJoint, GlueJoint, bind_glue_joint
from .paths import Path, Point
from .patterns import Face, PatternInstance, PatternPiece
from .transforms import Vector3

type _PatchTriangle = tuple[Point, Point, Point]
type _Geometry = tuple[Path, tuple[Path, ...], Face, float]
_QUADRATURE = ((2 / 3, 1 / 6, 1 / 6), (1 / 6, 2 / 3, 1 / 6), (1 / 6, 1 / 6, 2 / 3))


@dataclass(frozen=True)
class GlueCell:
    """One preclipped rest triangle and the corresponding three target vertices."""

    source: _PatchTriangle
    target: _PatchTriangle


@dataclass(frozen=True)
class RegisteredGlueBond:
    binding: BoundGlueJoint
    geometry: tuple[_Geometry, _Geometry]
    cells: tuple[GlueCell, ...]


@dataclass(frozen=True)
class GlueSampleResult:
    source_xy: Point
    target_xy: Point
    area_weight_mm2: float
    opening_mm: float
    slip_mm: float


@dataclass(frozen=True)
class GlueCellResult:
    samples: tuple[GlueSampleResult, ...]
    source_traction_n_mm2: Vector3

    @property
    def area_mm2(self) -> float:
        return math.fsum(sample.area_weight_mm2 for sample in self.samples)


@dataclass(frozen=True)
class GlueBondResult:
    joint_id: str
    cells: tuple[GlueCellResult, ...]

    @property
    def bonded_area_mm2(self) -> float:
        return math.fsum(cell.area_mm2 for cell in self.cells)

    @property
    def max_normal_error_mm(self) -> float:
        return max(abs(sample.opening_mm) for cell in self.cells for sample in cell.samples)

    @property
    def max_slip_mm(self) -> float:
        return max(sample.slip_mm for cell in self.cells for sample in cell.samples)

    @property
    def source_force_n(self) -> Vector3:
        fx, fy, fz = (
            math.fsum(cell.area_mm2 * cell.source_traction_n_mm2[i] for cell in self.cells)
            for i in range(3)
        )
        return fx, fy, fz


def _geometry(piece: PatternPiece) -> _Geometry:
    return piece.outline, piece.cutouts, piece.metadata.face, piece.metadata.thickness


def _area(points: _PatchTriangle) -> float:
    (ax, ay), (bx, by), (cx, cy) = points
    return abs((bx - ax) * (cy - ay) - (by - ay) * (cx - ax)) / 2


def register_glue_bond(
    joint: GlueJoint,
    source: PatternInstance,
    target: PatternInstance,
    pieces: tuple[PatternPiece, ...],
    cells: tuple[GlueCell, ...],
) -> RegisteredGlueBond:
    """Capture registered flat correspondence; the caller supplies the clipped patch."""
    mate = bind_glue_joint(joint, source, target, (source, target), pieces)
    if not cells:
        raise ValueError(f"{joint.joint_id}: glue patch requires at least one material cell")
    seen_source, seen_target = set(), set()
    anchors = tuple(zip(cells[0].source, cells[0].target, strict=True))
    for cell in cells:
        for points, seen in ((cell.source, seen_source), (cell.target, seen_target)):
            if (
                not all(math.isfinite(value) for point in points for value in point)
                or not 0 < _area(points) < math.inf
            ):
                raise ValueError(
                    f"{joint.joint_id}: bond cells need finite, nondegenerate rest triangles"
                )
            key = frozenset(points)
            if key in seen:
                raise ValueError(f"{joint.joint_id}: duplicate bond cell")
            seen.add(key)
        if any(
            not math.isclose(
                math.dist(source_xy, src), math.dist(target_xy, dst), rel_tol=1e-9, abs_tol=1e-9
            )
            for source_xy, target_xy in zip(cell.source, cell.target, strict=True)
            for src, dst in anchors
        ):
            raise ValueError(
                f"{joint.joint_id}: bond cells must share one length-preserving flat registration"
            )
    by_id = {piece.metadata.piece_id: piece for piece in pieces}
    return RegisteredGlueBond(
        mate, (_geometry(by_id[source.piece_id]), _geometry(by_id[target.piece_id])), cells
    )


@dataclass(frozen=True)
class _BoundBondCell:
    area_mm2: float
    pairs: tuple[tuple[BoundLandmark, BoundLandmark], ...]


@dataclass(frozen=True)
class _BoundBond:
    joint_id: str
    sides: tuple[int, int]
    offsets: tuple[float, float]
    cells: tuple[_BoundBondCell, ...]


def _bind_bonds(
    bonds: tuple[RegisteredGlueBond, ...],
    panels: tuple[MeshedPanel, ...],
    thicknesses: tuple[float | None, ...],
    pieces: tuple[PatternPiece, ...],
) -> tuple[_BoundBond, ...]:
    indices = {panel.instance.instance_id: i for i, panel in enumerate(panels)}
    by_id = {piece.metadata.piece_id: piece for piece in pieces}
    bound, seen = [], set()
    for bond in bonds:
        joint = bond.binding.mate.joint
        name = joint.joint_id
        if name in seen:
            raise ValueError(f"{name}: duplicate glue bond ID")
        seen.add(name)
        try:
            current = bind_glue_joint(
                joint,
                bond.binding.source,
                bond.binding.target,
                tuple(panel.instance for panel in panels),
                pieces,
            )
        except ValueError as error:
            raise ValueError(f"{name}: stale bond map; register again ({error})") from error
        a, b = indices[current.source.instance_id], indices[current.target.instance_id]
        geometry = (
            _geometry(by_id[current.source.piece_id]),
            _geometry(by_id[current.target.piece_id]),
        )
        if current != bond.binding or geometry != bond.geometry:
            raise ValueError(
                f"{name}: stale bond map; register again after editing the material or zone"
            )
        offsets = []
        for i, face, expected in (
            (a, joint.source_face, geometry[0]),
            (b, joint.target_face, geometry[1]),
        ):
            half = expected[3] / 2
            if (
                thicknesses[i] != expected[3]
                or panels[i].mesh.positive_face != expected[2]
                or half == 0
            ):
                raise ValueError(
                    f"{name}: shell thickness or positive face disagrees with the registered material"
                )
            offsets.append(half if face == expected[2] else -half)
        cells = []
        for index, cell in enumerate(bond.cells, 1):
            pairs = []
            for sample, weights in enumerate(_QUADRATURE, 1):
                label = f"{name} cell {index} sample {sample}"
                points = tuple(
                    (
                        math.fsum(w * xy[0] for w, xy in zip(weights, triangle, strict=True)),
                        math.fsum(w * xy[1] for w, xy in zip(weights, triangle, strict=True)),
                    )
                    for triangle in (cell.source, cell.target)
                )
                pairs.append(
                    (
                        panels[a].bind(f"{label} source", points[0]),
                        panels[b].bind(f"{label} target", points[1]),
                    )
                )
            cells.append(_BoundBondCell(_area(cell.source), tuple(pairs)))
        bound.append(_BoundBond(name, (a, b), (offsets[0], offsets[1]), tuple(cells)))
    return tuple(bound)
