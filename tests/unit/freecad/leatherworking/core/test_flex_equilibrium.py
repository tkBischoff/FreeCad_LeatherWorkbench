import math
import unittest
from dataclasses import replace

from freecad.leatherworking.core.flex_equilibrium import (
    ShellPanel,
    _layout,
    _PanelSystem,
    _shell_fields,
    solve_shell_equilibrium,
)
from freecad.leatherworking.core.flex_material import EstimatedMaterial
from freecad.leatherworking.core.flex_mesh import MeshedPanel, RestMesh
from freecad.leatherworking.core.patterns import PatternInstance
from freecad.leatherworking.core.transforms import Frame, RigidTransform

_MESH = RestMesh(
    ((0, 0), (10, 0), (10, 10), (0, 10), (5, 5)),
    ((0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)),
    "grain",
)
_GRAVITY = (0, 0, -9.81)


def _shell(name, **options):
    stiffness = EstimatedMaterial(1000, 0.25, "synthetic").stiffness(2)
    return ShellPanel(
        MeshedPanel(PatternInstance(name, "square"), _MESH), stiffness, 1000, **options
    )


class ShellEquilibriumInputTests(unittest.TestCase):
    def test_gravity_requires_mass_and_physical_support(self):
        fixed = (0, 1, 2, 3)
        for shell, expected in (
            (_shell("no-mass", fixed_vertices=fixed), "no-mass.*mass per area"),
            (_shell("unsupported", mass_per_area_kg_mm2=0.002), "unsupported.*physical support"),
            (
                _shell("collinear", mass_per_area_kg_mm2=0.002, fixed_vertices=(0, 4, 2)),
                "collinear.*noncollinear",
            ),
        ):
            with (
                self.subTest(shell=shell.panel.instance.instance_id),
                self.assertRaisesRegex(ValueError, expected),
            ):
                solve_shell_equilibrium((shell,), gravity_m_s2=_GRAVITY)


class RealShellEquilibriumTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import ngsolve  # noqa: F401 - probe the optional solver dependency
            import scipy  # noqa: F401 - probe the optional solver dependency
        except ModuleNotFoundError as error:
            if error.name not in ("ngsolve", "netgen", "scipy"):
                raise
            raise unittest.SkipTest(f"Optional FL5 shell trial requires {error.name}") from error

    def assertVectorNear(self, actual, expected, tolerance):
        for value, reference in zip(actual, expected, strict=True):
            self.assertAlmostEqual(value, reference, delta=tolerance)

    def test_seed_director_follows_sloped_surface_without_changing_seed(self):
        import ngsolve as ng
        from netgen import meshing

        def height(x, y):
            return 0.25 * x - 0.5 * y

        shell = _shell("sloped", seed_z_mm=tuple(height(x, y) for x, y in _MESH.vertices))
        system = _PanelSystem(
            ng, meshing, shell, _layout(shell, False, False), (0, 0, 0), ng.Parameter(0)
        )
        u, parameters = system.solution.components
        _, strain, _, shear = _shell_fields(ng, u, parameters)
        p = system.mesh(3, 1)
        self.assertVectorNear(u(p), (0, 0, height(3, 1)), 1e-12)
        self.assertAlmostEqual(ng.Integrate(shear * shear, system.mesh) ** 0.5, 0, delta=1e-12)
        self.assertAlmostEqual(strain(p)[3], 0.125, delta=1e-12)
        q, r = parameters(p)
        norm = 1 + q * q + r * r
        self.assertVectorNear(
            tuple(x / norm for x in (2 * q, 2 * r, 2 - norm)),
            tuple(x / math.sqrt(1.3125) for x in (-0.25, 0.5, 1)),
            1e-12,
        )

    def test_two_free_instances_have_no_reactions_and_seed_is_not_a_load(self):
        pose = RigidTransform(Frame((20, -3, 4), (0, 1, 0), (1, 0, 0)))
        panels = (_shell("rotated", pose=pose), _shell("seeded", seed_z_mm=(0, 0, 0, 0, 0.1)))
        result = solve_shell_equilibrium(panels)
        self.assertTrue(result.converged, result.failure)
        for source, state in zip(panels, result.panels, strict=True):
            self.assertIs(state.shape.panel, source.panel)
            self.assertFalse(state.reactions)
            self.assertLess(state.sampled_peak_green_strain, 1e-7)
            for actual, (x, y) in zip(state.shape.vertices, _MESH.vertices, strict=True):
                self.assertVectorNear(actual, source.pose.apply_point((x, y, 0)), 1e-6)

    def test_gravity_reactions_balance_the_weight_in_world_axes(self):
        shell = _shell("supported", fixed_vertices=(0, 1, 2, 3), mass_per_area_kg_mm2=0.002)
        tilted = RigidTransform.around_axis((0, 0, 0), (1, 0, 0), angle=math.pi / 6)
        for panel in (shell, replace(shell, pose=tilted)):
            with self.subTest(pose=panel.pose):
                result = solve_shell_equilibrium((panel,), gravity_m_s2=_GRAVITY, load_steps=3)
                self.assertTrue(result.converged, result.failure)
                self.assertEqual(result.load_fraction, 1)
                (state,) = result.panels
                self.assertEqual(tuple(r.vertex for r in state.reactions), panel.fixed_vertices)
                self.assertVectorNear(
                    tuple(sum(r.force_n[i] for r in state.reactions) for i in range(3)),
                    (0, 0, 1.962),
                    1e-6,
                )
                for i in panel.fixed_vertices:
                    self.assertVectorNear(
                        state.shape.vertices[i],
                        panel.pose.apply_point((*_MESH.vertices[i], 0)),
                        1e-9,
                    )
                self.assertLess(state.shape.vertices[4][2], panel.pose.apply_point((5, 5, 0))[2])
                self.assertLessEqual(state.force_residual_n, 1e-8)
                self.assertLessEqual(state.director_residual_n_mm, 1e-8)
                self.assertLessEqual(state.constraint_gap_mm, 1e-9)

    def test_exhausted_budget_returns_named_unconverged_diagnostics(self):
        shell = _shell("supported", fixed_vertices=(0, 1, 2, 3), mass_per_area_kg_mm2=0.002)
        result = solve_shell_equilibrium(
            (shell,), gravity_m_s2=_GRAVITY, load_steps=3, max_iterations=0
        )
        self.assertFalse(result.converged)
        self.assertIn("supported: iteration budget exhausted", result.failure or "")
        self.assertEqual(result.load_fraction, 1 / 3)
        self.assertGreater(result.panels[0].force_residual_n, 1e-8)
