"""Frictionless thickness clearance on a piecewise-linear shell contact skin."""

import math
from collections import defaultdict
from dataclasses import dataclass

from .flex_mesh import DeformedPanel
from .paths import Point
from .transforms import Vector3


@dataclass(frozen=True)
class ContactSettings:
    """Optional IPC barrier parameters; activation is above the pair's thickness clearance."""

    activation_mm: float = 0.02
    barrier_stiffness: float = 0.01

    def __post_init__(self) -> None:
        if not (0 < self.activation_mm < math.inf and 0 < self.barrier_stiffness < math.inf):
            raise ValueError(
                "Contact activation in mm and barrier stiffness must be finite and positive"
            )


@dataclass(frozen=True)
class ContactPanel:
    shape: DeformedPanel
    thickness_mm: float


@dataclass(frozen=True)
class ContactPairResult:
    """A signed skin clearance (None outside the search band) and net repulsive force."""

    first_instance: str
    second_instance: str
    clearance_mm: float | None
    penetration_mm: float
    active: bool
    force_on_first_n: Vector3


@dataclass(frozen=True)
class _Skin:
    name: str
    thickness: float
    triangles: tuple[tuple[Point, Point, Point], ...]


_EDGES = ((0, 1), (1, 2), (2, 0))


def _ipc():
    try:
        import ipctk
        import numpy as np
    except ModuleNotFoundError as error:
        if error.name not in ("ipctk", "numpy"):
            raise
        raise RuntimeError(f"Optional shell contact backend is missing {error.name}") from error
    return ipctk, np


def _bounds(triangle):
    x, y = zip(*triangle, strict=True)
    return min(x), max(x), min(y), max(y)


def _bounds_distance(a, b):
    return math.hypot(max(a[0] - b[1], b[0] - a[1], 0), max(a[2] - b[3], b[2] - a[3], 0))


def _rest_near(ipc, np, a, b, distance):
    if _bounds_distance(_bounds(a), _bounds(b)) > distance:
        return False
    a3, b3 = (tuple(np.array((*p, 0.0)) for p in tri) for tri in (a, b))
    limit = distance**2
    return any(
        ipc.point_triangle_distance(p, *tri) <= limit
        for points, tri in ((a3, b3), (b3, a3))
        for p in points
    ) or any(
        ipc.edge_edge_distance(a3[i], a3[j], b3[k], b3[right_index]) <= limit
        for i, j in _EDGES
        for k, right_index in _EDGES
    )


def _local_rest_pairs(ipc, np, triangles, distance):
    by_vertex = defaultdict(set)
    for i, triangle in enumerate(triangles):
        for vertex in triangle:
            by_vertex[vertex].add(i)
    neighbors = tuple(
        set().union(*(by_vertex[p] for p in triangle)) - {i} for i, triangle in enumerate(triangles)
    )
    nearby = [{i} for i in range(len(triangles))]
    for i, first in enumerate(triangles):
        for j in range(i + 1, len(triangles)):
            if _rest_near(ipc, np, first, triangles[j], distance):
                nearby[i].add(j)
                nearby[j].add(i)
    reached = []
    for i, local in enumerate(nearby):
        seen, pending = {i}, [i]
        while pending:
            fresh = (neighbors[pending.pop()] & local) - seen
            seen.update(fresh)
            pending.extend(fresh)
        reached.append(seen)
    # Proximity across a cut is not adjacency through material.
    return ((i, j) for i, local in enumerate(reached) for j in local if j > i and i in reached[j])


def _in_collar(triangle, a, b, radius):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    for x, y in triangle:
        u = max(0, min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / length2)) if length2 else 0
        if math.hypot(x - a[0] - u * dx, y - a[1] - u * dy) > radius + 1e-10:
            return False
    return True


def _cell_coordinates(triangle, cell):
    """Return each corner's barycentric coordinates only when wholly in the cell."""
    (ax, ay), (bx, by), (cx, cy) = cell
    ux, uy, vx, vy = bx - ax, by - ay, cx - ax, cy - ay
    determinant = ux * vy - uy * vx
    weights = []
    for x, y in triangle:
        u = ((x - ax) * vy - (y - ay) * vx) / determinant
        v = (ux * (y - ay) - uy * (x - ax)) / determinant
        w = 1 - u - v
        if min(u, v, w) < -1e-10:
            return None
        weights.append((w, u, v))
    return tuple(weights)


