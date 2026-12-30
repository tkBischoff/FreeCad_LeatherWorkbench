import math
import unittest

from freecad.leatherworking.core.paths import Line, Path
from freecad.leatherworking.core.stitches import (
    SeamSpan,
    feasible_stitch_counts,
    pair_seam_stitches,
)


def horizontal_span(name, y, start, end):
    return SeamSpan(name, Path((Line((0, y), (20, y)),)), start, end)


class SeamTests(unittest.TestCase):
    def test_feasible_counts_include_both_pitch_limits_and_no_rounded_solution(self):
        path = Path((Line((0, 0), (25, 0)),))
        first = SeamSpan("first", path, 0, 24)
        second = SeamSpan("second", path, 25, 1)
        options = tuple(
            feasible_stitch_counts(first, second, min_pitch=3, max_pitch=4, tolerance=0)
        )
        self.assertEqual(tuple(option.count for option in options), (7, 8, 9))
        for option, expected in zip(options, (4, 24 / 7, 3), strict=True):
            self.assertAlmostEqual(option.first_pitch, expected, delta=1e-9)
            self.assertAlmostEqual(option.second_pitch, expected, delta=1e-9)
        self.assertEqual(
            tuple(feasible_stitch_counts(first, second, min_pitch=3.6, max_pitch=3.8, tolerance=0)),
            (),
        )
        partner = SeamSpan("second", path, 25, 0)
        options = tuple(
            feasible_stitch_counts(first, partner, min_pitch=3, max_pitch=4, tolerance=1)
        )
        self.assertEqual(tuple(option.count for option in options), (8, 9))
        for option, expected_a, expected_b in zip(
            options, (24 / 7, 3), (25 / 7, 25 / 8), strict=True
        ):
            self.assertAlmostEqual(option.first_pitch, expected_a, delta=1e-9)
            self.assertAlmostEqual(option.second_pitch, expected_b, delta=1e-9)
        with self.assertRaisesRegex(ValueError, "first.*24 mm.*second.*25 mm"):
            feasible_stitch_counts(first, partner, min_pitch=3, max_pitch=4, tolerance=0.5)

    def test_feasible_counts_include_decimal_pitch_boundaries(self):
        first = horizontal_span("Pocket", 0, 0, 12)
        second = horizontal_span("Backing", 5, 0, 12)
        for lower, upper, expected in (
            (2, 2.4, ((6, 2.4, 2.4), (7, 2, 2))),
            (2.4, 2.4, ((6, 2.4, 2.4),)),
            (2, math.nextafter(2.4, 0), ((7, 2, 2),)),
        ):
            with self.subTest(lower=lower, upper=upper):
                options = feasible_stitch_counts(
                    first, second, min_pitch=lower, max_pitch=upper, tolerance=0
                )
                self.assertEqual(
                    tuple(
                        (option.count, option.first_pitch, option.second_pitch)
                        for option in options
                    ),
                    expected,
                )

    def assertPairs(self, actual, first_x, second_x):
        expected = tuple(zip(((x, 0) for x in first_x), ((x, 5) for x in second_x)))
        self.assertEqual(len(actual), len(expected))
        for pair, expected_pair in zip(actual, expected):
            for point, expected_point in zip(pair, expected_pair):
                for coordinate, expected_coordinate in zip(point, expected_point):
                    self.assertAlmostEqual(coordinate, expected_coordinate, delta=1e-9)

    def test_subspans_with_explicit_reversal(self):
        first = horizontal_span("Pocket", 0, 2, 8)
        second = horizontal_span("Backing", 5, 12, 6)
        as_directed = pair_seam_stitches(
            first, second, stitch_count=4, reverse_second=False, tolerance=0
        )
        reversed_pairs = pair_seam_stitches(
            first, second, stitch_count=4, reverse_second=True, tolerance=0
        )
        self.assertPairs(as_directed, (2, 4, 6, 8), (12, 10, 8, 6))
        self.assertPairs(reversed_pairs, (2, 4, 6, 8), (6, 8, 10, 12))

    def test_length_tolerance_preserves_both_spans(self):
        first = horizontal_span("Pocket", 0, 0, 6)
        second = horizontal_span("Backing", 5, 0, 6.125)
        pairs = pair_seam_stitches(
            first, second, stitch_count=3, reverse_second=False, tolerance=0.125
        )
        self.assertPairs(pairs, (0, 3, 6), (0, 3.0625, 6.125))
        with self.assertRaisesRegex(ValueError, r"Pocket.*6 mm.*Backing.*6\.125 mm"):
            pair_seam_stitches(
                first, second, stitch_count=3, reverse_second=False, tolerance=0.0625
            )

    def test_preserves_compatible_uneven_manual_rows(self):
        first = horizontal_span("Pocket", 0, 0, 6)
        second = horizontal_span("Backing", 5, 6, 0)
        marks = (0, 1, 4, 6)
        pairs = pair_seam_stitches(
            first,
            second,
            stitch_count=4,
            reverse_second=True,
            tolerance=0,
            first_manual=marks,
            second_manual=(6, 4, 1, 0),
        )
        self.assertPairs(pairs, marks, marks)

    def test_manual_rows_must_match_each_other_or_generated_marks(self):
        first = horizontal_span("Pocket", 0, 0, 6)
        second = horizontal_span("Backing", 5, 0, 6)
        regular = (0, 2, 4, 6)
        for second_manual in (None, regular):
            with self.subTest(second_manual=second_manual):
                with self.assertRaisesRegex(ValueError, "stitch 2"):
                    pair_seam_stitches(
                        first,
                        second,
                        stitch_count=4,
                        reverse_second=False,
                        tolerance=0,
                        first_manual=(0, 1, 4, 6),
                        second_manual=second_manual,
                    )
        pairs = pair_seam_stitches(
            first,
            second,
            stitch_count=4,
            reverse_second=False,
            tolerance=0,
            first_manual=regular,
        )
        self.assertPairs(pairs, regular, regular)

    def test_invalid_manual_rows_identify_the_span(self):
        first = horizontal_span("Pocket", 0, 0, 6)
        second = horizontal_span("Backing", 5, 0, 6)
        for marks in (
            (0, 2, 6),
            (0, 2, 2, 6),
            (0, 4, 2, 6),
            (0, math.nan, 4, 6),
            (-1, 2, 4, 6),
            (0, 2, 4, 7),
            (0, 2, 4, 5),
        ):
            with self.subTest(marks=marks), self.assertRaisesRegex(ValueError, "Backing"):
                pair_seam_stitches(
                    first,
                    second,
                    stitch_count=4,
                    reverse_second=False,
                    tolerance=0,
                    second_manual=marks,
                )

    def test_invalid_span_definitions(self):
        for name, start, end in (
            ("", 0, 6),
            ("Pocket", 6, 6),
            ("Pocket", -1, 6),
            ("Pocket", 0, 21),
            ("Pocket", 0, math.inf),
        ):
            with self.subTest(name=name, start=start, end=end), self.assertRaises(ValueError):
                horizontal_span(name, 0, start, end)

    def test_invalid_pair_settings_and_minimum_count(self):
        first = horizontal_span("Pocket", 0, 2, 8)
        second = horizontal_span("Backing", 5, 12, 6)
        for stitch_count, tolerance in ((1, 0), (2.5, 0), (True, 0), (2, -1), (2, math.nan)):
            with self.subTest(count=stitch_count, tolerance=tolerance):
                with self.assertRaises(ValueError):
                    pair_seam_stitches(
                        first,
                        second,
                        stitch_count=stitch_count,
                        reverse_second=False,
                        tolerance=tolerance,
                    )
        pairs = pair_seam_stitches(first, second, stitch_count=2, reverse_second=False, tolerance=0)
        self.assertPairs(pairs, (2, 8), (12, 6))
