"""Optional ordinary-Python shell equilibrium, before joins and contact."""

from collections import defaultdict
from dataclasses import dataclass
import math
import warnings

from .flex_material import ShellStiffness
from .flex_mesh import DeformedPanel, MeshedPanel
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


@dataclass(frozen=True)
class EquilibriumResult:
    """On failure, diagnostics refer to the last iterate at the attempted load fraction."""

    panels: tuple[PanelEquilibrium, ...]
    load_fraction: float
    converged: bool
    failure: str | None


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


def _layout(shell: ShellPanel, loaded: bool):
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
        raise ValueError(f"{instance}: solve requires one edge-connected mesh with no unused vertices")

    for stiffness in (shell.stiffness.membrane, shell.stiffness.bending):
        if not (abs(stiffness.coupling) < stiffness.longitudinal < math.inf
                and 0 < stiffness.shear < math.inf):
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
    if (loaded or fixed) and len(fixed) < 3:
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
    zero_seed = fixed or (a, b, c)
    seed = shell.seed_z_mm
    if seed and (len(seed) != len(vertices) or not all(map(math.isfinite, seed))):
        raise ValueError(f"{instance}: supply one finite seed Z offset in mm per vertex")
    if seed and any(seed[i] != 0 for i in zero_seed):
        raise ValueError(f"{instance}: seed must leave fixed or gauge vertices unchanged")
    boundary = tuple(edge for edge, sharing in incident.items() if len(sharing) == 1)
    return boundary, (a, b, c, nx, ny)


class _PanelSystem:
    def __init__(self, ng, netgen, shell, layout, gravity, load):
        import numpy as np
        from scipy.sparse import coo_matrix

        self.shell = shell
        vertices, triangles = shell.panel.mesh.vertices, shell.panel.mesh.triangles
        boundary, (a, b, c, nx, ny) = layout
        raw = netgen.Mesh(dim=2)
        raw.Add(netgen.FaceDescriptor(surfnr=1, domin=1, bc=1))
        points = [raw.Add(netgen.MeshPoint(netgen.Pnt(x, y, 0))) for x, y in vertices]
        for tri in triangles:
            raw.Add(netgen.Element2D(1, [points[i] for i in tri]))
        for i, j in boundary:
            raw.Add(netgen.Element1D([points[i], points[j]], index=1))
        self.mesh = ng.Mesh(raw)
        u_space = ng.H1(self.mesh, order=3) ** 3
        self.space = ng.FESpace([u_space, ng.H1(self.mesh, order=3) ** 2])
        self.vertex_dofs = [tuple(u_space.GetDofNrs(vertex)) for vertex in self.mesh.vertices]
        self.u_size = u_space.ndof
        eye = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
        if shell.fixed_vertices:
            rows = [(i, direction) for i in shell.fixed_vertices for direction in eye]
        else:
            # At rest these remove the six rigid modes, not any director DOFs.
            rows = [(a, direction) for direction in eye] + [(b, (nx, ny, 0)), (b, eye[2]), (c, eye[2])]
        entries = [(row, dof, value) for row, (i, direction) in enumerate(rows)
                   for dof, value in zip(self.vertex_dofs[i], direction, strict=True) if value != 0]
        r, col, values = zip(*entries, strict=True)
        self.constraints = coo_matrix((values, (r, col)), shape=(len(rows), self.space.ndof)).tocsc()

        u, directors = self.space.TrialFunction()
        _, strain, curvature, shear = _shell_fields(ng, u, directors)

        def energy(tensor, stiffness):
            x, y, xy = tensor[0, 0], tensor[1, 1], tensor[0, 1]
            return (stiffness.longitudinal * (x * x + y * y) / 2
                    + stiffness.coupling * x * y + 2 * stiffness.shear * xy * xy)

        density = energy(strain, shell.stiffness.membrane) + energy(curvature, shell.stiffness.bending)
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
            self.solution.components[0].Set(ng.CF((0, 0, linear)))
        self.multipliers = np.zeros(len(rows))

    def errors(self):
        self.form.Apply(self.solution.vec, self.residual)
        return (self.residual.FV().NumPy() + self.constraints.T @ self.multipliers,
                self.constraints @ self.values)

    def tangent(self):
        import numpy as np
        from scipy.sparse import bmat, coo_matrix

        self.form.AssembleLinearization(self.solution.vec)
        rows, cols, data = self.form.mat.COO()
        hessian = coo_matrix((np.asarray(data), (np.asarray(rows), np.asarray(cols))),
                             shape=(self.space.ndof, self.space.ndof)).tocsc()
        hessian.eliminate_zeros()
        return bmat([[hessian, self.constraints.T], [self.constraints, None]], format="csc")

    def result(self, ng, norms):
        shell = self.shell
        vertices = shell.panel.mesh.vertices
        shape = DeformedPanel(shell.panel, tuple(
            shell.pose.apply_point((x + float(self.values[ix]), y + float(self.values[iy]), float(self.values[iz])))
            for (x, y), (ix, iy, iz) in zip(vertices, self.vertex_dofs, strict=True)
        ))
        reactions = tuple(
            SupportReaction(i, shell.pose.apply_direction((-float(mx), -float(my), -float(mz))))
            for i, (mx, my, mz) in zip(shell.fixed_vertices, self.multipliers.reshape((-1, 3)), strict=True)
        ) if shell.fixed_vertices else ()
        _, strain, _, _ = _shell_fields(ng, *self.solution.components)
        peak = 0.0
        for triangle in shell.panel.mesh.triangles:
            a, b, c = (vertices[i] for i in triangle)
            for weights in ((2/3, 1/6, 1/6), (1/6, 2/3, 1/6), (1/6, 1/6, 2/3)):
                x, y = (sum(w * p[j] for w, p in zip(weights, (a, b, c), strict=True)) for j in (0, 1))
                g11, g12, _, g22 = strain(self.mesh(x, y))
                peak = max(peak, abs(g11 + g22) / 2 + math.hypot((g11 - g22) / 2, g12))
        return PanelEquilibrium(shape, *norms, peak, reactions)


