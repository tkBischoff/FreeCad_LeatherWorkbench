"""Optional ordinary-Python shell equilibrium with ideal joins and frictionless contact."""

import math
import warnings
from collections import defaultdict
from dataclasses import dataclass

from .flex_bonds import (
    GlueBondResult,
    GlueCellResult,
    GlueSampleResult,
    RegisteredGlueBond,
    _bind_bonds,
)
from .flex_contact import ContactPairResult, ContactSettings, _ShellContact
from .flex_material import ShellStiffness
from .flex_mesh import DeformedPanel, MeshedPanel
from .flex_stitches import (
    StitchPairResult,
    StitchSeam,
    StitchSeamResult,
    _bind_seams,
    _CollapsedShellFace,
    _ShellPoint,
)
from .paths import Point
from .patterns import PatternPiece
from .transforms import Frame, RigidTransform, Vector3

_IDENTITY = RigidTransform(Frame((0, 0, 0), (1, 0, 0), (0, 0, 1)))
_FORCE_TOL = 1e-8  # N
_MOMENT_TOL = 1e-8  # N mm per dimensionless director coordinate
_GAP_TOL = 1e-9  # mm


@dataclass(frozen=True)
class ShellPanel:
    """Fix listed vertices at their posed rest positions; seed offsets are local Z only."""

    panel: MeshedPanel
    stiffness: ShellStiffness
    transverse_shear_n_per_mm: float
    pose: RigidTransform = _IDENTITY
    mass_per_area_kg_mm2: float | None = None
    fixed_vertices: tuple[int, ...] = ()
    seed_z_mm: tuple[float, ...] = ()
    thickness_mm: float | None = None
    sample_points_xy_mm: tuple[Point, ...] = ()


@dataclass(frozen=True)
class SupportReaction:
    vertex: int
    force_n: Vector3


@dataclass(frozen=True)
class PanelEquilibrium:
    shape: DeformedPanel
    force_residual_n: float
    director_residual_n_mm: float
    constraint_gap_mm: float
    sampled_peak_green_strain: float
    reactions: tuple[SupportReaction, ...]
    sample_positions_mm: tuple[Vector3, ...] = ()  # World XYZ in the requested rest-point order.


@dataclass(frozen=True)
class EquilibriumResult:
    """On failure, diagnostics refer to the last iterate at the attempted load fraction."""

    panels: tuple[PanelEquilibrium, ...]
    load_fraction: float
    converged: bool
    failure: str | None
    stitches: tuple[StitchSeamResult, ...] = ()
    bonds: tuple[GlueBondResult, ...] = ()
    contact: tuple[ContactPairResult, ...] = ()


def _shell_fields(ng, displacement, director_parameters):
    # Stereographic coordinates give a unit director without a length constraint.
    p, q = director_parameters[0], director_parameters[1]
    denominator = 1 + p * p + q * q
    director = ng.CF((2 * p, 2 * q, 1 - p * p - q * q)) / denominator
    partials = ng.Grad(director_parameters)
    dd = (
        ng.OuterProduct(ng.CF((2, 0, -2 * p)) - 2 * p * director, partials[0, :])
        + ng.OuterProduct(ng.CF((0, 2, -2 * q)) - 2 * q * director, partials[1, :])
    ) / denominator
    gradient = ng.CF((1, 0, 0, 1, 0, 0), dims=(3, 2)) + ng.Grad(displacement)
    strain = (gradient.trans * gradient - ng.Id(2)) / 2
    curvature = ng.Sym(gradient.trans * dd)
    shear = gradient.trans * director
    return gradient, strain, curvature, shear


