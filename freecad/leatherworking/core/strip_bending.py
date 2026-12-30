"""Pure bending of two tangent-continuous strips; not a seam model."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class StripBend:
    rotations: tuple[float, float]
    moment: float


def bend_two_strips(
    lengths: tuple[float, float],
    rigidities: tuple[float, float],
    *,
    rotation: float,
) -> StripBend:
    """Split an end rotation (rad) with no transverse loads or end translation constraints.

    Lengths are in mm, rigidities in N mm², and the common moment in N mm.
    """
    if not all(0 < value < math.inf for value in (*lengths, *rigidities)):
        raise ValueError("Strip lengths and rigidities must be finite and positive")
    if not math.isfinite(rotation):
        raise ValueError("Imposed strip rotation must be finite")
    a, b = (length / rigidity for length, rigidity in zip(lengths, rigidities, strict=True))
    compliance = a + b
    if not (a > 0 and b > 0 and math.isfinite(compliance)):
        raise ValueError("Strip compliances are outside the representable range")
    moment = rotation / compliance
    if not math.isfinite(moment):
        raise ValueError("Strip bending moment is outside the representable range")
    return StripBend((rotation * (a / compliance), rotation * (b / compliance)), moment)
