from dataclasses import replace
import unittest

from freecad.leatherworking.core.flex_bonds import GlueCell
from freecad.leatherworking.core.flex_contact import (
    ContactPanel, ContactSettings, _ipc, _pairs, _Skin, inspect_shell_contact, is_shell_contact_step_clear,
)
from freecad.leatherworking.core.flex_equilibrium import ShellPanel, solve_shell_equilibrium
from freecad.leatherworking.core.flex_material import EstimatedMaterial
from freecad.leatherworking.core.flex_mesh import DeformedPanel, MeshedPanel, RestMesh
from freecad.leatherworking.core.patterns import PatternInstance
from freecad.leatherworking.core.transforms import Frame, RigidTransform


_PLATE = RestMesh(
    ((0, 0), (10, 0), (10, 10), (0, 10), (5, 5)),
    ((0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)), "grain",
)


def _panel(name, z, thickness):
    meshed = MeshedPanel(PatternInstance(name, "plate"), _PLATE)
    return ContactPanel(DeformedPanel(meshed, tuple((x, y, z) for x, y in _PLATE.vertices)), thickness)


def _cross_panel(results):
    return next(p for p in results if p.first_instance != p.second_instance)


class ContactSettingsTests(unittest.TestCase):
    def test_invalid_activation_does_not_load_optional_backend(self):
        with self.assertRaisesRegex(ValueError, "activation"):
            ContactSettings(activation_mm=0)


class RealIPCContactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import ipctk
        except ModuleNotFoundError as error:
            if error.name != "ipctk":
                raise
            raise unittest.SkipTest("Optional FL8 IPC Toolkit is not installed") from error

    def test_clearance_penetration_and_swept_step_are_distinct(self):
        base = _panel("base", 0, 1)
        for spacing, expected in ((1, -0.5), (1.5, 0), (1.55, 0.05)):
            with self.subTest(spacing=spacing):
                result = _cross_panel(inspect_shell_contact((base, _panel("upper", spacing, 2))))
                self.assertAlmostEqual(result.clearance_mm, expected, delta=1e-8)
                self.assertAlmostEqual(result.penetration_mm, max(0, -expected), delta=1e-8)
        start = (base, _panel("upper", 2, 2))
        end = (base, _panel("upper", -2, 2))
        self.assertEqual(_cross_panel(inspect_shell_contact(start)).penetration_mm, 0)
        self.assertEqual(_cross_panel(inspect_shell_contact(end)).penetration_mm, 0)
        self.assertFalse(is_shell_contact_step_clear(start, end))
        self.assertTrue(is_shell_contact_step_clear(start, (base, _panel("upper", 3, 2))))

    def test_returning_strip_has_nonlocal_self_contact(self):
        center = ((0, 0), (4, 0), (8, 0), (10, 2), (8, 4), (4, 0.75), (0, 0.75))
        vertices = tuple((4 * i, y) for i in range(len(center)) for y in (0, 2))
        triangles = tuple(tri for i in range(0, len(vertices) - 2, 2)
                          for tri in ((i, i + 2, i + 1), (i + 2, i + 3, i + 1)))
        panel = MeshedPanel(PatternInstance("strip", "strip"), RestMesh(vertices, triangles, "grain"))
        flat = ContactPanel(DeformedPanel(panel, tuple((*xy, 0) for xy in vertices)), 1)
        (before,) = inspect_shell_contact((flat,))
        self.assertEqual(before.penetration_mm, 0)
        bent = ContactPanel(DeformedPanel(panel, tuple((x, y, z) for x, z in center for y in (0, 2))), 1)
        (after,) = inspect_shell_contact((bent,))
        self.assertEqual((after.first_instance, after.second_instance), ("strip", "strip"))
        self.assertGreaterEqual(after.penetration_mm, 0.25 - 1e-8)

    def test_join_exemptions_do_not_mask_remote_faces(self):
        ipc, np = _ipc()
        near = ((0, 0), (0.5, 0), (0, 0.5))
        remote = ((10, 0), (10.5, 0), (10, 0.5))
        skins = (_Skin("a", 1, (near, remote)), _Skin("b", 2, (near, remote)))
        segments = ((((0, 0), (0, 0)), ((0.5, 0), (0.5, 0))),)
        for seams, bonds, distance in (
            (((0, 1, segments),), (), 0),
            ((), ((0, 1, (GlueCell(near, near),)),), 1.5),
        ):
            with self.subTest(bond=bool(bonds)):
                pairs = _pairs(ipc, np, skins, ContactSettings(), seams, bonds)
                mixed = next(p for p in pairs if p.names == ("a", "b"))
                p = np.array([(*xy, z) for points, z in ((near, 0), (remote, 0), (near, distance), (remote, 2))
                              for xy in points])
                self.assertEqual(mixed.diagnose(p, inspect_intersections=True).penetration_mm, 0)
                q = p.copy()
                q[-3:, 2] = 1
                self.assertAlmostEqual(mixed.diagnose(q, inspect_intersections=True).penetration_mm, 0.5, delta=1e-8)
                self.assertFalse(mixed.continuous(p, q))
                q[-3:, 2] = -2
                self.assertFalse(mixed.continuous(p, q))


class RealShellContactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import ipctk
            import ngsolve
            import scipy
        except ModuleNotFoundError as error:
            if error.name not in ("ipctk", "ngsolve", "netgen", "scipy"):
                raise
            raise unittest.SkipTest(f"Optional FL8 shell/contact trial requires {error.name}") from error

    def test_contact_resists_a_supported_approach(self):
        panels = []
        for name, thickness, z, modulus, mass in (("base", 1, 0, 10000, 1e-6), ("upper", 2, 1.55, 100, 0.01)):
            panel = _panel(name, z, thickness).shape.panel
            pose = RigidTransform(Frame((0, 0, z), (1, 0, 0), (0, 0, 1)))
            panels.append(ShellPanel(panel, EstimatedMaterial(modulus, 0, "synthetic").stiffness(thickness),
                                     modulus, pose, mass, (0, 1, 2, 3), thickness_mm=thickness))
        base, upper = panels
        gravity = (0, 0, -9.81)
        control = solve_shell_equilibrium((base, upper), gravity_m_s2=gravity)
        self.assertTrue(control.converged, control.failure)
        self.assertLess(control.panels[1].shape.vertices[4][2] - control.panels[0].shape.vertices[4][2], 1.5)
        settings = ContactSettings()
        free = solve_shell_equilibrium((base, upper), contact=settings)
        self.assertTrue(free.converged, free.failure)
        self.assertFalse(_cross_panel(free.contact).active)
        self.assertEqual(_cross_panel(free.contact).force_on_first_n, (0, 0, 0))
        result = solve_shell_equilibrium((base, upper), gravity_m_s2=gravity, contact=settings)
        self.assertTrue(result.converged, result.failure)
        pair = _cross_panel(result.contact)
        self.assertTrue(pair.active)
        self.assertLessEqual(pair.penetration_mm, 1e-6)
        self.assertLess(pair.force_on_first_n[2], 0)
        colliding = replace(upper, pose=RigidTransform(Frame((0, 0, 1), (1, 0, 0), (0, 0, 1))))
        rejected = solve_shell_equilibrium((base, colliding), gravity_m_s2=gravity, contact=settings)
        self.assertFalse(rejected.converged)
        self.assertEqual(rejected.load_fraction, 0)
        self.assertIn("base / upper", rejected.failure or "")
        self.assertAlmostEqual(_cross_panel(rejected.contact).penetration_mm, 0.5, delta=1e-8)