def _layout(shell: ShellPanel, loaded: bool, gauge: bool):
    instance = shell.panel.instance.instance_id
    vertices, triangles = shell.panel.mesh.vertices, shell.panel.mesh.triangles
    incident = defaultdict(list)
    used = set()
    for number, (a, b, c) in enumerate(triangles):
        used.update((a, b, c))
        for i, j in ((a, b), (b, c), (c, a)):
            incident[min(i, j), max(i, j)].append(number)
    neighbors = [set() for _ in triangles]
    for sharing in incident.values():
        if len(sharing) == 2:
            i, j = sharing
            neighbors[i].add(j)
            neighbors[j].add(i)
    visited, pending = {0}, [0]
    while pending:
        found = neighbors[pending.pop()] - visited
        visited.update(found)
        pending.extend(found)
    if len(visited) != len(triangles) or len(used) != len(vertices):
        raise ValueError(
            f"{instance}: solve requires one edge-connected mesh with no unused vertices"
        )

    for stiffness in (shell.stiffness.membrane, shell.stiffness.bending):
        if not (
            abs(stiffness.coupling) < stiffness.longitudinal < math.inf
            and 0 < stiffness.shear < math.inf
        ):
            raise ValueError(f"{instance}: shell stiffness must be finite and positive definite")
    if not 0 < shell.transverse_shear_n_per_mm < math.inf:
        raise ValueError(f"{instance}: transverse shear stiffness must be finite and positive")
    mass = shell.mass_per_area_kg_mm2
    if loaded and mass is None:
        raise ValueError(f"{instance}: gravity requires mass per area in kg/mm²")
    if mass is not None and not 0 < mass < math.inf:
        raise ValueError(f"{instance}: mass per area must be finite and positive in kg/mm²")
    fixed = shell.fixed_vertices
    if any(type(i) is not int or i not in used for i in fixed) or len(set(fixed)) != len(fixed):
        raise ValueError(f"{instance}: fixed vertices must be distinct mesh vertex indices")
    if fixed and len(fixed) < 3:
        raise ValueError(f"{instance}: physical support requires three noncollinear fixed vertices")

    a, b = fixed[:2] if fixed else triangles[0][:2]
    x, y = vertices[a]
    bx, by = vertices[b]
    length = math.hypot(bx - x, by - y)
    if length == 0:
        raise ValueError(f"{instance}: support frame requires distinct positions")
    nx, ny = -(by - y) / length, (bx - x) / length

    def offset(i):
        return abs(nx * (vertices[i][0] - x) + ny * (vertices[i][1] - y))

    c = max(fixed or range(len(vertices)), key=offset)
    if offset(c) <= 1e-12 * length:
        raise ValueError(f"{instance}: physical support requires three noncollinear fixed vertices")
    zero_seed = fixed or ((a, b, c) if gauge else ())
    seed = shell.seed_z_mm
    if seed and (len(seed) != len(vertices) or not all(map(math.isfinite, seed))):
        raise ValueError(f"{instance}: supply one finite seed Z offset in mm per vertex")
    if seed and any(seed[i] != 0 for i in zero_seed):
        raise ValueError(f"{instance}: seed must leave fixed or gauge vertices unchanged")
    boundary = tuple(edge for edge, sharing in incident.items() if len(sharing) == 1)
    samples = tuple(
        shell.panel.bind(f"shell sample {i}", point)
        for i, point in enumerate(shell.sample_points_xy_mm, 1)
    )
    return boundary, (a, b, c, nx, ny) if gauge else None, samples