def _stitch_exclusions(seam):
    points = tuple((a.rest_point, b.rest_point) for a, b in seam.pairs)
    if seam.preview.proposal.join_type == "edge" and len(points) > 1:
        return tuple(zip(points, points[1:]))
    return tuple((pair, pair) for pair in points)


class _ContactPair:
    def __init__(self, ipc, np, skins, i, j, starts, settings, seams, bonds):
        self.ipc, self.np = ipc, np
        a, b = skins[i], skins[j]
        self.names = a.name, b.name
        self.minimum = (a.thickness + b.thickness) / 2
        self.activation = settings.activation_mm
        self.first_count = 3 * len(a.triangles)
        self.indices = np.concatenate(
            tuple(np.arange(starts[k], starts[k + 1]) for k in ((i,) if i == j else (i, j)))
        )
        n = len(self.indices)
        # Separate vertices let the filter exclude particular triangle pairs rather than entire panels.
        rest = np.asarray(
            [
                (*p, 0)
                for skin in ((a,) if i == j else (a, b))
                for tri in skin.triangles
                for p in tri
            ]
        )
        faces = np.arange(n, dtype=np.int32).reshape(-1, 3)
        self.mesh = ipc.CollisionMesh(rest, ipc.edges(faces), faces)
        disabled = {}

        def disable(a_index, b_index):
            for u in range(3 * a_index, 3 * a_index + 3):
                for v in range(3 * b_index, 3 * b_index + 3):
                    if u != v:
                        disabled[min(u, v), max(u, v)] = False

        if i == j:
            for ia, ib in _local_rest_pairs(ipc, np, a.triangles, self.minimum):
                disable(ia, ib)
            self.mesh.can_collide = ipc.make_sparse_filter(disabled, True)
        else:
            for side_a, side_b, regions in seams:
                if {side_a, side_b} != {i, j}:
                    continue
                side = 0 if i == side_a else 1
                radius = 2 * self.minimum
                collars = tuple(
                    (
                        [
                            ia
                            for ia, t in enumerate(a.triangles)
                            if _in_collar(t, start[side], end[side], radius)
                        ],
                        [
                            ib
                            for ib, t in enumerate(b.triangles)
                            if _in_collar(t, start[1 - side], end[1 - side], radius)
                        ],
                    )
                    for start, end in regions
                )
                for left, right in collars:
                    for ia in left:
                        for ib in right:
                            disable(ia, len(a.triangles) + ib)
                for k, ((_, shared), (start, _)) in enumerate(zip(regions, regions[1:])):
                    if shared != start:
                        continue
                    # Two consecutive collars can meet at an intended common punch.
                    for left, right in (
                        (collars[k][0], collars[k + 1][1]),
                        (collars[k + 1][0], collars[k][1]),
                    ):
                        for ia in left:
                            if any(math.dist(p, shared[side]) <= radius for p in a.triangles[ia]):
                                for ib in right:
                                    if any(
                                        math.dist(p, shared[1 - side]) <= radius
                                        for p in b.triangles[ib]
                                    ):
                                        disable(ia, len(a.triangles) + ib)
            for source, target, cells in bonds:
                if {source, target} != {i, j}:
                    continue
                source_skin, target_skin = (a, b) if i == source else (b, a)
                source_faces = [
                    (ia, t)
                    for ia, t in enumerate(source_skin.triangles)
                    if any(_cell_coordinates(t, cell.source) is not None for cell in cells)
                ]
                target_faces = []
                for ib, triangle in enumerate(target_skin.triangles):
                    for cell in cells:
                        weights = _cell_coordinates(triangle, cell.target)
                        if weights is not None:
                            mapped = tuple(
                                tuple(
                                    sum(w[k] * cell.source[k][axis] for k in range(3))
                                    for axis in (0, 1)
                                )
                                for w in weights
                            )
                            target_faces.append((ib, mapped))
                            break
                for ia, ta in source_faces:
                    for ib, tb in target_faces:
                        if _rest_near(ipc, np, ta, tb, self.minimum):
                            left, right = (ia, ib) if i == source else (ib, ia)
                            disable(left, len(a.triangles) + right)
            labels = np.repeat((0, 1), (self.first_count, n - self.first_count)).astype(np.int32)
            self.mesh.can_collide = ipc.make_vertex_patches_filter(labels) & ipc.make_sparse_filter(
                disabled, True
            )
        self.self_contact = i == j
        self.potential = ipc.BarrierPotential(self.activation, settings.barrier_stiffness, True)
        # Additive CCD avoids excessive subdivision on near-parallel, offset skins.
        self.ccd = ipc.AdditiveCCD()

    def continuous(self, start, end):
        return self.ipc.is_step_collision_free(
            self.mesh,
            start[self.indices],
            end[self.indices],
            self.minimum,
            narrow_phase_ccd=self.ccd,
        )

    def step_limit(self, start, end):
        return self.ipc.compute_collision_free_stepsize(
            self.mesh,
            start[self.indices],
            end[self.indices],
            self.minimum,
            narrow_phase_ccd=self.ccd,
        )

    def collisions(self, positions, margin):
        current = positions[self.indices]
        collisions = self.ipc.NormalCollisions()
        collisions.use_area_weighting = True
        collisions.build(self.mesh, current, margin, self.minimum)
        return collisions, current

    def diagnose(self, positions, *, inspect_intersections):
        collisions, current = self.collisions(positions, max(0.1, self.activation))
        intersecting = inspect_intersections and self.ipc.has_intersections(self.mesh, current)
        distance = (
            0.0
            if intersecting
            else math.sqrt(collisions.compute_minimum_distance(self.mesh, current))
        )
        gap = distance - self.minimum if math.isfinite(distance) else None
        return ContactPairResult(
            *self.names, gap, max(0, -gap) if gap is not None else 0.0, False, (0, 0, 0)
        )

    def response(self, positions):
        collisions, current = self.collisions(positions, self.activation)
        if collisions.empty():
            return None
        gradient = self.potential.gradient(collisions, self.mesh, current).ravel()
        distance = math.sqrt(collisions.compute_minimum_distance(self.mesh, current))
        sum_force = -gradient.reshape(-1, 3)[: self.first_count].sum(axis=0)
        force = tuple(map(float, sum_force)) if not self.self_contact else (0.0, 0.0, 0.0)
        clearance = distance - self.minimum
        diagnostic = ContactPairResult(*self.names, clearance, max(0, -clearance), True, force)
        return gradient, diagnostic, collisions, current


