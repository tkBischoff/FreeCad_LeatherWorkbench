import math
import unittest

from freecad.leatherworking.core.seam_alignment import (
    StraightSeam,
    align_straight_seam,
    seam_endpoint_gaps,
)


_NORMAL = (0, 0, 1)


class SeamAlignmentTests(unittest.TestCase):
    def assertVector(self, value, expected):
        self.assertEqual(len(value), len(expected))
        for coordinate, reference in zip(value, expected):
            self.assertAlmostEqual(coordinate, reference, delta=1e-9)

    def test_signed_dihedral_about_fixed_direction(self):
        fixed = StraightSeam((10, 20, 30), (14, 20, 30), _NORMAL)
        moving = StraightSeam((2, 3, 0), (2, 7, 0), _NORMAL)
        for angle, normal, panel_point in (
            (math.pi / 2, (0, -1, 0), (10, 20, 31)),
            (-math.pi / 2, (0, 1, 0), (10, 20, 29)),
        ):
            with self.subTest(angle=angle):
                placement = align_straight_seam(
                    fixed, moving, angle=angle, reverse_moving=False, tolerance=0
                )
                self.assertVector(placement.apply_point(moving.start), fixed.start)
                self.assertVector(placement.apply_point(moving.end), fixed.end)
                self.assertVector(placement.apply_direction(_NORMAL), normal)
                self.assertVector(placement.apply_point((1, 3, 0)), panel_point)

    def test_explicit_reversal_swaps_endpoint_pairs_not_normal(self):
        fixed = StraightSeam((10, 20, 30), (14, 20, 30), _NORMAL)
        moving = StraightSeam((2, 3, 0), (2, 7, 0), _NORMAL)
        placement = align_straight_seam(
            fixed, moving, angle=0, reverse_moving=True, tolerance=0
        )
        self.assertVector(placement.apply_point(moving.end), fixed.start)
        self.assertVector(placement.apply_point(moving.start), fixed.end)
        self.assertVector(placement.apply_direction(_NORMAL), _NORMAL)

    def test_length_tolerance_does_not_scale_the_moving_span(self):
        fixed = StraightSeam((0, 0, 0), (4, 0, 0), _NORMAL)
        moving = StraightSeam((2, 3, 0), (2, 7.125, 0), _NORMAL)
        placement = align_straight_seam(
            fixed, moving, angle=0, reverse_moving=False, tolerance=0.125
        )
        self.assertVector(placement.apply_point(moving.start), (0, 0, 0))
        self.assertVector(placement.apply_point(moving.end), (4.125, 0, 0))
        with self.assertRaisesRegex(ValueError, r"4 mm.*4\.125 mm"):
            align_straight_seam(fixed, moving, angle=0, reverse_moving=False, tolerance=0.0625)

    def test_gaps_measure_current_positions_in_fixed_endpoint_order(self):
        fixed = StraightSeam((0, 0, 0), (4, 0, 0), (0, 1, 0))
        moving = StraightSeam((4, 0, 2), (0, 0, 1), (0, 1, 0))
        self.assertEqual(seam_endpoint_gaps(fixed, moving, reverse_moving=True), (1, 2))
        self.assertEqual(moving.start, (4, 0, 2))
        self.assertEqual(moving.end, (0, 0, 1))

    def test_invalid_span_and_alignment_inputs(self):
        for end, normal in (
            ((0, 0, 0), _NORMAL), ((math.nan, 0, 0), _NORMAL),
            ((4, 0, 0), (0, 0, 0)), ((4, 0, 0), (1, 0, 1)),
        ):
            with self.subTest(end=end, normal=normal), self.assertRaises(ValueError):
                StraightSeam((0, 0, 0), end, normal)

        seam = StraightSeam((0, 0, 0), (4, 0, 0), _NORMAL)
        for angle, tolerance in ((math.inf, 0), (0, -1), (0, math.nan), (0, math.inf)):
            with self.subTest(angle=angle, tolerance=tolerance), self.assertRaises(ValueError):
                align_straight_seam(seam, seam, angle=angle, reverse_moving=False, tolerance=tolerance)
