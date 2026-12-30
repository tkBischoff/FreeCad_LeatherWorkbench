"""Ordered shell stitch ties in rest coordinates, with no bond or contact law."""

import math
from dataclasses import dataclass

from .flex_mesh import BoundLandmark, MeshedPanel
from .patterns import Face
from .seam_references import PreviewPosition, SavedSeamSpan, SeamPreview
from .transforms import Vector3


@dataclass(frozen=True)
class StitchSeam:
    """Use a preview validated against the current definitions before each solve."""

    preview: SeamPreview
    facing_faces: tuple[Face, Face] | None = None


@dataclass(frozen=True)
class StitchPairResult:
    first: PreviewPosition
    second: PreviewPosition
    first_position: Vector3
    second_position: Vector3
    gap_mm: float


@dataclass(frozen=True)
class StitchSeamResult:
    seam_id: str
    pairs: tuple[StitchPairResult, ...]


@dataclass(frozen=True)
class _BoundSeam:
    preview: SeamPreview
    sides: tuple[int, int]
    offsets: tuple[float, float]
    pairs: tuple[tuple[BoundLandmark, BoundLandmark], ...]


def _bind_seams(
    seams: tuple[StitchSeam, ...],
    panels: tuple[MeshedPanel, ...],
    thicknesses: tuple[float | None, ...],
) -> tuple[_BoundSeam, ...]:
    indices = {panel.instance.instance_id: i for i, panel in enumerate(panels)}
    seen = set()
    bound = []
    for seam in seams:
        preview = seam.preview
        proposal = preview.proposal
        name = proposal.seam_id
        if not name.strip() or name in seen:
            raise ValueError(f"{name!r}: stitch seam ID must be nonblank and unique")
        seen.add(name)
        if not preview.pairs:
            raise ValueError(f"{name}: stitch seam has no validated pairs")
        offsets, sides = [], []
        faces = seam.facing_faces
        if proposal.join_type == "overlap":
            if (
                faces is None
                or len(faces) != 2
                or any(face not in ("grain", "flesh") for face in faces)
            ):
                raise ValueError(f"{name}: overlapping stitches require two facing material faces")
        elif proposal.join_type != "edge" or faces is not None:
            raise ValueError(f"{name}: edge stitches use the seam lines, not facing surfaces")
        for side, pick in enumerate((proposal.side_a, proposal.side_b)):
            ref = pick.span.row if isinstance(pick.span, SavedSeamSpan) else pick.span.path
            i = indices.get(ref.instance_id)
            label = "AB"[side]
            if i is None or panels[i].instance.piece_id != ref.piece_id:
                raise ValueError(
                    f"{name}, Side {label}: no shell matches {ref.instance_id!r}/{ref.piece_id!r}"
                )
            sides.append(i)
            thickness = thicknesses[i]
            offset = 0.0
            if faces is not None:
                if thickness is None or not 0 < thickness < math.inf:
                    raise ValueError(
                        f"{name}, Side {label}: overlap requires finite positive thickness in mm"
                    )
                offset = (1 if faces[side] == panels[i].mesh.positive_face else -1) * thickness / 2
            offsets.append(offset)
        a, b = sides
        if a == b:
            raise ValueError(f"{name}: cannot stitch a shell instance to itself")
        pairs = tuple(
            (
                panels[a].bind(f"{name} pair {index} Side A", left.point),
                panels[b].bind(f"{name} pair {index} Side B", right.point),
            )
            for index, (left, right) in enumerate(preview.pairs, 1)
        )
        bound.append(_BoundSeam(preview, (a, b), (offsets[0], offsets[1]), pairs))
    return tuple(bound)


class _CollapsedShellFace(ValueError):
    pass


class _ShellPoint:
    """Evaluate the same finite-element surface used by the equilibrium energy."""

    def __init__(self, ng, system, landmark: BoundLandmark, offset: float):
        import numpy as np

        element = system.elements[frozenset(landmark.triangle)]
        vertices = landmark.panel.mesh.vertices
        nodes = np.asarray([vertices[v.nr] for v in element.vertices])
        reference = (nodes[:2] - nodes[2]).T
        uv = np.linalg.solve(reference, np.asarray(landmark.rest_point) - nodes[2])
        fe = system.scalar_space.GetFE(ng.ElementId(ng.VOL, element.nr))
        self.basis = np.array(fe.CalcShape(*uv).NumPy(), copy=True)
        self.gradient = fe.CalcDShape(*uv).NumPy() @ np.linalg.inv(reference)
        self.dofs = np.asarray(system.u_space.GetDofNrs(element)).reshape(3, len(self.basis))
        self.rest = np.array((*landmark.rest_point, 0.0))
        self.label = landmark.landmark_id
        self.offset = offset
        self.system = system
        pose = system.shell.pose.frame
        self.rotation = np.asarray((pose.x_axis, pose.y_axis, pose.z_axis)).T
        self.origin = np.asarray(pose.origin)

    def evaluate(self):
        import numpy as np

        components = self.system.values[self.dofs]
        position = self.rest + components @ self.basis
        eye = np.eye(3)
        jacobian = eye[:, :, None] * self.basis
        outward = None
        if self.offset:
            fx, fy = (eye[:, :2] + components @ self.gradient).T
            cross = np.cross(fx, fy)
            length = np.linalg.norm(cross)
            if not math.isfinite(length) or length <= 1e-12:
                raise _CollapsedShellFace(
                    f"{self.label}: cannot evaluate the normal of a collapsed surface"
                )
            normal = cross / length
            outward = self.rotation @ (normal if self.offset > 0 else -normal)
            position += self.offset * normal
            cross_jac = (
                np.cross(eye, fy).T[:, :, None] * self.gradient[:, 0]
                + np.cross(fx, eye).T[:, :, None] * self.gradient[:, 1]
            )
            normalized_jac = (eye - np.outer(normal, normal)) @ cross_jac.reshape(3, -1) / length
            jacobian += self.offset * normalized_jac.reshape(jacobian.shape)
        return (
            self.rotation @ position + self.origin,
            self.rotation @ jacobian.reshape(3, -1),
            outward,
        )
