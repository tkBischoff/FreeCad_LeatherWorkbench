import math
import unittest

from freecad.leatherworking.core.strip_bending import bend_two_strips


class StripBendingTests(unittest.TestCase):
    def test_both_strips_bend_in_proportion_to_compliance(self):
        for lengths, rigidities, angles in (
            ((50, 50), (100, 100), (15, 15)),
            ((50, 50), (800, 100), (10 / 3, 80 / 3)),
            ((50, 50), (100, 800), (80 / 3, 10 / 3)),
            ((50, 100), (100, 100), (10, 20)),
        ):
            with self.subTest(lengths=lengths, rigidities=rigidities):
                result = bend_two_strips(lengths, rigidities, rotation=math.pi / 6)
                for actual, expected in zip(result.rotations, angles, strict=True):
                    self.assertAlmostEqual(math.degrees(actual), expected, delta=0.2)

    def test_common_moment_and_signed_rotation(self):
        for sign in (-1, 0, 1):
            with self.subTest(sign=sign):
                result = bend_two_strips((50, 100), (100, 100), rotation=sign * math.pi / 6)
                self.assertAlmostEqual(result.moment, sign * math.pi / 9, delta=1e-9)
                self.assertAlmostEqual(result.rotations[0], sign * math.pi / 18, delta=1e-9)
                self.assertAlmostEqual(result.rotations[1], sign * math.pi / 9, delta=1e-9)

    def test_invalid_inputs(self):
        for lengths, rigidities, rotation in (
            ((0, 50), (100, 100), 0.1),
            ((50, math.inf), (100, 100), 0.1),
            ((50, 50), (100, -1), 0.1),
            ((50, 50), (math.nan, 100), 0.1),
            ((50, 50), (100, 100), math.inf),
        ):
            with self.subTest(lengths=lengths, rigidities=rigidities, rotation=rotation):
                with self.assertRaises(ValueError):
                    bend_two_strips(lengths, rigidities, rotation=rotation)
