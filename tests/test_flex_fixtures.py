import unittest

from tests.fl9_acceptance import make_fixture, measure_profile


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