class _PanelSystem:
    def __init__(self, ng, netgen, shell, layout, gravity, load):
        import numpy as np
        from scipy.sparse import coo_matrix

        self.shell = shell
        vertices, triangles = shell.panel.mesh.vertices, shell.panel.mesh.triangles
        boundary, gauge, samples = layout
        raw = netgen.Mesh(dim=2)
        raw.Add(netgen.FaceDescriptor(surfnr=1, domin=1, bc=1))
        points = [raw.Add(netgen.MeshPoint(netgen.Pnt(x, y, 0))) for x, y in vertices]
        for tri in triangles:
            raw.Add(netgen.Element2D(1, [points[i] for i in tri]))
        for i, j in boundary:
            raw.Add(netgen.Element1D([points[i], points[j]], index=1))
        self.mesh = ng.Mesh(raw)
        self.elements = {
            frozenset(v.nr for v in element.vertices): element for element in self.mesh.Elements()
        }
        self.scalar_space = ng.H1(self.mesh, order=3)
        self.u_space = self.scalar_space**3
        self.space = ng.FESpace([self.u_space, ng.H1(self.mesh, order=3) ** 2])
        self.vertex_dofs = [tuple(self.u_space.GetDofNrs(vertex)) for vertex in self.mesh.vertices]
        self.u_size = self.u_space.ndof
        eye = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
        if shell.fixed_vertices:
            rows = [(i, direction) for i in shell.fixed_vertices for direction in eye]
        elif gauge is not None:
            # At rest these remove the six rigid modes, not any director DOFs.
            a, b, c, nx, ny = gauge
            rows = [(a, direction) for direction in eye] + [
                (b, (nx, ny, 0)),
                (b, eye[2]),
                (c, eye[2]),
            ]
        else:
            rows = []
        entries = [
            (row, dof, value)
            for row, (i, direction) in enumerate(rows)
            for dof, value in zip(self.vertex_dofs[i], direction, strict=True)
            if value != 0
        ]
        r, col, values = zip(*entries, strict=True) if entries else ((), (), ())
        self.constraints = coo_matrix(
            (values, (r, col)), shape=(len(rows), self.space.ndof)
        ).tocsc()

        u, directors = self.space.TrialFunction()
        _, strain, curvature, shear = _shell_fields(ng, u, directors)

        def energy(tensor, stiffness):
            x, y, xy = tensor[0, 0], tensor[1, 1], tensor[0, 1]
            return (
                stiffness.longitudinal * (x * x + y * y) / 2
                + stiffness.coupling * x * y
                + 2 * stiffness.shear * xy * xy
            )

        density = energy(strain, shell.stiffness.membrane) + energy(
            curvature, shell.stiffness.bending
        )
        density += shell.transverse_shear_n_per_mm / 2 * (shear * shear)
        if shell.mass_per_area_kg_mm2 is not None:
            local = shell.pose.inverse().apply_direction(gravity)
            density -= load * shell.mass_per_area_kg_mm2 * (ng.CF(local) * u)
        self.form = ng.BilinearForm(self.space, symmetric=True)
        self.form += ng.Variation(density * ng.dx(bonus_intorder=4)).Compile()
        self.solution = ng.GridFunction(self.space)
        self.residual = self.solution.vec.CreateVector()
        self.values = self.solution.vec.FV().NumPy()
        if shell.seed_z_mm:
            linear = ng.GridFunction(ng.H1(self.mesh, order=1))
            for vertex, z in zip(self.mesh.vertices, shell.seed_z_mm, strict=True):
                (index,) = linear.space.GetDofNrs(vertex)
                linear.vec[index] = z
            seeded_u, seeded_director = self.solution.components
            seeded_u.Set(ng.CF((0, 0, linear)))
            # Start the director normal to the seed instead of introducing artificial transverse shear.
            gradient = ng.Grad(seeded_u)
            normal = ng.Normalize(ng.CF((-gradient[2, 0], -gradient[2, 1], 1)))
            seeded_director.Set(ng.CF((normal[0], normal[1])) / (1 + normal[2]))
        self.multipliers = np.zeros(len(rows))
        self.samples = tuple(_ShellPoint(ng, self, landmark, 0) for landmark in samples)

    def errors(self):
        self.form.Apply(self.solution.vec, self.residual)
        return (
            self.residual.FV().NumPy() + self.constraints.T @ self.multipliers,
            self.constraints @ self.values,
        )

    def tangent(self):
        import numpy as np
        from scipy.sparse import bmat, coo_matrix

        self.form.AssembleLinearization(self.solution.vec)
        rows, cols, data = self.form.mat.COO()
        hessian = coo_matrix(
            (np.asarray(data), (np.asarray(rows), np.asarray(cols))),
            shape=(self.space.ndof, self.space.ndof),
        ).tocsc()
        hessian.eliminate_zeros()
        if not len(self.multipliers):
            return hessian
        return bmat([[hessian, self.constraints.T], [self.constraints, None]], format="csc")

    def result(self, ng, norms):
        shell = self.shell
        vertices = shell.panel.mesh.vertices
        shape = DeformedPanel(
            shell.panel,
            tuple(
                shell.pose.apply_point(
                    (x + float(self.values[ix]), y + float(self.values[iy]), float(self.values[iz]))
                )
                for (x, y), (ix, iy, iz) in zip(vertices, self.vertex_dofs, strict=True)
            ),
        )
        reactions = (
            tuple(
                SupportReaction(i, shell.pose.apply_direction((-float(mx), -float(my), -float(mz))))
                for i, (mx, my, mz) in zip(
                    shell.fixed_vertices, self.multipliers.reshape((-1, 3)), strict=True
                )
            )
            if shell.fixed_vertices
            else ()
        )
        _, strain, _, _ = _shell_fields(ng, *self.solution.components)
        peak = 0.0
        for triangle in shell.panel.mesh.triangles:
            a, b, c = (vertices[i] for i in triangle)
            for weights in ((2 / 3, 1 / 6, 1 / 6), (1 / 6, 2 / 3, 1 / 6), (1 / 6, 1 / 6, 2 / 3)):
                x, y = (
                    sum(w * p[j] for w, p in zip(weights, (a, b, c), strict=True)) for j in (0, 1)
                )
                g11, g12, _, g22 = strain(self.mesh(x, y))
                peak = max(peak, abs(g11 + g22) / 2 + math.hypot((g11 - g22) / 2, g12))
        positions = tuple(tuple(map(float, sample.evaluate()[0])) for sample in self.samples)
        return PanelEquilibrium(shape, *norms, peak, reactions, positions)


