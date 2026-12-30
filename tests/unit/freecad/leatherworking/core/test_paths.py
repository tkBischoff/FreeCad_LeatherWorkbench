import math
import unittest

from freecad.leatherworking.core.paths import Arc, Line, Path


class PathTests(unittest.TestCase):
    def assertMillimetres(self, actual, expected):
        self.assertAlmostEqual(actual, expected, delta=1e-9)

    def assertPoint(self, actual, expected):
        self.assertEqual(len(actual), 2)
        for coordinate, expected_coordinate in zip(actual, expected):
            self.assertMillimetres(coordinate, expected_coordinate)

    def test_reversed_line(self):
        line = Line((3, 4), (0, 0))
        self.assertMillimetres(line.length, 5)
        self.assertPoint(line.point_at_distance(0), (3, 4))
        self.assertPoint(line.point_at_distance(2.5), (1.5, 2))
        self.assertPoint(line.point_at_distance(5), (0, 0))

    def test_clockwise_quarter_arc(self):
        arc = Arc((0, 0), 5, 0, -math.pi / 2)
        diagonal = 5 / math.sqrt(2)
        self.assertMillimetres(arc.length, 5 * math.pi / 2)
        self.assertPoint(arc.point_at_distance(0), (5, 0))
        self.assertPoint(arc.point_at_distance(5 * math.pi / 4), (diagonal, -diagonal))
        self.assertPoint(arc.point_at_distance(5 * math.pi / 2), (0, -5))

    def test_mixed_path_sampling_across_segment_boundary(self):
        path = Path((Line((9, 0), (5, 0)), Arc((0, 0), 5, 0, -math.pi / 2)))
        diagonal = 5 / math.sqrt(2)
        total = 4 + 5 * math.pi / 2
        self.assertMillimetres(path.length, total)
        self.assertPoint(path.point_at_distance(0), (9, 0))
        self.assertPoint(path.point_at_distance(3), (6, 0))
        self.assertPoint(path.point_at_distance(4), (5, 0))
        self.assertPoint(path.point_at_distance(4 + 5 * math.pi / 4), (diagonal, -diagonal))
        self.assertPoint(path.point_at_distance(total), (0, -5))

    def test_full_counterclockwise_arc(self):
        arc = Arc((0, 0), 5, 0, math.tau)
        self.assertMillimetres(arc.length, 10 * math.pi)
        self.assertPoint(arc.point_at_distance(5 * math.pi / 2), (0, 5))
        self.assertPoint(arc.point_at_distance(10 * math.pi), (5, 0))

    def test_invalid_segments(self):
        invalid = (
            (Line, ((1, 2), (1, 2))),
            (Line, ((math.inf, 0), (1, 0))),
            (Arc, ((0, math.nan), 5, 0, 1)),
            (Arc, ((0, 0), math.inf, 0, 1)),
            (Arc, ((0, 0), 0, 0, 1)),
            (Arc, ((0, 0), -5, 0, 1)),
            (Arc, ((0, 0), 5, math.nan, 1)),
            (Arc, ((0, 0), 5, 0, math.inf)),
            (Arc, ((0, 0), 5, 0, 0)),
            (Arc, ((0, 0), 5, 0, math.tau + 1)),
            (Arc, ((0, 0), 5, 0, -math.tau - 1)),
        )
        for constructor, args in invalid:
            with self.subTest(constructor=constructor.__name__, args=args):
                with self.assertRaises(ValueError):
                    constructor(*args)

    def test_invalid_paths(self):
        with self.assertRaises(ValueError):
            Path(())
        with self.assertRaises(ValueError):
            Path((Line((0, 0), (3, 0)), Line((4, 0), (7, 0))))

    def test_invalid_sampling_distances(self):
        line = Line((0, 0), (5, 0))
        arc = Arc((0, 0), 5, 0, 1)
        for geometry in (line, arc, Path((line,))):
            for distance in (-1, 6, math.nan, math.inf):
                with self.subTest(geometry=geometry, distance=distance):
                    with self.assertRaises(ValueError):
                        geometry.point_at_distance(distance)
