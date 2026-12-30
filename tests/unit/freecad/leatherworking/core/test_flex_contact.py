import unittest
from dataclasses import replace

from freecad.leatherworking.core.flex_bonds import GlueCell
from freecad.leatherworking.core.flex_contact import (
    ContactPanel,
    ContactSettings,
    _ipc,
    _pairs,
    _refine_punch_skin,
    _Skin,
    inspect_shell_contact,
    is_shell_contact_step_clear,
)
from freecad.leatherworking.core.flex_equilibrium import ShellPanel, solve_shell_equilibrium
from freecad.leatherworking.core.flex_material import EstimatedMaterial
from freecad.leatherworking.core.flex_mesh import DeformedPanel, MeshedPanel, RestMesh
from freecad.leatherworking.core.patterns import PatternInstance
from freecad.leatherworking.core.transforms import Frame, RigidTransform

_PLATE = RestMesh(
    ((0, 0), (10, 0), (10, 10), (0, 10), (5, 5)),
    ((0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)),
    "grain",
)


def _panel(name, z, thickness):
    meshed = MeshedPanel(PatternInstance(name, "plate"), _PLATE)
    return ContactPanel(
        DeformedPanel(meshed, tuple((x, y, z) for x, y in _PLATE.vertices)), thickness
    )


def _cross_panel(results):
    return next(p for p in results if p.first_instance != p.second_instance)


