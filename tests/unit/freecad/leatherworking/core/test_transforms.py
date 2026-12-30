import math
import unittest

from freecad.leatherworking.core.transforms import Frame, RigidTransform


class RigidTransformTests(unittest.TestCase):
    def assertVector(self, actual, expected):
        self.assertEqual(len(actual), 3)
        for coordinate, reference in zip(actual, expected):
            self.assertAlmostEqual(coordinate, reference, delta=1e-9)

    def test_frame_maps_points_and_directions(self):
        transform = RigidTransform(Frame((10, 20, 30), (0, 2, 1), (0, 0, 3)))
        self.assertVector(transform.apply_point((2, 3, 4)), (7, 22, 34))
        self.assertVector(transform.apply_direction((2, 3, 4)), (-3, 2, 4))

    def test_mapping_between_frames_preserves_length_and_inverts(self):
        source = Frame((2, 3, 1), (1, 0, 0), (0, 0, 1))
        target = Frame((10, 20, 30), (0, 2, 1), (0, 0, 3))
        transform = RigidTransform.between(source, target)

        origin = transform.apply_point((2, 3, 1))
        point = transform.apply_point((4, 6, 5))
        self.assertVector(origin, (10, 20, 30))
        self.assertVector(point, (7, 22, 34))
        self.assertAlmostEqual(math.dist(origin, point), math.sqrt(29), delta=1e-9)
        self.assertVector(transform.inverse().apply_point(point), (4, 6, 5))

    def test_composition_respects_application_order(self):
        rotate = RigidTransform(Frame((10, 20, 30), (0, 2, 1), (0, 0, 3)))
        translate = RigidTransform(Frame((5, -2, 1), (1, 0, 0), (0, 0, 1)))
        self.assertVector(translate.compose(rotate).apply_point((2, 3, 4)), (12, 20, 35))
        self.assertVector(rotate.compose(translate).apply_point((2, 3, 4)), (9, 27, 35))

    def test_rejects_nonfinite_or_degenerate_frames(self):
        for origin, direction, normal in (
            ((math.nan, 0, 0), (1, 0, 0), (0, 0, 1)),
            ((0, 0, 0), (math.inf, 0, 0), (0, 0, 1)),
            ((0, 0, 0), (1, 0, 0), (0, 0, -math.inf)),
            ((0, 0, 0), (0, 0, 0), (0, 0, 1)),
            ((0, 0, 0), (1, 0, 0), (0, 0, 0)),
            ((0, 0, 0), (1, 2, 3), (2, 4, 6)),
            ((0, 0, 0), (-1, -2, -3), (2, 4, 6)),
        ):
            with self.subTest(origin=origin, direction=direction, normal=normal):
                with self.assertRaises(ValueError):
                    Frame(origin, direction, normal)
