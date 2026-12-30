import math
import unittest

from freecad.leatherworking.core.assembly import flat_stack_spacing
from freecad.leatherworking.core.transforms import Frame, align_flat_faces


class FaceAlignmentTests(unittest.TestCase):
    def assertVector(self, actual, expected):
        for component, reference in zip(actual, expected, strict=True):
            self.assertAlmostEqual(component, reference, delta=1e-9)

    def test_zero_spacing_aligns_anchors_and_opposes_normals(self):
        fixed = Frame((10, 20, 30), (1, 0, 0), (0, 0, 1))
        moving = Frame((2, 3, 4), (1, 0, 0), (0, 0, 1))
        placement = align_flat_faces(fixed, moving)

        self.assertVector(placement.apply_point(moving.origin), (10, 20, 30))
        self.assertVector(placement.apply_direction((1, 0, 0)), (1, 0, 0))
        self.assertVector(placement.apply_direction((0, 1, 0)), (0, -1, 0))
        self.assertVector(placement.apply_direction((0, 0, 1)), (0, 0, -1))

    def test_spacing_follows_the_fixed_normal_on_a_rotated_face(self):
        fixed = Frame((10, 20, 30), (0, 0, 2), (3, 0, 0))
        moving = Frame((2, 3, 4), (1, 0, 0), (0, 0, 1))
        placement = align_flat_faces(fixed, moving, spacing=2.5)

        self.assertVector(placement.apply_point(moving.origin), (12.5, 20, 30))
        self.assertVector(placement.apply_direction((1, 0, 0)), (0, 0, 1))
        self.assertVector(placement.apply_direction((0, 1, 0)), (0, 1, 0))
        self.assertVector(placement.apply_direction((0, 0, 1)), (-1, 0, 0))
        self.assertVector(placement.apply_point((3, 5, 7)), (9.5, 22, 31))

    def test_invalid_spacing_is_rejected(self):
        frame = Frame((0, 0, 0), (1, 0, 0), (0, 0, 1))
        for spacing in (-1, math.nan, math.inf, -math.inf):
            with self.subTest(spacing=spacing), self.assertRaisesRegex(ValueError, "spacing"):
                align_flat_faces(frame, frame, spacing=spacing)

    def test_stack_spacing_follows_the_fixed_face_normal(self):
        fixed = Frame((10, 20, 30), (0, 0, 1), (1, 0, 0))
        moving = Frame((2, 3, 4), (1, 0, 0), (0, 0, 1))
        for clearance, expected_x in ((0, 11.5), (0.5, 12)):
            with self.subTest(clearance=clearance):
                spacing = flat_stack_spacing(2, 1, clearance=clearance)
                placement = align_flat_faces(fixed, moving, spacing=spacing)
                self.assertVector(placement.apply_point(moving.origin), (expected_x, 20, 30))

    def test_invalid_dimensions_cannot_be_used_for_stack_spacing(self):
        for fixed, moving, clearance, field in (
            (0, 1, 0, "thickness"),
            (2, -1, 0, "thickness"),
            (math.inf, 1, 0, "thickness"),
            (2, 1, -0.5, "clearance"),
            (2, 1, math.nan, "clearance"),
            (1e308, 1e308, 1e308, "spacing"),
        ):
            with self.subTest(fixed=fixed, moving=moving, clearance=clearance):
                with self.assertRaisesRegex(ValueError, field):
                    flat_stack_spacing(fixed, moving, clearance=clearance)
