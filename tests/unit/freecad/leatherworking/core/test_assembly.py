import math
import unittest
from dataclasses import replace

from freecad.leatherworking.core.assembly import AssemblyJoin, place_assembly
from freecad.leatherworking.core.transforms import Frame, RigidTransform

ORIGIN = (0, 0, 0)
X = (1, 0, 0)
Z = (0, 0, 1)


def translation(x):
    return RigidTransform(Frame((x, 0, 0), X, Z))


def example_joins():
    return (
        AssemblyJoin("AB", "A", "B", translation(10), (((10, 0, 0), ORIGIN),)),
        AssemblyJoin("CB", "C", "B", translation(-5), (((-5, 0, 0), ORIGIN),)),
        AssemblyJoin(
            "AC",
            "A",
            "C",
            translation(15),
            (
                ((15, 0, 0), ORIGIN),
                ((16, 0, 0), X),
            ),
        ),
    )


class AssemblyTests(unittest.TestCase):
    def place(self, joins, *, tolerance=1e-9):
        return place_assembly(
            ("A", "B", "C", "D"),
            joins,
            anchor_id="A",
            anchor=translation(100),
            distance_tolerance=tolerance,
            angle_tolerance=1e-9,
        )

    def test_chain_handles_reverse_traversal_and_reports_unplaced_instances(self):
        result = self.place(example_joins())
        self.assertEqual(
            {name: pose.apply_point(ORIGIN) for name, pose in result.placements.items()},
            {"A": (100, 0, 0), "B": (110, 0, 0), "C": (115, 0, 0)},
        )
        self.assertEqual(result.unplaced, ("D",))
        self.assertEqual(result.conflicts, ())

    def test_later_position_conflict_does_not_override_chain(self):
        ab, cb, ac = example_joins()
        displaced = replace(
            ac,
            moving_to_fixed=translation(16),
            reference_pairs=(
                ((16, 0, 0), ORIGIN),
                ((17, 0, 0), X),
            ),
        )
        result = self.place((ab, cb, displaced))
        self.assertEqual(result.placements["C"].apply_point(ORIGIN), (115, 0, 0))
        (conflict,) = result.conflicts
        self.assertEqual(conflict.join_id, "AC")
        self.assertEqual(conflict.gaps, (1, 1))
        self.assertAlmostEqual(conflict.angular_error, 0, delta=1e-9)
        self.assertEqual(self.place((ab, cb, displaced), tolerance=1).conflicts, ())

    def test_tree_join_ignores_rotation_roundoff_but_reports_reference_gaps(self):
        joint = AssemblyJoin("AB", "A", "B", translation(0), ((ORIGIN, ORIGIN),))
        anchor = RigidTransform(Frame(ORIGIN, (1, 2, 3), (4, 1, -2)))
        result = place_assembly(
            ("A", "B"),
            (joint,),
            anchor_id="B",
            anchor=anchor,
            distance_tolerance=0,
            angle_tolerance=0,
        )
        self.assertEqual(result.conflicts, ())

        mismatch = replace(joint, reference_pairs=((X, ORIGIN),))
        result = place_assembly(
            ("A", "B"),
            (mismatch,),
            anchor_id="B",
            anchor=anchor,
            distance_tolerance=0.5,
            angle_tolerance=0,
        )
        (conflict,) = result.conflicts
        self.assertEqual(
            (conflict.join_id, conflict.angular_error, conflict.accepted_path), ("AB", 0, ())
        )
        (gap,) = conflict.gaps
        self.assertAlmostEqual(gap, 1, delta=1e-9)

    def test_closure_detects_rotation_when_endpoints_coincide(self):
        ab, cb, ac = example_joins()
        turn = RigidTransform.around_axis(ORIGIN, X, angle=math.pi / 2)
        rotated = replace(ac, moving_to_fixed=translation(15).compose(turn))
        result = self.place((ab, cb, rotated))

        (conflict,) = result.conflicts
        self.assertEqual(conflict.join_id, "AC")
        self.assertEqual(conflict.gaps, (0, 0))
        self.assertEqual(conflict.accepted_path, ("AB", "CB"))
        self.assertAlmostEqual(conflict.angular_error, math.pi / 2, delta=1e-9)
        self.assertEqual(result.placements["C"].apply_direction(Z), Z)

    def test_conflicting_closure_names_only_the_accepted_path_in_traversal_order(self):
        ab, cb, ac = example_joins()
        bc = AssemblyJoin("BC", "B", "C", translation(5), (((5, 0, 0), ORIGIN),))
        bd = AssemblyJoin("BD", "B", "D", translation(8), (((8, 0, 0), ORIGIN),))
        tree = ab, bc, bd
        forward = replace(
            ac, moving_to_fixed=translation(17), reference_pairs=(((17, 0, 0), ORIGIN),)
        )
        backward = AssemblyJoin("CA", "C", "A", translation(-17), (((-17, 0, 0), ORIGIN),))
        expected = self.place(tree).placements
        for join, path in ((forward, ("AB", "BC")), (backward, ("BC", "AB"))):
            with self.subTest(join=join.join_id):
                result = self.place((*tree, join), tolerance=1)
                self.assertEqual(result.placements, expected)
                (conflict,) = result.conflicts
                self.assertEqual(
                    (conflict.join_id, conflict.gaps, conflict.accepted_path),
                    (join.join_id, (2,), path),
                )

    def test_rejects_ambiguous_or_invalid_input(self):
        ab, _, _ = example_joins()
        for instances, joins, anchor, distance, angle in (
            (("A", "A", "B"), (ab,), "A", 0, 0),
            (("A", "B", " "), (ab,), "A", 0, 0),
            (("A", "B"), (ab, ab), "A", 0, 0),
            (("A", "B"), (ab,), "C", 0, 0),
            (("A",), (ab,), "A", 0, 0),
            (("A", "B"), (ab,), "A", -1, 0),
            (("A", "B"), (ab,), "A", 0, math.nan),
        ):
            with self.subTest(instances=instances, joins=joins, anchor=anchor, angle=angle):
                with self.assertRaises(ValueError):
                    place_assembly(
                        instances,
                        joins,
                        anchor_id=anchor,
                        anchor=translation(0),
                        distance_tolerance=distance,
                        angle_tolerance=angle,
                    )

        for changes in ({"join_id": ""}, {"moving_id": "A"}, {"reference_pairs": ()}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(ab, **changes)
