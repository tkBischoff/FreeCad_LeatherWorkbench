import math
import unittest
from dataclasses import replace

from freecad.leatherworking.core.flex_equilibrium import (
    ShellPanel,
    _layout,
    _PanelSystem,
    solve_shell_equilibrium,
)
from freecad.leatherworking.core.flex_material import EstimatedMaterial
from freecad.leatherworking.core.flex_mesh import MeshedPanel, RestMesh
from freecad.leatherworking.core.flex_stitches import StitchSeam, _ShellPoint
from freecad.leatherworking.core.paths import Line, Path
from freecad.leatherworking.core.patterns import (
    PatternInstance,
    PatternMetadata,
    PatternPiece,
    StitchRow,
)
from freecad.leatherworking.core.seam_references import (
    SavedSeamSpan,
    SeamPick,
    SeamProposal,
    SeamReferenceError,
    SeamRowReference,
    preview_seam,
)
from freecad.leatherworking.core.transforms import Frame, RigidTransform


def _fixture(join_type="edge"):
    corners = ((0, 0), (12, 0), (12, 4), (0, 4))
    outline = Path(
        tuple(Line(a, b) for a, b in zip(corners, (*corners[1:], corners[0]), strict=True))
    )
    instances = (PatternInstance("outer", "a"), PatternInstance("inner", "b"))
    pieces, shells, picks = [], [], []
    for i, (instance, step, thickness) in enumerate(zip(instances, (6, 4), (1, 2), strict=True)):
        vertices = tuple((x, y) for x in range(0, 13, step) for y in (0, 4))
        triangles = tuple(
            tri
            for j in range(0, len(vertices) - 2, 2)
            for tri in ((j, j + 2, j + 1), (j + 2, j + 3, j + 1))
        )
        panel = MeshedPanel(instance, RestMesh(vertices, triangles, "grain"))
        start, end = ((0, 0), (12, 0)) if i == 0 else ((12, 0), (0, 0))
        row = StitchRow("edge", Path((Line(start, end),)), pitch=3)
        pieces.append(
            PatternPiece(
                PatternMetadata(instance.piece_id, instance.piece_id, "grain", thickness),
                outline,
                stitch_rows=(row,),
            )
        )
        stiffness = EstimatedMaterial(1000, 0.25, "synthetic").stiffness(thickness)
        shells.append(ShellPanel(panel, stiffness, 1000, thickness_mm=thickness))
        picks.append(
            SeamPick(
                SavedSeamSpan(
                    SeamRowReference(instance.instance_id, instance.piece_id, "edge"), 0, 12
                )
            )
        )
    proposal = SeamProposal("long-seam", *picks, join_type, "authored", True, 1e-9)
    return tuple(shells), instances, tuple(pieces), proposal


class ShellStitchInputTests(unittest.TestCase):
    def test_incompatible_span_and_missing_facing_selection_name_seam(self):
        shells, instances, pieces, proposal = _fixture("overlap")
        shorter = replace(proposal, side_b=SeamPick(replace(proposal.side_b.span, end=9)))
        with self.assertRaisesRegex(SeamReferenceError, "long-seam"):
            preview_seam(shorter, instances, pieces)
        seam = StitchSeam(preview_seam(proposal, instances, pieces))
        with self.assertRaisesRegex(ValueError, "long-seam.*facing"):
            solve_shell_equilibrium(shells, stitches=(seam,))
        facing = replace(seam, facing_faces=("grain", "flesh"))
        with self.assertRaisesRegex(ValueError, "long-seam, Side B.*thickness"):
            solve_shell_equilibrium(
                (shells[0], replace(shells[1], thickness_mm=None)), stitches=(facing,)
            )


class RealShellStitchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import ngsolve  # noqa: F401 - probe the optional solver dependency
            import scipy  # noqa: F401 - probe the optional solver dependency
        except ModuleNotFoundError as error:
            if error.name not in ("ngsolve", "netgen", "scipy"):
                raise
            raise unittest.SkipTest(f"Optional FL6 shell trial requires {error.name}") from error

    def test_edge_preserves_reversed_pair_order_and_free_opening(self):
        (a, b), instances, pieces, proposal = _fixture()
        pose = RigidTransform.around_axis((0, 0, 0), (1, 0, 0), angle=math.pi / 6)
        seam = StitchSeam(preview_seam(proposal, instances, pieces))
        result = solve_shell_equilibrium((a, replace(b, pose=pose)), stitches=(seam,))
        self.assertTrue(result.converged, result.failure)
        (outcome,) = result.stitches
        self.assertEqual(outcome.seam_id, "long-seam")
        self.assertEqual(tuple(p.second.number for p in outcome.pairs), (5, 4, 3, 2, 1))
        for pair, x in zip(outcome.pairs, range(0, 13, 3), strict=True):
            self.assertLess(pair.gap_mm, 0.1)
            self.assertAlmostEqual(pair.first_position[0], x, delta=1e-8)
        self.assertAlmostEqual(result.panels[1].shape.vertices[1][2], 2, delta=1e-8)

    def test_overlap_closes_initial_gap_at_punches(self):
        (a, b), instances, pieces, proposal = _fixture("overlap")
        a = replace(a, fixed_vertices=(0, 1, 5))
        b = replace(b, pose=RigidTransform(Frame((0, 0, 1.6), (1, 0, 0), (0, 0, 1))))
        seam = StitchSeam(preview_seam(proposal, instances, pieces), ("grain", "flesh"))
        initial = solve_shell_equilibrium((a, b), stitches=(seam,), max_iterations=0)
        self.assertFalse(initial.converged)
        self.assertIn("long-seam", initial.failure or "")
        self.assertAlmostEqual(initial.stitches[0].pairs[0].gap_mm, 0.1, delta=1e-8)
        result = solve_shell_equilibrium((a, b), stitches=(seam,))
        self.assertTrue(result.converged, result.failure)
        for pair in result.stitches[0].pairs:
            self.assertLessEqual(pair.gap_mm, 1e-9)
            self.assertAlmostEqual(pair.first_position[2], 0.5, delta=1e-8)
        # A single line does not prescribe the final angle of the released panel.
        parallel = replace(b, pose=RigidTransform(Frame((0, 0, 1.5), (1, 0, 0), (0, 0, 1))))
        flat = solve_shell_equilibrium((a, parallel), stitches=(seam,))
        self.assertTrue(flat.converged, flat.failure)
        self.assertLess(max(p.gap_mm for p in flat.stitches[0].pairs), 1e-8)
        for vertex in flat.panels[1].shape.vertices:
            self.assertAlmostEqual(vertex[2], 1.5, delta=1e-8)

    def test_tilted_overlap_leaves_the_off_seam_surface_free(self):
        (a, b), instances, pieces, proposal = _fixture("overlap")
        pose = RigidTransform(
            Frame((0, -0.5, math.sqrt(3) / 2 + 0.5), (1, 0, 0), (0, -0.5, math.sqrt(3) / 2))
        )
        seam = StitchSeam(preview_seam(proposal, instances, pieces), ("grain", "flesh"))
        result = solve_shell_equilibrium((a, replace(b, pose=pose)), stitches=(seam,))
        self.assertTrue(result.converged, result.failure)
        pairs = result.stitches[0].pairs
        self.assertEqual(len(pairs), 5)
        for pair in pairs:
            self.assertLess(pair.gap_mm, 1e-8)
            self.assertAlmostEqual(pair.second_position[2], 0.5, delta=1e-8)
        flesh_z = result.panels[1].shape.vertices[1][2] - math.sqrt(3) / 2
        grain_z = result.panels[0].shape.vertices[1][2] + 0.5
        self.assertAlmostEqual(flesh_z - grain_z, 2, delta=1e-8)

    def test_offset_jacobian_includes_change_in_surface_normal(self):
        import ngsolve as ng
        import numpy as np
        from netgen import meshing

        (a, _), *_ = _fixture()
        system = _PanelSystem(ng, meshing, a, _layout(a, False, True), (0, 0, 0), ng.Parameter(0))
        system.solution.components[0].Set(ng.CF((0, 0, ng.y / 2)))
        point = _ShellPoint(ng, system, a.panel.bind("normal-check", (2, 1)), 0.5)
        position, analytic, _ = point.evaluate()
        np.testing.assert_allclose(
            position, (2, 1 - 0.5 / math.sqrt(5), 0.5 + 1 / math.sqrt(5)), rtol=0, atol=1e-8
        )
        for column, dof in enumerate(point.dofs.ravel()):
            previous = system.values[dof]
            system.values[dof] = previous + 1e-6
            plus, _, _ = point.evaluate()
            system.values[dof] = previous - 1e-6
            minus, _, _ = point.evaluate()
            system.values[dof] = previous
            np.testing.assert_allclose(
                analytic[:, column], (plus - minus) / 2e-6, rtol=0, atol=1e-7
            )
