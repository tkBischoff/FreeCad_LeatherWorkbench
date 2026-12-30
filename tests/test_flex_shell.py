"""FL4 numerical trial. Not a workbench solver or a contact integration."""

import math
import unittest


def _candidate():
    import ngsolve as ng
    from ngsolve.meshes import MakeStructured2DMesh
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import spsolve

    return ng, MakeStructured2DMesh, np, coo_matrix, spsolve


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


def _section(ng, x):
    return ng.IfPos(1e-8 - (ng.x - x) ** 2, 1, 0)


def _coupon(ng, mesh, rigidities, np, coo_matrix, spsolve):
    space = ng.FESpace([
        ng.H1(mesh, order=3) ** 3, ng.H1(mesh, order=3) ** 2,
        *(ng.NumberSpace(mesh) for _ in range(7)),
    ])
    u, parameters, lx, ly, lz, lat, bend, roll, end = space.TrialFunction()
    f, strain, curvature, shear = _shell_fields(ng, u, parameters)
    left, right = ng.Parameter(10), ng.Parameter(10)
    d11 = ng.IfPos(50 - ng.x, left, right)
    tangent = ng.Normalize(f[:, 0])
    transverse = ng.Normalize(f[:, 1])
    angle = math.pi / 6
    form = ng.BilinearForm(space, symmetric=True)
    area = ng.dx(bonus_intorder=4)
    edges = ng.dx(element_boundary=True, bonus_intorder=4)
    form += ng.Variation((
        500 * (ng.InnerProduct(strain, strain) + shear * shear)
        + d11 / 2 * ng.InnerProduct(curvature, curvature)
    ) * area).Compile()
    # Integral constraints remove only the global frame, not end-edge DOFs.
    form += ng.Variation((
        _section(ng, 0) * (
            lx * u[0] + ly * u[1] + lz * u[2]
            + lat * tangent[1] + bend * tangent[2] + roll * transverse[2]
        )
        + _section(ng, 100) * end * (ng.sin(angle) * tangent[0] + ng.cos(angle) * tangent[2])
    ) * edges).Compile()

    solution = ng.GridFunction(space)
    s = ng.x / 100
    seed = s * angle
    radius = 100 / angle
    solution.components[0].Set(ng.CF((
        radius * ng.sin(seed) - ng.x, 0, radius * (ng.cos(seed) - 1) + 5 * s**2 * (1 - s)**3,
    )))
    solution.components[1].Set(ng.CF((ng.tan(seed / 2), 0)))
    residual = solution.vec.CreateVector()
    base = solution.vec.CreateVector()
    values = solution.vec.FV().NumPy()
    errors = residual.FV().NumPy()
    # Continue in material contrast, without prescribing either segment's curvature.
    for cap in (10, 20, 40, 80) if max(rigidities) > 10 else (10,):
        left.Set(min(cap, rigidities[0]))
        right.Set(min(cap, rigidities[1]))
        form.Apply(solution.vec, residual)
        for _ in range(35):
            if np.linalg.norm(errors, np.inf) <= 1e-7:
                break
            form.AssembleLinearization(solution.vec)
            rows, cols, entries = form.mat.COO()
            matrix = coo_matrix((np.asarray(entries), (np.asarray(rows), np.asarray(cols))),
                                shape=(space.ndof, space.ndof)).tocsc()
            step = spsolve(matrix, errors)
            base.data = solution.vec
            previous = np.linalg.norm(errors)
            for exponent in range(15):
                values[:] = base.FV().NumPy() - (0.5 ** exponent) * step
                form.Apply(solution.vec, residual)
                norm = np.linalg.norm(errors)
                if norm < previous or (exponent == 0 and norm < 10):
                    break
            else:
                raise RuntimeError(f"coupon line search stalled at D11 cap {cap}; residual {previous:.3g}")
        else:
            raise RuntimeError(f"coupon Newton limit at D11 cap {cap}; residual {np.linalg.norm(errors, np.inf):.3g}")

    u, parameters, *_ = solution.components
    f, *_ = _shell_fields(ng, u, parameters)
    tangent = ng.Normalize(f[:, 0])
    angles = []
    for x in (0, 50, 100):
        tx, tz = (ng.Integrate(_section(ng, x) * tangent[i] * edges, mesh) for i in (0, 2))
        angles.append(math.degrees(math.atan2(-tz, tx)))
    return (angles[1] - angles[0], angles[2] - angles[1]), np.linalg.norm(errors, np.inf)


class NGSolveShellTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.candidate = _candidate()
        except ModuleNotFoundError as error:
            if error.name not in ("ngsolve", "netgen", "scipy"):
                raise
            raise unittest.SkipTest(f"Optional FL4 shell trial requires {error.name}") from error

    def test_shell_affine_kinematics(self):
        ng, make_mesh, *_ = self.candidate
        mesh = make_mesh(quads=True, nx=4, ny=4)
        displacement = ng.GridFunction(ng.H1(mesh, order=3) ** 3)
        director = ng.GridFunction(ng.H1(mesh, order=3) ** 2)
        for u, d, g11 in (
            ((-ng.x, 0, -ng.x), (1, 0), 0),
            ((0.1 * ng.x, 0, 0), (0, 0), 0.105),
        ):
            displacement.Set(ng.CF(u))
            director.Set(ng.CF(d))
            _, strain, curvature, shear = _shell_fields(ng, displacement, director)
            for error in (strain[0, 0] - g11, strain[0, 1], strain[1, 1]):
                self.assertLessEqual(ng.Integrate(error * error, mesh) ** 0.5, 1e-10)
            self.assertLessEqual(ng.Integrate(ng.InnerProduct(curvature, curvature), mesh) ** 0.5, 1e-10)
            self.assertLessEqual(ng.Integrate(shear * shear, mesh) ** 0.5, 1e-10)

    def test_coupon_and_cylinder_refinement(self):
        ng, make_mesh, np, coo_matrix, spsolve = self.candidate
        cases = (
            ((10, 10), (15, 15)),
            ((80, 10), (10 / 3, 80 / 3)),
            ((10, 80), (80 / 3, 10 / 3)),
        )
        rotations = {d: [] for d, _ in cases}
        energies = []
        for h in (5, 2.5, 1.25):
            mesh = make_mesh(quads=True, nx=int(100 / h), ny=int(10 / h),
                             mapping=lambda x, y: (100 * x, 10 * y - 5))
            displacement = ng.GridFunction(ng.H1(mesh, order=3) ** 3)
            director = ng.GridFunction(ng.H1(mesh, order=3) ** 2)
            angle = ng.x / 50
            displacement.Set(ng.CF((50 * ng.sin(angle) - ng.x, 0, 50 * (ng.cos(angle) - 1))))
            director.Set(ng.CF((ng.tan(angle / 2), 0)))
            _, _, curvature, _ = _shell_fields(ng, displacement, director)
            energy = ng.Integrate(4 * ng.InnerProduct(curvature, curvature), mesh, order=10)
            energies.append(energy)
            print(f"\nFL4 cylinder h={h:g}: {energy:.9f} N mm", flush=True)
            for d, _ in cases:
                with self.subTest(h=h, d=d):
                    angles, residual = _coupon(ng, mesh, d, np, coo_matrix, spsolve)
                    rotations[d].append(angles)
                    print(f"FL4 coupon h={h:g}, D11={d}: {angles}, residual={residual:.3g}", flush=True)
                    self.assertLessEqual(residual, 1e-7)
        self.assertAlmostEqual(energies[-1], 1.6, delta=0.032)
        self.assertLess(abs(energies[-1] - energies[-2]), 0.016)
        for d, expected in cases:
            if len(rotations[d]) != 3:  # A mesh-level subtest already reported the failure.
                continue
            with self.subTest(d=d):
                for actual, previous, reference in zip(rotations[d][-1], rotations[d][-2], expected, strict=True):
                    self.assertAlmostEqual(actual, reference, delta=0.2)
                    self.assertLess(abs(actual - previous), 0.2)
