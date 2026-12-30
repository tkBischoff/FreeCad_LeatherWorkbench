from dataclasses import replace
import unittest

from freecad.leatherworking.core.flex_equilibrium import _layout, _PanelSystem
from tests.fl9_acceptance import _section_points, _sections, make_fixture, measure_profile


class FlexibleFixtureTests(unittest.TestCase):
    def test_signed_depth_ruler_is_relative_to_registered_chord(self):
        # A radius-50 circle over a 60 mm chord has a 10 mm sagitta.
        left, right, up = (4, 8, 1), (4, 68, 1), (0, 0, 1)
        for sign in (-1, 1):
            chord, depths, turns = measure_profile(left, right, up, (left, (4 + sign*10, 38, 1), right))
            self.assertAlmostEqual(chord, 60, delta=1e-9)
            self.assertAlmostEqual(depths[1], sign*10, delta=1e-9)
            self.assertLess(turns[0]*sign, 0)
        _, depth, curvature = measure_profile(left, right, up, (left, (4, 38, 1), right))
        self.assertEqual(depth, (0, 0, 0))
        self.assertEqual(curvature, (0,))

    def test_lens_and_wall_pairs_keep_authored_travel_after_refinement(self):
        before = None
        for refined in (False, True):
            fixture = make_fixture("bag", refined=refined)
            for seam, (count, length) in zip(fixture.seams, ((5, 100), (5, 100), (3, 200), (3, 230)), strict=True):
                pairs = seam.preview.pairs
                self.assertEqual(len(pairs), count)
                for side in (0, 1):
                    self.assertAlmostEqual(pairs[-1][side].distance - pairs[0][side].distance, length, delta=1e-8)
            flat = fixture.flat_snapshot()
            if before is not None:
                self.assertEqual(flat, before)
            before = flat


class RealSectionTests(unittest.TestCase):
    def test_sections_measure_cubic_field_between_mesh_vertices(self):
        try:
            import ngsolve as ng
            from netgen import meshing
            import scipy
        except ModuleNotFoundError as error:
            if error.name not in ("ngsolve", "netgen", "scipy"):
                raise
            self.skipTest(f"Optional FL9 shell trial requires {error.name}")

        states = []
        for shell in make_fixture("control").shells:
            shell = replace(shell, seed_z_mm=(), sample_points_xy_mm=_section_points(200))
            system = _PanelSystem(ng, meshing, shell, _layout(shell, False, False), (0, 0, 0), ng.Parameter(0))
            if shell.panel.instance.instance_id == "front":
                u = ng.x * (50 - ng.x) * (200 - ng.x) / (625 * 175)
                system.solution.components[0].Set(ng.CF((0, 0, u)))
            states.append(system.result(ng, (0, 0, 0)))

        for (_, back_depth, _), (chord, front_depth, _) in _sections(tuple(states)):
            self.assertAlmostEqual(chord, 200, delta=1e-9)
            self.assertAlmostEqual(back_depth[1], -4, delta=1e-9)
            self.assertAlmostEqual(front_depth[1], 5, delta=1e-9)
