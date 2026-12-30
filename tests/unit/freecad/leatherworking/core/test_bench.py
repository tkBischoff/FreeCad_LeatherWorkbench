import math
import unittest

from freecad.leatherworking.core.bench import plan_pricking_iron
from freecad.leatherworking.core.paths import Arc, Line, Path
from freecad.leatherworking.core.patterns import StitchRow


class BenchTests(unittest.TestCase):
    def test_iron_reuses_the_last_tooth_and_keeps_leftover_holes(self):
        row = StitchRow("edge", Path((Line((0, 0), (16, 0)), Line((16, 0), (40, 0)))), pitch=4)
        plan = plan_pricking_iron(row, teeth=4, pitch=4)
        self.assertEqual(plan.placements, ((1, 4), (4, 7), (7, 10)))
        self.assertEqual(plan.leftover_holes, (11,))
        self.assertEqual(tuple(row.points()), tuple((x, 0) for x in range(0, 41, 4)))
        short = StitchRow("short", Path((Line((0, 0), (8, 0)),)), pitch=4)
        plan = plan_pricking_iron(short, teeth=4, pitch=4)
        self.assertEqual((plan.placements, plan.leftover_holes), ((), (1, 2, 3)))

    def test_iron_rejects_bad_spacing_or_nonstraight_rows(self):
        straight = Path((Line((0, 0), (12, 0)),))
        even = StitchRow("edge", straight, pitch=4)
        uneven = StitchRow("uneven", straight, explicit_distances=(0, 4, 9, 12))
        bend = StitchRow("bend", Path((Line((0, 0), (4, 0)), Line((4, 0), (4, 4)))), pitch=4)
        curve = StitchRow("curve", Path((Arc((0, 0), 5, 0, math.pi / 2),)), pitch=4)
        for row, teeth, pitch, message in (
            (even, 4, 3, "edge.*iron pitch"),
            (uneven, 4, 4, "uneven.*iron pitch"),
            (bend, 4, 4, "bend.*straight"),
            (curve, 4, 4, "curve.*straight"),
            (even, 1, 4, "edge.*teeth"),
        ):
            with self.subTest(row=row.mark_id, teeth=teeth, pitch=pitch):
                with self.assertRaisesRegex(ValueError, message):
                    plan_pricking_iron(row, teeth=teeth, pitch=pitch)