class ContactSettingsTests(unittest.TestCase):
    def test_invalid_activation_does_not_load_optional_backend(self):
        with self.assertRaisesRegex(ValueError, "activation"):
            ContactSettings(activation_mm=0)

    def test_refined_corners_share_the_split_edge_and_preserve_area(self):
        a, b, c, d = (0, 0), (4, 0), (4, 4), (0, 4)
        first, second = _refine_punch_skin(((a, b, c), (a, c, d)), ((((a, a),), 2),))

        def diagonal_edges(children):
            return {
                frozenset((p, q))
                for t in children
                for p, q in zip(t, (*t[1:], t[0]), strict=True)
                if p[0] == p[1] and q[0] == q[1]
            }

        self.assertEqual(diagonal_edges(first), diagonal_edges(second))
        (p,) = set().union(*diagonal_edges(first)) - {a, c}
        self.assertAlmostEqual(p[0], 2**0.5, delta=1e-12)
        areas = (
            (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
            for p, q, r in (*first, *second)
        )
        self.assertAlmostEqual(sum(areas) / 2, 16, delta=1e-12)


class RealIPCContactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import ipctk  # noqa: F401 - probe the optional contact dependency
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

    def test_swept_step_bound_can_be_smaller_than_fixed_backtracking_floor(self):
        ipc, np = _ipc()
        triangle = ((0, 0), (10, 0), (0, 10))
        skins = (_Skin("base", 1, (triangle,)), _Skin("upper", 2, (triangle,)))
        pair = next(
            p for p in _pairs(ipc, np, skins, ContactSettings()) if p.names == ("base", "upper")
        )
        start = np.array([(*xy, z) for z in (0, 2) for xy in triangle], dtype=float)
        for finish_z in (-2, -40000):
            with self.subTest(finish_z=finish_z):
                end = start.copy()
                end[3:, 2] = finish_z
                limit = pair.step_limit(start, end)
                self.assertGreater(limit, 0)
                self.assertLessEqual(limit, 0.5 / (2 - finish_z))
                self.assertTrue(pair.continuous(start, start + (0.9 * limit) * (end - start)))
                self.assertFalse(pair.continuous(start, end))

    def test_returning_strip_has_nonlocal_self_contact(self):
        center = ((0, 0), (4, 0), (8, 0), (10, 2), (8, 4), (4, 0.75), (0, 0.75))
        vertices = tuple((4 * i, y) for i in range(len(center)) for y in (0, 2))
        triangles = tuple(
            tri
            for i in range(0, len(vertices) - 2, 2)
            for tri in ((i, i + 2, i + 1), (i + 2, i + 3, i + 1))
        )
        panel = MeshedPanel(
            PatternInstance("strip", "strip"), RestMesh(vertices, triangles, "grain")
        )
        flat = ContactPanel(DeformedPanel(panel, tuple((*xy, 0) for xy in vertices)), 1)
        (before,) = inspect_shell_contact((flat,))
        self.assertEqual(before.penetration_mm, 0)
        bent = ContactPanel(
            DeformedPanel(panel, tuple((x, y, z) for x, z in center for y in (0, 2))), 1
        )
        (after,) = inspect_shell_contact((bent,))
        self.assertEqual((after.first_instance, after.second_instance), ("strip", "strip"))
        self.assertGreaterEqual(after.penetration_mm, 0.25 - 1e-8)

    def test_self_contact_across_a_narrow_slot(self):
        vertices = tuple((x, y) for y in (0, 3, 10, 20) for x in (0, 2, 2.5, 4.5))
        triangles = tuple(
            tri
            for j in range(3)
            for i in range(3)
            if i != 1 or j == 0
            for a in (4 * j + i,)
            for tri in ((a, a + 1, a + 5), (a, a + 5, a + 4))
        )
        panel = MeshedPanel(
            PatternInstance("slotted", "slotted"), RestMesh(vertices, triangles, "grain")
        )

        def surface(dx, dz):
            return (
                ContactPanel(
                    DeformedPanel(
                        panel,
                        tuple(
                            (
                                x + (dx if x > 2 and y == 20 else 0),
                                y,
                                dz if x > 2 and y >= 10 else 0,
                            )
                            for x, y in vertices
                        ),
                    ),
                    1,
                ),
            )

        # A flat narrow slot is below the skin model's prescribed clearance.
        # Start raised to isolate the swept crossing from that restriction.
        start, end = surface(0, 2), surface(-0.75, 0)
        self.assertEqual(inspect_shell_contact(start)[0].penetration_mm, 0)
        self.assertGreater(inspect_shell_contact(end)[0].penetration_mm, 0)
        self.assertFalse(is_shell_contact_step_clear(start, end))

    def test_fine_flat_plate_retains_local_self_contact_exemptions(self):
        vertices = tuple((x / 4, y / 4) for y in range(5) for x in range(5))
        triangles = tuple(
            tri
            for j in range(4)
            for i in range(4)
            for a in (5 * j + i,)
            for tri in ((a, a + 1, a + 6), (a, a + 6, a + 5))
        )
        panel = MeshedPanel(PatternInstance("fine", "fine"), RestMesh(vertices, triangles, "grain"))

        def surface(z):
            return (ContactPanel(DeformedPanel(panel, tuple((x, y, z) for x, y in vertices)), 1),)

        self.assertEqual(inspect_shell_contact(surface(0))[0].penetration_mm, 0)
        self.assertTrue(is_shell_contact_step_clear(surface(0), surface(2)))

    def test_adjacent_edge_collars_admit_the_shared_punch_only_locally(self):
        ipc, np = _ipc()
        a = ((0, 0), (1, 25), (0, 25))
        b = ((0, 25), (1, 25), (0, 50))
        remote = ((10, 0), (11, 0), (10, 1))
        skins = (_Skin("a", 1, (a, remote)), _Skin("b", 1, (b, remote)))
        punches = tuple(((0, y), (0, y)) for y in (0, 25, 50))
        seam = (0, 1, tuple(zip(punches, punches[1:])))
        p = np.array(
            [(*xy, 0) for xy in (*a, *remote)]
            + [(0, y, x) for x, y in b]
            + [(*xy, 2) for xy in remote],
            dtype=float,
        )
        unjoined = next(
            pair for pair in _pairs(ipc, np, skins, ContactSettings()) if pair.names == ("a", "b")
        )
        self.assertAlmostEqual(
            unjoined.diagnose(p, inspect_intersections=True).penetration_mm, 1, delta=1e-8
        )
        joined = next(
            pair
            for pair in _pairs(ipc, np, skins, ContactSettings(), (seam,))
            if pair.names == ("a", "b")
        )
        self.assertEqual(joined.diagnose(p, inspect_intersections=True).penetration_mm, 0)
        self.assertTrue(joined.continuous(p, p))
        q = p.copy()
        q[-3:, 2] = -2
        self.assertFalse(joined.continuous(p, q))

    def test_refined_punch_keeps_off_collar_crossing_protected(self):
        ipc, np = _ipc()
        punch = (0, 0)
        left = (punch, (0, 4), (-4, 0))
        right = (punch, (4, 0), (0, 4))
        # Pose the right skin with its second edge pointing down so the flats meet only at the punch.
        remote = ((-1.6, -1.6), (-2.1, -1.6), (-1.6, -2.1))
        a = _refine_punch_skin((left, remote), ((((punch, punch),), 2),))
        b = _refine_punch_skin((right, remote), ((((punch, punch),), 2),))
        self.assertEqual(a[1], (remote,))
        self.assertEqual(b[1], (remote,))
        skins = (_Skin("a", 1, (*a[0], remote)), _Skin("b", 1, (*b[0], remote)))
        p = np.array(
            [(*xy, 0) for t in skins[0].triangles for xy in t]
            + [(x, -y, 0) for t in b[0] for x, y in t]
            + [(*xy, 2) for xy in remote],
            dtype=float,
        )
        seam = (0, 1, (((punch, punch), (punch, punch)),))
        joined = next(
            pair
            for pair in _pairs(ipc, np, skins, ContactSettings(), (seam,))
            if pair.names == ("a", "b")
        )
        self.assertEqual(joined.diagnose(p, inspect_intersections=True).penetration_mm, 0)
        self.assertTrue(joined.continuous(p, p))
        q = p.copy()
        q[-3:, 2] = -2
        self.assertFalse(joined.continuous(p, q))
        unjoined = next(
            pair for pair in _pairs(ipc, np, skins, ContactSettings()) if pair.names == ("a", "b")
        )
        self.assertAlmostEqual(
            unjoined.diagnose(p, inspect_intersections=True).penetration_mm, 1, delta=1e-8
        )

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
                p = np.array(
                    [
                        (*xy, z)
                        for points, z in ((near, 0), (remote, 0), (near, distance), (remote, 2))
                        for xy in points
                    ]
                )
                self.assertEqual(mixed.diagnose(p, inspect_intersections=True).penetration_mm, 0)
                q = p.copy()
                q[-3:, 2] = 1
                self.assertAlmostEqual(
                    mixed.diagnose(q, inspect_intersections=True).penetration_mm, 0.5, delta=1e-8
                )
                self.assertFalse(mixed.continuous(p, q))
                q[-3:, 2] = -2
                self.assertFalse(mixed.continuous(p, q))


class RealShellContactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import ipctk  # noqa: F401 - probe the optional contact dependency
            import ngsolve  # noqa: F401 - probe the optional solver dependency
            import scipy  # noqa: F401 - probe the optional solver dependency
        except ModuleNotFoundError as error:
            if error.name not in ("ipctk", "ngsolve", "netgen", "scipy"):
                raise
            raise unittest.SkipTest(
                f"Optional FL8 shell/contact trial requires {error.name}"
            ) from error

    def test_contact_resists_a_supported_approach(self):
        panels = []
        for name, thickness, z, modulus, mass in (
            ("base", 1, 0, 10000, 1e-6),
            ("upper", 2, 1.55, 100, 0.01),
        ):
            panel = _panel(name, z, thickness).shape.panel
            pose = RigidTransform(Frame((0, 0, z), (1, 0, 0), (0, 0, 1)))
            panels.append(
                ShellPanel(
                    panel,
                    EstimatedMaterial(modulus, 0, "synthetic").stiffness(thickness),
                    modulus,
                    pose,
                    mass,
                    (0, 1, 2, 3),
                    thickness_mm=thickness,
                )
            )
        base, upper = panels
        gravity = (0, 0, -9.81)
        control = solve_shell_equilibrium((base, upper), gravity_m_s2=gravity)
        self.assertTrue(control.converged, control.failure)
        self.assertLess(
            control.panels[1].shape.vertices[4][2] - control.panels[0].shape.vertices[4][2], 1.5
        )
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
        rejected = solve_shell_equilibrium(
            (base, colliding), gravity_m_s2=gravity, contact=settings
        )
        self.assertFalse(rejected.converged)
        self.assertEqual(rejected.load_fraction, 0)
        self.assertIn("base / upper", rejected.failure or "")
        self.assertAlmostEqual(_cross_panel(rejected.contact).penetration_mm, 0.5, delta=1e-8)