def _pairs(ipc, np, skins, settings, seams=(), bonds=()):
    starts = (0, *np.cumsum([3 * len(s.triangles) for s in skins]))
    return tuple(
        _ContactPair(ipc, np, skins, i, j, starts, settings, seams, bonds)
        for i in range(len(skins))
        for j in range(i, len(skins))
    )


def _inspection_skin(panels):
    if not panels or len({p.shape.panel.instance.instance_id for p in panels}) != len(panels):
        raise ValueError("Contact needs at least one panel with a unique instance ID")
    skins, positions = [], []
    for panel in panels:
        source = panel.shape.panel
        name = source.instance.instance_id
        if not 0 < panel.thickness_mm < math.inf:
            raise ValueError(f"{name}: contact thickness must be finite and positive in mm")
        triangles = source.mesh.triangles
        skins.append(
            _Skin(
                name,
                panel.thickness_mm,
                tuple(tuple(source.mesh.vertices[i] for i in tri) for tri in triangles),
            )
        )
        positions.extend(panel.shape.vertices[i] for tri in triangles for i in tri)
    return tuple(skins), positions


def inspect_shell_contact(panels: tuple[ContactPanel, ...]) -> tuple[ContactPairResult, ...]:
    """Diagnose unjoined triangle skins; None clearance means outside the search band."""
    skins, points = _inspection_skin(panels)
    ipc, np = _ipc()
    positions = np.asarray(points, dtype=float)
    return tuple(
        pair.diagnose(positions, inspect_intersections=True)
        for pair in _pairs(ipc, np, skins, ContactSettings())
    )


