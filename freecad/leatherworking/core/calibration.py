"""Report independent print calibration measurements without rescaling geometry."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class SpanMeasurement:
    nominal: float
    measured: float | None = None


@dataclass(frozen=True)
class CalibrationCheck:
    error: float
    within_tolerance: bool


@dataclass(frozen=True)
class CalibrationReport:
    x: CalibrationCheck | None
    y: CalibrationCheck | None
    taped_join: CalibrationCheck | None


def evaluate_calibration(
    *,
    x: SpanMeasurement,
    y: SpanMeasurement,
    taped_join: SpanMeasurement,
    tolerance: float,
) -> CalibrationReport:
    """Compare reported lengths in mm; None means the check is unverified."""
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("Calibration tolerance must be finite and nonnegative")

    def compare(name: str, span: SpanMeasurement) -> CalibrationCheck | None:
        if not math.isfinite(span.nominal) or span.nominal <= 0:
            raise ValueError(f"{name}: nominal calibration length must be finite and positive")
        if span.measured is None:
            return None
        if not math.isfinite(span.measured) or span.measured <= 0:
            raise ValueError(f"{name}: measured calibration length must be finite and positive")
        error = span.measured - span.nominal
        return CalibrationCheck(error, abs(error) <= tolerance)

    return CalibrationReport(compare("X", x), compare("Y", y), compare("Taped join", taped_join))
