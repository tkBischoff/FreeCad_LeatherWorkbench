import math
import unittest
from dataclasses import replace

from freecad.leatherworking.core.flex_bonds import GlueCell, register_glue_bond
from freecad.leatherworking.core.flex_equilibrium import (
    ShellPanel,
    _layout,
    _PanelSystem,
    solve_shell_equilibrium,
)
from freecad.leatherworking.core.flex_material import EstimatedMaterial
from freecad.leatherworking.core.flex_mesh import MeshedPanel, RestMesh
from freecad.leatherworking.core.flex_stitches import _ShellPoint
from freecad.leatherworking.core.glue_joints import GlueJoint
from freecad.leatherworking.core.paths import Line, Path
from freecad.leatherworking.core.patterns import (
    GlueZone,
    PatternInstance,
    PatternMetadata,
    PatternPiece,
)
from freecad.leatherworking.core.transforms import Frame, RigidTransform


def _rectangle(x0, y0, x1, y1):
    corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    return Path(tuple(Line(a, b) for a, b in zip(corners, (*corners[1:], corners[0]), strict=True)))


def _grid(xs, ys, *, hole=False, partition=False):
    count = len(ys)
    points = tuple((x, y) for x in xs for y in ys)
    indices = []
    for i, x in enumerate(xs[:-1]):
        for j, y in enumerate(ys[:-1]):
            if hole and 10 <= x < 14 and 4.5 <= y < 9.5:
                continue
            a = i * count + j
            b, c, d = a + count, a + count + 1, a + 1
            indices.extend(((a, b, d), (b, c, d)) if partition else ((a, b, c), (a, c, d)))
    used = sorted({index for tri in indices for index in tri})
    remap = {index: new for new, index in enumerate(used)}
    return tuple(points[i] for i in used), tuple(tuple(remap[i] for i in tri) for tri in indices)


def _fixture(refined=False):
    xs = (0, 2, 6, 10, 12, 14, 18, 22, 24) if refined else (0, 2, 10, 14, 22, 24)
    ys = (0, 2, 4.5, 7, 9.5, 12, 14) if refined else (0, 2, 4.5, 9.5, 12, 14)
    instances = PatternInstance("outer", "a"), PatternInstance("lining", "b")
    outline = _rectangle(0, 0, 24, 14)
    cutout = _rectangle(10, 4.5, 14, 9.5)
    zone = _rectangle(2, 2, 22, 12)
    pieces, shells = [], []
    for i, (instance, t) in enumerate(zip(instances, (1, 2), strict=True)):
        vertices, triangles = _grid(xs, ys, hole=True, partition=bool(i))
        panel = MeshedPanel(instance, RestMesh(vertices, triangles, "grain"))
        pose = RigidTransform(Frame((24, 14, 1.5), (-1, 0, 0), (0, 0, 1))) if i else None
        stiffness = EstimatedMaterial(1000, 0, "synthetic").stiffness(t)
        shell = ShellPanel(panel, stiffness, 1000, thickness_mm=t)
        shells.append(replace(shell, pose=pose) if pose is not None else shell)
        pieces.append(
            PatternPiece(
                PatternMetadata(instance.piece_id, instance.piece_id, "grain", t),
                outline,
                cutouts=(cutout,),
                glue_zones=(GlueZone("zone", zone, "grain"),) if not i else (),
            )
        )
    patch_points, patch_triangles = _grid(xs[1:-1], ys[1:-1], hole=True)
    cells = tuple(
        GlueCell(
            tuple(patch_points[i] for i in tri),
            tuple((24 - patch_points[i][0], 14 - patch_points[i][1]) for i in tri),
        )
        for tri in patch_triangles
    )
    joint = GlueJoint("lining-bond", "zone", "grain", "flesh")
    return tuple(shells), tuple(pieces), register_glue_bond(joint, *instances, tuple(pieces), cells)


class GlueMapTests(unittest.TestCase):
    def test_patch_cells_must_share_one_registration(self):
        _, pieces, bond = _fixture()
        a, b = bond.cells[:2]
        shifted = replace(b, target=tuple((x + 1, y) for x, y in b.target))
        with self.assertRaisesRegex(ValueError, "lining-bond.*registration"):
            register_glue_bond(
                bond.binding.mate.joint,
                bond.binding.source,
                bond.binding.target,
                pieces,
                (a, shifted),
            )

    def test_editing_registered_references_requires_registration_again(self):
        panels, (a, b), bond = _fixture()
        for edited in (
            replace(a, glue_zones=()),
            replace(a, cutouts=()),
            replace(a, metadata=replace(a.metadata, thickness=3)),
            replace(a, glue_zones=(GlueZone("zone", _rectangle(2, 2, 20, 12), "grain"),)),
        ):
            with (
                self.subTest(edited=edited),
                self.assertRaisesRegex(ValueError, "lining-bond.*stale"),
            ):
                solve_shell_equilibrium(panels, bonds=(bond,), pieces=(edited, b))
        stale = replace(
            panels[1], panel=replace(panels[1].panel, instance=PatternInstance("lining", "a"))
        )
        with self.assertRaisesRegex(ValueError, "lining-bond.*stale"):
            solve_shell_equilibrium((panels[0], stale), bonds=(bond,), pieces=(a, b))


class RealGlueBondTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import ngsolve  # noqa: F401 - probe the optional solver dependency
            import scipy  # noqa: F401 - probe the optional solver dependency
        except ModuleNotFoundError as error:
            if error.name not in ("ngsolve", "netgen", "scipy"):
                raise
            raise unittest.SkipTest(f"Optional FL7 shell trial requires {error.name}") from error

    def check_patch(self, bond):
        self.assertAlmostEqual(bond.bonded_area_mm2, 180, delta=1e-9)
        unit_traction = replace(
            bond,
            cells=tuple(replace(cell, source_traction_n_mm2=(0.1, 0, 0)) for cell in bond.cells),
        )
        self.assertAlmostEqual(unit_traction.source_force_n[0], 18, delta=1e-9)
        for cell in bond.cells:
            for sample in cell.samples:
                x, y = sample.source_xy
                self.assertTrue(2 < x < 22 and 2 < y < 12)
                self.assertFalse(10 < x < 14 and 4.5 < y < 9.5)
                self.assertAlmostEqual(sample.target_xy[0], 24 - x, delta=1e-9)
                self.assertAlmostEqual(sample.target_xy[1], 14 - y, delta=1e-9)

    def test_patch_area_and_flat_registration_on_both_resolutions(self):
        _, _, original = _fixture()
        for refined in (False, True):
            shells, pieces, bond = _fixture(refined)
            for mapping in (original, bond) if refined else (bond,):
                with self.subTest(refined=refined, cells=len(mapping.cells)):
                    result = solve_shell_equilibrium(shells, bonds=(mapping,), pieces=pieces)
                    self.assertTrue(result.converged, result.failure)
                    (diagnostic,) = result.bonds
                    self.check_patch(diagnostic)
                    self.assertLess(diagnostic.max_normal_error_mm, 1e-8)
                    self.assertLess(diagnostic.max_slip_mm, 1e-8)
                    for panel, expected in zip(result.panels, (0, 1.5), strict=True):
                        for xyz in panel.shape.vertices:
                            self.assertAlmostEqual(xyz[2], expected, delta=1e-8)

    def test_bond_stays_closed_and_unslipped_under_bending(self):
        for refined in (False, True):
            shells, pieces, bond = _fixture(refined)
            a, b = shells
            a = replace(
                a,
                mass_per_area_kg_mm2=5e-6,
                fixed_vertices=tuple(
                    i
                    for i, (x, y) in enumerate(a.panel.mesh.vertices)
                    if x == 0 or (x == 2 and y in (0, 14))
                ),
            )
            b = replace(
                b,
                mass_per_area_kg_mm2=5e-6,
                fixed_vertices=tuple(
                    i
                    for i, (x, y) in enumerate(b.panel.mesh.vertices)
                    if x == 24 or (x == 22 and y in (0, 14))
                ),
            )
            with self.subTest(refined=refined):
                result = solve_shell_equilibrium(
                    (a, b), bonds=(bond,), pieces=pieces, gravity_m_s2=(0, 0, -9.81)
                )
                self.assertTrue(result.converged, result.failure)
                (diagnostic,) = result.bonds
                self.check_patch(diagnostic)
                self.assertLess(diagnostic.max_normal_error_mm, 0.1)
                self.assertLess(diagnostic.max_slip_mm, 0.1)
                self.assertGreater(
                    max(-p[2] for p in result.panels[0].shape.vertices if p[0] > 23), 1e-5
                )
                for state in result.panels:
                    self.assertLessEqual(state.force_residual_n, 1e-8)
                    self.assertLessEqual(state.director_residual_n_mm, 1e-8)

    def test_laminate_bending_energy_uses_offset_neutral_surfaces(self):
        import ngsolve as ng
        from netgen import meshing

        vertices, triangles = _grid(tuple(2.5 * i for i in range(9)), (0, 2.5, 5, 7.5, 10))
        panel = MeshedPanel(PatternInstance("ply", "ply"), RestMesh(vertices, triangles, "grain"))
        material = EstimatedMaterial(1000, 0, "synthetic")

        def cylinder(radius, angle_radius):
            pose = RigidTransform(Frame((0, 0, 100 - radius), (1, 0, 0), (0, 0, 1)))
            shell = ShellPanel(panel, material.stiffness(1), 1000, pose=pose)
            system = _PanelSystem(
                ng, meshing, shell, _layout(shell, False, False), (0, 0, 0), ng.Parameter(0)
            )
            theta = ng.x / angle_radius
            u, director = system.solution.components
            u.Set(ng.CF((radius * ng.sin(theta) - ng.x, 0, radius * (1 - ng.cos(theta)))))
            director.Set(ng.CF((-ng.tan(theta / 2), 0)))
            return system, system.form.Energy(system.solution.vec)

        _, baseline = cylinder(100, 100)
        lower, lower_energy = cylinder(100.5, 100)
        upper, upper_energy = cylinder(99.5, 100)
        self.assertAlmostEqual((lower_energy + upper_energy) / baseline, 8, delta=0.16)
        sliding = sum(cylinder(r, r)[1] for r in (99.5, 100.5))
        self.assertAlmostEqual(sliding / baseline, 2, delta=0.04)
        for xy in ((3, 2), (8, 4), (13, 6), (19, 8)):
            landmark = panel.bind("section", xy)
            p, _, _ = _ShellPoint(ng, lower, landmark, 0.5).evaluate()
            q, _, _ = _ShellPoint(ng, upper, landmark, -0.5).evaluate()
            self.assertLess(math.dist(p, q), 1e-7)
