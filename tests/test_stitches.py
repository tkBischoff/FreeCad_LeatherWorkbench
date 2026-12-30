import math
import unittest

from freecad.leatherworking.core.paths import Arc, Line, Path
from freecad.leatherworking.core.stitches import sample_stitch_row


class StitchRowTests(unittest.TestCase):
    def assertStitchPoints(self, points, expected):
        actual = list(points)
        self.assertEqual(len(actual), len(expected))
        for (x, y), (expected_x, expected_y) in zip(actual, expected):
            self.assertAlmostEqual(x, expected_x, delta=1e-9)
            self.assertAlmostEqual(y, expected_y, delta=1e-9)

    def test_insets_leave_remainder_without_adding_a_mark(self):
        path = Path((Line((0, 0), (12, 0)),))
        points = sample_stitch_row(path, pitch=3, start_inset=2, end_inset=2)
        self.assertStitchPoints(points, [(2, 0), (5, 0), (8, 0)])

    def test_exact_final_pitch_includes_endpoint(self):
        path = Path((Line((0, 0), (12, 0)),))
        self.assertStitchPoints(
            sample_stitch_row(path, pitch=3), [(0, 0), (3, 0), (6, 0), (9, 0), (12, 0)]
        )

    def test_fractional_pitch_includes_nominal_endpoint(self):
        path = Path((Line((0, 0), (0.3, 0)),))
        self.assertStitchPoints(
            sample_stitch_row(path, pitch=0.1), [(0, 0), (0.1, 0), (0.2, 0), (0.3, 0)]
        )

    def test_samples_mixed_path_by_distance(self):
        path = Path((Line((9, 0), (5, 0)), Arc((0, 0), 5, 0, -math.pi / 2)))
        points = sample_stitch_row(path, pitch=5 * math.pi / 4, start_inset=4)
        diagonal = 5 / math.sqrt(2)
        self.assertStitchPoints(points, [(5, 0), (diagonal, -diagonal), (0, -5)])

    def test_single_position_when_insets_consume_path(self):
        path = Path((Line((0, 0), (12, 0)),))
        self.assertStitchPoints(
            sample_stitch_row(path, pitch=3, start_inset=5, end_inset=7), [(5, 0)]
        )

    def test_invalid_pitch_and_insets(self):
        path = Path((Line((0, 0), (12, 0)),))
        for pitch in (0, -1, math.nan, math.inf):
            with self.subTest(pitch=pitch), self.assertRaises(ValueError):
                sample_stitch_row(path, pitch=pitch)
        for start, end in ((-1, 0), (0, -1), (math.nan, 0), (0, math.inf), (6, 7)):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                sample_stitch_row(path, pitch=3, start_inset=start, end_inset=end)
