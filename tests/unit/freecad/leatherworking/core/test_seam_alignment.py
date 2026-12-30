import math
import unittest

from freecad.leatherworking.core.paths import Arc, Line, Path
from freecad.leatherworking.core.patterns import AlignmentMark, StitchRow, pair_stitch_rows
from freecad.leatherworking.core.seam_alignment import (
    StraightSeam,
    align_straight_seam,
    check_seam_orientation,
    inspect_punch_pairs,
    seam_endpoint_gaps,
    summarize_punch_gaps,
)
from freecad.leatherworking.core.transforms import Frame, RigidTransform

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
        placement = align_straight_seam(fixed, moving, angle=0, reverse_moving=True, tolerance=0)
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
            ((0, 0, 0), _NORMAL),
            ((math.nan, 0, 0), _NORMAL),
            ((4, 0, 0), (0, 0, 0)),
            ((4, 0, 0), (1, 0, 1)),
        ):
            with self.subTest(end=end, normal=normal), self.assertRaises(ValueError):
                StraightSeam((0, 0, 0), end, normal)

        seam = StraightSeam((0, 0, 0), (4, 0, 0), _NORMAL)
        for angle, tolerance in ((math.inf, 0), (0, -1), (0, math.nan), (0, math.inf)):
            with self.subTest(angle=angle, tolerance=tolerance), self.assertRaises(ValueError):
                align_straight_seam(
                    seam, seam, angle=angle, reverse_moving=False, tolerance=tolerance
                )

    def test_curved_seam_inspection_exposes_gap_between_matching_endpoints(self):
        length = 5 * math.pi
        upper = StitchRow(
            "upper",
            Path((Arc((0, 0), 5, math.pi, -math.pi),)),
            explicit_distances=(0, length / 2, length),
        )
        lower = StitchRow(
            "lower",
            Path((Arc((0, 0), 5, math.pi, math.pi),)),
            explicit_distances=(0, length / 2, length),
        )
        pairs = pair_stitch_rows(upper, lower, reverse_second=False, tolerance=0)
        identity = RigidTransform(Frame((0, 0, 0), (1, 0, 0), _NORMAL))
        checks = inspect_punch_pairs(pairs, identity, identity, tolerance=1)
        self.assertVector(tuple(check.gap for check in checks), (0, 10, 0))
        self.assertEqual(tuple(check.outside_tolerance for check in checks), (False, True, False))
        self.assertVector(checks[1].first, (0, 5, 0))
        self.assertVector(checks[1].second, (0, -5, 0))

    def test_punch_gap_uses_supplied_poses_and_inclusive_tolerance(self):
        identity = RigidTransform(Frame((0, 0, 0), (1, 0, 0), _NORMAL))
        lifted = RigidTransform(Frame((0, 0, 1), (1, 0, 0), _NORMAL))
        pairs = (((2, 3), (2, 3)),)
        (check,) = inspect_punch_pairs(pairs, identity, lifted, tolerance=1)
        self.assertEqual((check.first, check.second, check.gap), ((2, 3, 0), (2, 3, 1), 1))
        self.assertFalse(check.outside_tolerance)
        self.assertEqual(pairs, (((2, 3), (2, 3)),))
        for tolerance in (-1, math.nan, math.inf):
            with self.subTest(tolerance=tolerance), self.assertRaisesRegex(ValueError, "tolerance"):
                inspect_punch_pairs(pairs, identity, lifted, tolerance=tolerance)
        with self.assertRaisesRegex(ValueError, "at least one"):
            inspect_punch_pairs((), identity, lifted, tolerance=1)

    def test_registration_detects_orientation_only_when_designated(self):
        path = Path((Line((0, 0), (12, 0)),))
        first, second = StitchRow("front", path, pitch=3), StitchRow("back", path, pitch=3)
        marks = AlignmentMark("front-datum", (3, 0)), AlignmentMark("back-datum", (9, 0))
        for reverse, second_pair in ((False, 4), (True, 2)):
            with self.subTest(reverse=reverse):
                pairs = pair_stitch_rows(first, second, reverse_second=reverse, tolerance=1e-9)
                self.assertIsNone(check_seam_orientation("join", pairs, tolerance=1e-9))
                check = check_seam_orientation("join", pairs, registration=marks, tolerance=1e-9)
                self.assertIsNotNone(check)
                assert check is not None
                self.assertEqual(
                    (check.seam_id, check.first_mark_id, check.second_mark_id),
                    ("join", "front-datum", "back-datum"),
                )
                self.assertEqual(
                    (check.first_pair, check.second_pair, check.matches), (2, second_pair, reverse)
                )
                self.assertEqual(pairs[1], ((3, 0), (9 if reverse else 3, 0)))

    def test_registration_requires_one_punch_for_each_mark(self):
        pairs = (((0, 0), (0, 0)), ((3, 0), (3, 0)), ((6, 0), (6, 0)))
        for center, tolerance, message in (
            ((3, 1), 1e-9, "no punch"),
            ((3, 0), 3, "more than one punch"),
        ):
            marks = AlignmentMark("front-datum", center), AlignmentMark("back-datum", (3, 0))
            with self.subTest(center=center, tolerance=tolerance):
                with self.assertRaisesRegex(ValueError, f"join.*front-datum.*{message}"):
                    check_seam_orientation("join", pairs, registration=marks, tolerance=tolerance)

    def test_punch_gap_runs_keep_original_indices_and_worst_gap(self):
        pose = RigidTransform(Frame((0, 0, 0), (1, 0, 0), _NORMAL))
        pairs = tuple(((0, 0), (0, gap)) for gap in (0, 0.6, 1.2, 0.5, 0.8))
        checks = inspect_punch_pairs(pairs, pose, pose, tolerance=0.5)
        runs = summarize_punch_gaps(checks)
        self.assertEqual(
            [(run.first_pair, run.last_pair, run.worst_pair) for run in runs],
            [(2, 3, 3), (5, 5, 5)],
        )
        self.assertVector(tuple(run.worst_gap for run in runs), (1.2, 0.8))
        self.assertEqual(
            summarize_punch_gaps(inspect_punch_pairs(pairs, pose, pose, tolerance=2)), ()
        )
        tie = (((0, 0), (0, 1)),) * 2
        (run,) = summarize_punch_gaps(inspect_punch_pairs(tie, pose, pose, tolerance=0.5))
        self.assertEqual((run.first_pair, run.last_pair, run.worst_pair), (1, 2, 1))
