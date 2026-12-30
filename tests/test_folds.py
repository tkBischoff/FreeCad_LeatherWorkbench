import math
import unittest

from freecad.leatherworking.core.transforms import RigidTransform


class FoldTests(unittest.TestCase):
    def assertPoint(self, actual, expected):
        for coordinate, reference in zip(actual, expected, strict=True):
            self.assertAlmostEqual(coordinate, reference, delta=1e-9)

    def test_signed_fold_about_offset_hinge_keeps_axis_fixed(self):
        start, end = (2, 3, 4), (5, 3, 4)
        point = (3, 5, 4)
        for angle, expected in ((math.pi / 2, (3, 3, 6)), (-math.pi / 2, (3, 3, 2))):
            with self.subTest(angle=angle):
                fold = RigidTransform.around_axis(start, end, angle=angle)
                self.assertPoint(fold.apply_point(point), expected)
                for hinge_point in (start, (3, 3, 4), end):
                    self.assertPoint(fold.apply_point(hinge_point), hinge_point)

        reversed_fold = RigidTransform.around_axis(end, start, angle=math.pi / 2)
        self.assertPoint(reversed_fold.apply_point(point), (3, 3, 2))

    def test_fold_about_diagonal(self):
        fold = RigidTransform.around_axis((0, 0, 0), (1, 1, 0), angle=math.pi)
        self.assertPoint(fold.apply_point((1, 0, 0)), (0, 1, 0))
        self.assertPoint(fold.apply_direction((0, 0, 1)), (0, 0, -1))

    def test_successive_folds_preserve_flat_geometry(self):
        flat = ((1, 3, 0), (3, 3, 0))
        first = RigidTransform.around_axis((0, 0, 0), (4, 0, 0), angle=math.pi / 2)
        next_start = first.apply_point((0, 2, 0))
        next_end = first.apply_point((4, 2, 0))
        self.assertPoint(next_start, (0, 0, 2))
        self.assertPoint(next_end, (4, 0, 2))

        second = RigidTransform.around_axis(next_start, next_end, angle=math.pi / 2)
        assembly = second.compose(first)
        result = tuple(assembly.apply_point(point) for point in flat)
        self.assertPoint(result[0], (1, -1, 2))
        self.assertPoint(result[1], (3, -1, 2))
        self.assertAlmostEqual(math.dist(*result), 2, delta=1e-9)
        self.assertEqual(flat, ((1, 3, 0), (3, 3, 0)))

    def test_zero_angle_and_invalid_inputs(self):
        fold = RigidTransform.around_axis((2, 3, 4), (5, 6, 7), angle=0)
        self.assertPoint(fold.apply_point((1, 2, 3)), (1, 2, 3))
        for start, end, angle in (
            ((1, 2, 3), (1, 2, 3), 0),
            ((math.nan, 0, 0), (1, 0, 0), 1),
            ((0, 0, 0), (math.inf, 0, 0), 1),
            ((0, 0, 0), (1, 0, 0), math.nan),
            ((0, 0, 0), (1, 0, 0), math.inf),
        ):
            with self.subTest(start=start, end=end, angle=angle), self.assertRaises(ValueError):
                RigidTransform.around_axis(start, end, angle=angle)
