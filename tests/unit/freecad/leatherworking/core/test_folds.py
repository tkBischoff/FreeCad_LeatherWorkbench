import math
import unittest
from dataclasses import replace

from freecad.leatherworking.core.fold_preview import FoldHinge, place_fold_regions
from freecad.leatherworking.core.paths import Line
from freecad.leatherworking.core.transforms import Frame, RigidTransform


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

    def test_named_regions_propagate_pose_and_marks_from_anchor(self):
        regions = {"base": {}, "mid": {"middle": (2, 5)}, "end": {"tip": (2, 15)}}
        first = FoldHinge("base", "mid", Line((0, 0), (4, 0)), math.pi / 2)
        second = FoldHinge("mid", "end", Line((0, 10), (4, 10)), math.pi / 2)
        identity = RigidTransform(Frame((0, 0, 0), (1, 0, 0), (0, 0, 1)))
        folded = place_fold_regions(regions, (second, first), anchor_id="base", anchor=identity)
        self.assertPoint(folded["mid"].marks["middle"], (2, 0, 5))
        self.assertPoint(folded["end"].marks["tip"], (2, -5, 10))
        for x in (0, 2, 4):
            hinge = (x, 10, 0)
            self.assertPoint(folded["mid"].pose.apply_point(hinge), (x, 0, 10))
            self.assertPoint(folded["end"].pose.apply_point(hinge), (x, 0, 10))

        translated = RigidTransform(Frame((3, 4, 5), (1, 0, 0), (0, 0, 1)))
        for anchor, middle, tip in (
            (identity, (2, 0, 5), (2, 0, 15)),
            (translated, (5, 4, 10), (5, 4, 20)),
        ):
            with self.subTest(anchor=anchor):
                placed = place_fold_regions(
                    regions, (replace(second, angle=0), first), anchor_id="base", anchor=anchor
                )
                self.assertIs(placed["base"].pose, anchor)
                self.assertPoint(placed["mid"].marks["middle"], middle)
                self.assertPoint(placed["end"].marks["tip"], tip)
        self.assertEqual(regions, {"base": {}, "mid": {"middle": (2, 5)}, "end": {"tip": (2, 15)}})

    def test_preview_rejects_cycles_duplicate_parents_and_unknown_regions(self):
        anchor = RigidTransform(Frame((0, 0, 0), (1, 0, 0), (0, 0, 1)))
        regions = {"base": {}, "mid": {}, "end": {}}
        join = FoldHinge("mid", "end", Line((0, 0), (4, 0)), 0)
        for hinges, message in (
            ((join, replace(join, parent_id="end", child_id="mid")), "Cyclic.*end.*mid"),
            ((join, replace(join, parent_id="base")), "end.*already has a parent"),
            ((replace(join, parent_id="unknown"),), "Unknown fold region.*unknown"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                place_fold_regions(regions, hinges, anchor_id="base", anchor=anchor)