def is_shell_contact_step_clear(
    start: tuple[ContactPanel, ...], finish: tuple[ContactPanel, ...]
) -> bool:
    """Test the entire linear skin motion, not only its endpoint distances."""
    a, p = _inspection_skin(start)
    b, q = _inspection_skin(finish)
    if a != b:
        raise ValueError("Contact step endpoints must use the same rest skins and thickness")
    ipc, np = _ipc()
    p, q = np.asarray(p, dtype=float), np.asarray(q, dtype=float)
    return all(
        pair.diagnose(p, inspect_intersections=True).penetration_mm == 0 and pair.continuous(p, q)
        for pair in _pairs(ipc, np, a, ContactSettings())
    )


_CORNERS = ((1, 0, 0), (0, 1, 0), (0, 0, 1), (0.5, 0.5, 0), (0, 0.5, 0.5), (0.5, 0, 0.5))
_SPLIT = ((0, 3, 5), (3, 1, 4), (5, 4, 2), (3, 4, 5))


def _split_punch_corners(triangle, radii):
    if not any(point in radii for point in triangle):
        return (triangle,)

    def cut(a, b):
        length = math.dist(a, b)
        fraction = min(radii[a] / length, 0.5 if b in radii else 1.0)
        if fraction == 1:
            return b
        # Use the same interpolation order on both sides of any shared edge.
        if b < a:
            a, b, fraction = b, a, 1 - fraction
        return tuple(x + fraction * (y - x) for x, y in zip(a, b, strict=True))

    corners, remainder = [], []
    for i, point in enumerate(triangle):
        if point not in radii:
            remainder.append(point)
            continue
        before, after = cut(point, triangle[i - 1]), cut(point, triangle[(i + 1) % 3])
        corners.append((before, point, after))
        remainder.extend((before, after))
    vertices = tuple(dict.fromkeys(remainder))
    # Clipping the corners leaves a convex polygon in the original winding.
    for a, b, c in ((vertices[0], a, b) for a, b in zip(vertices[1:], vertices[2:])):
        if (b[0] - a[0]) * (c[1] - a[1]) > (b[1] - a[1]) * (c[0] - a[0]):
            corners.append((a, b, c))
    return tuple(corners)


def _refine_punch_skin(triangles, collars):
    incident = defaultdict(list)
    for triangle in triangles:
        for point in triangle:
            incident[point].append(triangle)
    radii = {}
    for segments, radius in collars:
        at_point = defaultdict(list)
        for a, b in segments:
            at_point[a].append((a, b))
            if a != b:
                at_point[b].append((a, b))
        for point, local in at_point.items():
            if any(not any(_in_collar(t, a, b, radius) for a, b in local) for t in incident[point]):
                radii[point] = min(radii.get(point, radius), radius)
    return tuple(_split_punch_corners(t, radii) for t in triangles)