def solve_shell_equilibrium(
    panels: tuple[ShellPanel, ...], *, gravity_m_s2: Vector3 = (0, 0, 0),
    load_steps: int = 3, max_iterations: int = 30,
) -> EquilibriumResult:
    """Solve disconnected shells in one load sequence; later tasks add join laws."""
    if not panels or len({p.panel.instance.instance_id for p in panels}) != len(panels):
        raise ValueError("Supply at least one shell panel with unique instance IDs")
    if len(gravity_m_s2) != 3 or not all(map(math.isfinite, gravity_m_s2)):
        raise ValueError("Gravity must be a finite XYZ acceleration in m/s²")
    if type(load_steps) is not int or load_steps < 1 or type(max_iterations) is not int or max_iterations < 0:
        raise ValueError("Load steps must be positive and the Newton iteration budget nonnegative")
    loaded = any(gravity_m_s2)
    layouts = tuple(_layout(panel, loaded) for panel in panels)
    try:
        import ngsolve as ng
        from netgen import meshing
        import numpy as np
        from scipy.sparse import block_diag
        from scipy.sparse.linalg import MatrixRankWarning, spsolve
    except ModuleNotFoundError as error:
        if error.name not in ("ngsolve", "netgen", "numpy", "scipy"):
            raise
        raise RuntimeError(f"Optional shell equilibrium backend is missing {error.name}") from error

    load = ng.Parameter(0)
    systems = tuple(_PanelSystem(ng, meshing, panel, layout, gravity_m_s2, load)
                    for panel, layout in zip(panels, layouts, strict=True))

    def state():
        errors, norms, scaled = [], [], []
        for system in systems:
            residual, gap = system.errors()
            errors.append(np.concatenate((residual, gap)))
            norms.append((float(np.linalg.norm(residual[:system.u_size], np.inf)),
                          float(np.linalg.norm(residual[system.u_size:], np.inf)),
                          float(np.linalg.norm(gap, np.inf))))
            scaled.extend((norms[-1][0] / _FORCE_TOL, norms[-1][1] / _MOMENT_TOL, norms[-1][2] / _GAP_TOL))
        return errors, norms, float(np.linalg.norm(scaled, np.inf)) if np.all(np.isfinite(scaled)) else math.inf

    failure = None
    steps = load_steps if loaded else 1
    for increment in range(1, steps + 1):
        fraction = increment / steps
        load.Set(fraction)
        errors, norms, merit = state()
        for _ in range(max_iterations):
            if not math.isfinite(merit) or merit <= 1:
                break
            tangent = block_diag([system.tangent() for system in systems], format="csc")
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", MatrixRankWarning)
                    correction = spsolve(tangent, -np.concatenate(errors))
            except MatrixRankWarning:
                failure = "singular Newton tangent"
                break
            if not np.all(np.isfinite(correction)):
                failure = "nonfinite Newton correction"
                break
            storage = [(s.values.copy(), s.multipliers.copy()) for s in systems]
            updates = np.split(correction, np.cumsum([len(error) for error in errors])[:-1])
            for trial in range(16):
                factor = 0.5**trial
                for s, (previous, multipliers), update in zip(systems, storage, updates, strict=True):
                    s.values[:] = previous + factor * update[:s.space.ndof]
                    s.multipliers[:] = multipliers + factor * update[s.space.ndof:]
                attempted = state()
                if attempted[2] < merit:
                    errors, norms, merit = attempted
                    break
            else:
                for s, (previous, multipliers) in zip(systems, storage, strict=True):
                    s.values[:], s.multipliers[:] = previous, multipliers
                failure = "Newton line search stalled"
                break
        if merit > 1:
            offenders = ", ".join(s.shell.panel.instance.instance_id
                                  for s, (f, m, g) in zip(systems, norms, strict=True)
                                  if not (f <= _FORCE_TOL and m <= _MOMENT_TOL and g <= _GAP_TOL))
            failure = failure or ("iteration budget exhausted" if math.isfinite(merit) else "nonfinite residual")
            failure = f"{offenders}: {failure} at load fraction {fraction:g}"
            break
    return EquilibriumResult(tuple(s.result(ng, n) for s, n in zip(systems, norms, strict=True)),
                             fraction, failure is None, failure)
