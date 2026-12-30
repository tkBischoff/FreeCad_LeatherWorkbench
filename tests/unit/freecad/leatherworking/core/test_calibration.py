import math
import unittest

from freecad.leatherworking.core.calibration import SpanMeasurement, evaluate_calibration


class CalibrationTests(unittest.TestCase):
    def test_signed_errors_at_both_axes_and_the_taped_join(self):
        report = evaluate_calibration(
            x=SpanMeasurement(100, 99.5),
            y=SpanMeasurement(100, 100.25),
            taped_join=SpanMeasurement(100, 100.75),
            tolerance=0.5,
        )
        for check, expected, passes in (
            (report.x, -0.5, True),
            (report.y, 0.25, True),
            (report.taped_join, 0.75, False),
        ):
            assert check is not None
            self.assertEqual((check.error, check.within_tolerance), (expected, passes))

    def test_missing_axes_do_not_affect_a_join_with_its_own_nominal_length(self):
        report = evaluate_calibration(
            x=SpanMeasurement(100),
            y=SpanMeasurement(100),
            taped_join=SpanMeasurement(60, 59.5),
            tolerance=0.5,
        )
        self.assertIsNone(report.x)
        self.assertIsNone(report.y)
        assert report.taped_join is not None
        self.assertEqual(
            (report.taped_join.error, report.taped_join.within_tolerance), (-0.5, True)
        )

    def test_invalid_calibration_lengths_and_tolerance_are_rejected(self):
        for span, tolerance, message in (
            (SpanMeasurement(0), 0.5, "Taped join.*nominal"),
            (SpanMeasurement(100, math.inf), 0.5, "Taped join.*measured"),
            (SpanMeasurement(100, -1), 0.5, "Taped join.*measured"),
            (SpanMeasurement(100, 100), math.nan, "tolerance"),
        ):
            with (
                self.subTest(span=span, tolerance=tolerance),
                self.assertRaisesRegex(ValueError, message),
            ):
                evaluate_calibration(
                    x=SpanMeasurement(100),
                    y=SpanMeasurement(100),
                    taped_join=span,
                    tolerance=tolerance,
                )