class _ShellContact:
    def __init__(self, ng, systems, offsets, size, settings, seams, patches, registered):
        from scipy.sparse import coo_matrix

        from .flex_mesh import BoundLandmark
        from .flex_stitches import _ShellPoint

        ipc, np = _ipc()
        self.np, self.ipc = np, ipc
        self.systems = systems
        thicknesses = []
        for system in systems:
            shell = system.shell
            thickness = shell.thickness_mm
            if thickness is None or not 0 < thickness < math.inf:
                raise ValueError(
                    f"{shell.panel.instance.instance_id}: contact thickness must be finite and positive in mm"
                )
            thicknesses.append(thickness)
        stitches = tuple((*seam.sides, _stitch_exclusions(seam)) for seam in seams)
        collars = defaultdict(list)
        for seam, (a, b, segments) in zip(seams, stitches, strict=True):
            if seam.preview.proposal.join_type != "edge":
                continue
            for side, index in enumerate((a, b)):
                collars[index].append(
                    (
                        tuple((p[side], q[side]) for p, q in segments),
                        thicknesses[a] + thicknesses[b],
                    )
                )
        skins, positions, indices, rows, data = [], [], [], [], []
        for index, (system, start) in enumerate(zip(systems, offsets, strict=True)):
            shell = system.shell
            panel = shell.panel
            name, thickness = panel.instance.instance_id, thicknesses[index]
            elements, base_triangles = [], []
            for triangle in panel.mesh.triangles:
                vertices = tuple(panel.mesh.vertices[i] for i in triangle)
                corners = tuple(
                    tuple(
                        sum(w * point[axis] for w, point in zip(weights, vertices, strict=True))
                        for axis in (0, 1)
                    )
                    for weights in _CORNERS
                )
                for sub in _SPLIT:
                    elements.append((triangle, vertices))
                    base_triangles.append(tuple(corners[i] for i in sub))
            triangles = []
            samples = {}
            for (triangle, vertices), children in zip(
                elements,
                _refine_punch_skin(base_triangles, collars[index]),
                strict=True,
            ):
                for child in children:
                    triangles.append(child)
                    for xy in child:
                        key = triangle, xy
                        if key not in samples:
                            coordinates = _cell_coordinates((xy,), vertices)
                            if coordinates is None:
                                raise ValueError(
                                    f"{name}: contact sample {xy} lies outside its shell element"
                                )
                            (weights,) = coordinates
                            sample = _ShellPoint(
                                ng, system, BoundLandmark(panel, name, xy, triangle, weights), 0
                            )
                            position, derivative, _ = sample.evaluate()
                            dofs = sample.dofs.ravel()
                            samples[key] = (
                                position - derivative @ system.values[dofs],
                                derivative,
                                dofs + start,
                            )
                        position, derivative, dofs = samples[key]
                        row = 3 * len(positions)
                        rows.extend(np.repeat(np.arange(row, row + 3), len(dofs)))
                        indices.extend(np.tile(dofs, 3))
                        data.extend(derivative.ravel())
                        positions.append(position)
            skins.append(_Skin(name, thickness, tuple(triangles)))
        self.base = np.asarray(positions)
        # The zero-offset skin is affine in the shell DOFs; pull forces and Hessians back by this same map.
        self.motion = coo_matrix((data, (rows, indices)), shape=(3 * len(positions), size)).tocsc()
        self.motion.eliminate_zeros()
        bonds = tuple(
            (*patch.sides, bond.cells) for patch, bond in zip(patches, registered, strict=True)
        )
        pairs = _pairs(ipc, np, skins, settings, stitches, bonds)
        self.pairs = tuple(
            (pair, self.motion[(pair.indices[:, None] * 3 + np.arange(3)).ravel(), :])
            for pair in pairs
        )

    def positions(self):
        state = self.np.concatenate(
            tuple(self.np.concatenate((s.values, s.multipliers)) for s in self.systems)
        )
        return self.base + (self.motion @ state).reshape(-1, 3)

    def clear_step(self, old, new):
        return all(pair.continuous(old, new) for pair, _ in self.pairs)

    def step_limit(self, old, new):
        return min(pair.step_limit(old, new) for pair, _ in self.pairs)

    def diagnose(self, positions):
        return tuple(pair.diagnose(positions, inspect_intersections=True) for pair, _ in self.pairs)

    def response(self, positions):
        force = self.np.zeros(self.motion.shape[1])
        diagnostics, active = [], []
        for pair, motion in self.pairs:
            response = pair.response(positions)
            if response is None:
                diagnostics.append(pair.diagnose(positions, inspect_intersections=False))
            else:
                gradient, diagnostic, collisions, current = response
                diagnostics.append(diagnostic)
                force += motion.T @ gradient
                active.append((pair, motion, collisions, current))
        return force, tuple(diagnostics), active

    def tangent(self, active):
        from scipy.sparse import csc_matrix

        hessian = csc_matrix((self.motion.shape[1], self.motion.shape[1]))
        for pair, motion, collisions, positions in active:
            block = pair.potential.hessian(
                collisions, pair.mesh, positions, self.ipc.PSDProjectionMethod.CLAMP
            )
            hessian += motion.T @ block @ motion
        return hessian