def _gauges(panels, joins, loaded):
    neighbors = [set() for _ in panels]
    for join in joins:
        a, b = join.sides
        neighbors[a].add(b)
        neighbors[b].add(a)
    gauges, remaining = set(), set(range(len(panels)))
    while remaining:
        first = min(remaining)
        component, pending = {first}, [first]
        while pending:
            found = neighbors[pending.pop()] - component
            component.update(found)
            pending.extend(found)
        remaining -= component
        if not any(panels[i].fixed_vertices for i in component):
            if loaded:
                names = ", ".join(panels[i].panel.instance.instance_id for i in sorted(component))
                raise ValueError(
                    f"{names}: gravity requires physical support on the connected component"
                )
            gauges.add(first)
    return gauges


def solve_shell_equilibrium(
    panels: tuple[ShellPanel, ...],
    *,
    stitches: tuple[StitchSeam, ...] = (),
    bonds: tuple[RegisteredGlueBond, ...] = (),
    pieces: tuple[PatternPiece, ...] = (),
    contact: ContactSettings | None = None,
    gravity_m_s2: Vector3 = (0, 0, 0),
    load_steps: int = 3,
    max_iterations: int = 30,
) -> EquilibriumResult:
    """Solve shells with ideal joins and, if requested, frictionless skin contact."""
    if not panels or len({p.panel.instance.instance_id for p in panels}) != len(panels):
        raise ValueError("Supply at least one shell panel with unique instance IDs")
    if len(gravity_m_s2) != 3 or not all(map(math.isfinite, gravity_m_s2)):
        raise ValueError("Gravity must be a finite XYZ acceleration in m/s²")
    if (
        type(load_steps) is not int
        or load_steps < 1
        or type(max_iterations) is not int
        or max_iterations < 0
    ):
        raise ValueError("Load steps must be positive and the Newton iteration budget nonnegative")
    loaded = any(gravity_m_s2)
    seams = _bind_seams(
        stitches, tuple(p.panel for p in panels), tuple(p.thickness_mm for p in panels)
    )
    patches = _bind_bonds(
        bonds, tuple(p.panel for p in panels), tuple(p.thickness_mm for p in panels), pieces
    )
    gauges = _gauges(panels, (*seams, *patches), loaded)
    layouts = tuple(_layout(panel, loaded, i in gauges) for i, panel in enumerate(panels))
    try:
        import ngsolve as ng
        import numpy as np
        from netgen import meshing
        from scipy.sparse import block_diag, bmat, coo_matrix, diags
        from scipy.sparse.linalg import MatrixRankWarning, spsolve
    except ModuleNotFoundError as error:
        if error.name not in ("ngsolve", "netgen", "numpy", "scipy"):
            raise
        raise RuntimeError(f"Optional shell equilibrium backend is missing {error.name}") from error

    load = ng.Parameter(0)
    systems = tuple(
        _PanelSystem(ng, meshing, panel, layout, gravity_m_s2, load)
        for panel, layout in zip(panels, layouts, strict=True)
    )
    ends = np.cumsum([s.space.ndof + len(s.multipliers) for s in systems])
    offsets = (0, *ends[:-1])
    collision = (
        _ShellContact(ng, systems, offsets, ends[-1], contact, seams, patches, bonds)
        if contact is not None
        else None
    )

    def compile_pairs(join, pairs):
        a, b = join.sides
        return tuple(
            (
                _ShellPoint(ng, systems[a], left, join.offsets[0]),
                _ShellPoint(ng, systems[b], right, join.offsets[1]),
            )
            for left, right in pairs
        )

    point_pairs = tuple(compile_pairs(seam, seam.pairs) for seam in seams)
    patch_points = tuple(
        tuple(compile_pairs(patch, cell.pairs) for cell in patch.cells) for patch in patches
    )
    join_multipliers = np.zeros(3 * (sum(map(len, point_pairs)) + sum(map(len, patch_points))))

    def join_state():
        rows, cols, data, gaps, outcomes, bonded = [], [], [], [], [], []
        bond_errors = []

        def eval_pair(sides, left, right, row, weight):
            p, jp, normal = left.evaluate()
            q, jq, _ = right.evaluate()
            for sample, derivative, i in ((left, jp, sides[0]), (right, -jq, sides[1])):
                dofs = sample.dofs.ravel() + offsets[i]
                rows.extend(np.repeat(np.arange(row, row + 3), len(dofs)))
                cols.extend(np.tile(dofs, 3))
                data.extend(weight * derivative.ravel())
            return p, q, normal

        for seam, pairs in zip(seams, point_pairs, strict=True):
            results = []
            for (first, second), (left, right) in zip(seam.preview.pairs, pairs, strict=True):
                p, q, _ = eval_pair(seam.sides, left, right, len(gaps), 1)
                gap = p - q
                gaps.extend(gap)
                results.append(
                    StitchPairResult(
                        first,
                        second,
                        tuple(map(float, p)),
                        tuple(map(float, q)),
                        float(np.linalg.norm(gap)),
                    )
                )
            outcomes.append(StitchSeamResult(seam.preview.proposal.seam_id, tuple(results)))
        for patch, cells in zip(patches, patch_points, strict=True):
            results, errors = [], []
            for cell, points in zip(patch.cells, cells, strict=True):
                row = len(gaps)
                average = np.zeros(3)
                samples = []
                weight = 1 / len(points)
                for (left, right), (source, target) in zip(points, cell.pairs, strict=True):
                    p, q, normal = eval_pair(patch.sides, left, right, row, weight)
                    separation = q - p
                    opening = float(separation @ normal)
                    slip = float(np.linalg.norm(separation - opening * normal))
                    average -= weight * separation
                    samples.append(
                        GlueSampleResult(
                            source.rest_point,
                            target.rest_point,
                            cell.area_mm2 * weight,
                            opening,
                            slip,
                        )
                    )
                # The row is an area average. Its multiplier is a cell force in N,
                # equivalent to integrating a piecewise constant traction over the cell.
                traction = tuple(
                    float(-value / cell.area_mm2) for value in join_multipliers[row : row + 3]
                )
                results.append(GlueCellResult(tuple(samples), traction))
                gaps.extend(average)
                errors.append(float(np.linalg.norm(average)))
            bonded.append(GlueBondResult(patch.joint_id, tuple(results)))
            bond_errors.append(max(errors))
        jacobian = coo_matrix((data, (rows, cols)), shape=(len(gaps), ends[-1])).tocsc()
        jacobian.eliminate_zeros()
        return jacobian, np.asarray(gaps), tuple(outcomes), tuple(bonded), bond_errors

    def state(positions=None):
        jacobian, join_gaps, outcomes, bonded, bond_errors = join_state()
        join_force = jacobian.T @ join_multipliers
        contact_results, active = (), ()
        if collision is not None and positions is not None:
            contact_force, contact_results, active = collision.response(positions)
            join_force += contact_force
        errors, norms, scaled = [], [], []
        for system, start in zip(systems, offsets, strict=True):
            residual, gap = system.errors()
            residual += join_force[start : start + system.space.ndof]
            errors.append(np.concatenate((residual, gap)))
            norms.append(
                (
                    float(np.linalg.norm(residual[: system.u_size], np.inf)),
                    float(np.linalg.norm(residual[system.u_size :], np.inf)),
                    float(np.max(np.abs(gap), initial=0)),
                )
            )
            scaled.extend(
                (norms[-1][0] / _FORCE_TOL, norms[-1][1] / _MOMENT_TOL, norms[-1][2] / _GAP_TOL)
            )
        scaled.extend(pair.gap_mm / _GAP_TOL for seam in outcomes for pair in seam.pairs)
        scaled.extend(error / _GAP_TOL for error in bond_errors)
        merit = float(np.linalg.norm(scaled, np.inf)) if np.all(np.isfinite(scaled)) else math.inf
        return (
            errors,
            norms,
            merit,
            jacobian,
            join_gaps,
            outcomes,
            bonded,
            bond_errors,
            contact_results,
            active,
        )

    failure = None
    steps = load_steps if loaded else 1
    positions = collision.positions() if collision is not None else None
    if collision is not None:
        diagnostics = collision.diagnose(positions)
        infeasible = next(
            (p for p in diagnostics if p.clearance_mm is not None and p.clearance_mm <= 1e-8), None
        )
        if infeasible is not None:
            _, norms, _, _, _, outcomes, bonded, _, _, _ = state()
            return EquilibriumResult(
                tuple(s.result(ng, n) for s, n in zip(systems, norms, strict=True)),
                0,
                False,
                f"{infeasible.first_instance} / {infeasible.second_instance}: contact requires a strictly "
                f"feasible start; clearance {infeasible.clearance_mm:g} mm",
                outcomes,
                bonded,
                diagnostics,
            )
    for increment in range(1, steps + 1):
        fraction = increment / steps
        load.Set(fraction)
        (
            errors,
            norms,
            merit,
            jacobian,
            join_gaps,
            outcomes,
            bonded,
            bond_errors,
            contact_results,
            active,
        ) = state(positions)
        for _ in range(max_iterations):
            if not math.isfinite(merit) or merit <= 1:
                break
            tangent = block_diag([system.tangent() for system in systems], format="csc")
            if collision is not None and active:
                tangent += collision.tangent(active)
            if len(join_multipliers):
                # The offset Jacobian enters both force balance and the constraint rows.
                # Use the shell Hessian as the quasi-Newton block for curved join constraints.
                tangent = bmat([[tangent, jacobian.T], [jacobian, None]], format="csc")
                # Stabilize the correction along free hinges and redundant multiplier modes.
                # The residual and acceptance still use the exact, undamped equations.
                shifts = np.full(tangent.shape[0], -1e-9)
                for system, start in zip(systems, offsets, strict=True):
                    shifts[start : start + system.space.ndof] = 1e-6
                tangent += diags(shifts)
            rhs = -np.concatenate((*errors, join_gaps))
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", MatrixRankWarning)
                    correction = spsolve(tangent, rhs)
            except MatrixRankWarning:
                failure = "singular Newton tangent"
                break
            if not np.all(np.isfinite(correction)):
                failure = "nonfinite Newton correction"
                break
            storage = [(s.values.copy(), s.multipliers.copy()) for s in systems]
            previous_joins = join_multipliers.copy()
            *updates, join_update = np.split(correction, ends)
            factor = 1.0
            collision_blocked = True
            for trial in range(16):
                if factor <= 0:
                    continue
                for s, (previous, multipliers), update in zip(
                    systems, storage, updates, strict=True
                ):
                    s.values[:] = previous + factor * update[: s.space.ndof]
                    s.multipliers[:] = multipliers + factor * update[s.space.ndof :]
                join_multipliers[:] = previous_joins + factor * join_update
                attempted_positions = collision.positions() if collision is not None else None
                if collision is not None and not collision.clear_step(
                    positions, attempted_positions
                ):
                    if trial == 0:
                        # The safe fraction can be smaller than the backtracking budget can reach.
                        factor = min(
                            0.5, 0.9 * collision.step_limit(positions, attempted_positions)
                        )
                    else:
                        factor *= 0.5
                    continue
                collision_blocked = False
                try:
                    attempted = state(attempted_positions)
                except _CollapsedShellFace:
                    factor *= 0.5
                    continue
                if attempted[2] < merit:
                    (
                        errors,
                        norms,
                        merit,
                        jacobian,
                        join_gaps,
                        outcomes,
                        bonded,
                        bond_errors,
                        contact_results,
                        active,
                    ) = attempted
                    positions = attempted_positions
                    break
                factor *= 0.5
            else:
                for s, (previous, multipliers) in zip(systems, storage, strict=True):
                    s.values[:], s.multipliers[:] = previous, multipliers
                join_multipliers[:] = previous_joins
                failure = (
                    "Newton line search stalled: no collision-free trial"
                    if collision_blocked
                    else "Newton line search stalled"
                )
                break
        if merit > 1:
            offenders = [
                s.shell.panel.instance.instance_id
                for s, (f, m, g) in zip(systems, norms, strict=True)
                if not (f <= _FORCE_TOL and m <= _MOMENT_TOL and g <= _GAP_TOL)
            ]
            offenders.extend(
                seam.seam_id
                for seam in outcomes
                if any(not p.gap_mm <= _GAP_TOL for p in seam.pairs)
            )
            offenders.extend(
                bond.joint_id
                for bond, error in zip(bonded, bond_errors, strict=True)
                if not error <= _GAP_TOL
            )
            if not offenders and collision is not None:
                offenders.extend(
                    f"{p.first_instance} / {p.second_instance}" for p in contact_results if p.active
                )
            failure = failure or (
                "iteration budget exhausted" if math.isfinite(merit) else "nonfinite residual"
            )
            failure = f"{', '.join(offenders)}: {failure} at load fraction {fraction:g}"
            break
    return EquilibriumResult(
        tuple(s.result(ng, n) for s, n in zip(systems, norms, strict=True)),
        fraction,
        failure is None,
        failure,
        outcomes,
        bonded,
        contact_results,
    )
