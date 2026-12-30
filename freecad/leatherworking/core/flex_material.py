"""Homogeneous isotropic material inputs for flexible previews."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class IsotropicStiffness:
    """Plane-stress matrix entries for engineering shear."""

    longitudinal: float
    coupling: float
    shear: float


@dataclass(frozen=True)
class ShellStiffness:
    membrane: IsotropicStiffness  # N/mm
    bending: IsotropicStiffness  # N mm


def _positive(value: float, name: str) -> None:
    if not 0 < value < math.inf:
        raise ValueError(f"{name} must be finite and positive")


def _poisson(value: float) -> None:
    if not -1 < value < 0.5:
        raise ValueError("Poisson ratio must lie between -1 and 0.5")


def _isotropic(longitudinal: float, poisson: float) -> IsotropicStiffness:
    shear = longitudinal * ((1 - poisson) / 2)
    _positive(longitudinal, "Longitudinal stiffness")
    _positive(shear, "Shear stiffness")
    return IsotropicStiffness(longitudinal, longitudinal * poisson, shear)


@dataclass(frozen=True)
class EstimatedMaterial:
    """Young's modulus (N/mm²) and assumed Poisson ratio; presets are qualitative."""

    modulus: float
    poisson: float
    estimate_source: str

    def __post_init__(self) -> None:
        _positive(self.modulus, "Young's modulus")
        _poisson(self.poisson)
        if not self.estimate_source.strip():
            raise ValueError("Estimated stiffness requires a source")

    @property
    def provenance(self) -> str:
        return f"Qualitative estimate: {self.estimate_source}"

    def stiffness(self, thickness: float) -> ShellStiffness:
        _positive(thickness, "Thickness in mm")
        axial = self.modulus * thickness / (1 - self.poisson * self.poisson)
        bending = axial * (thickness / 12) * thickness
        return ShellStiffness(_isotropic(axial, self.poisson), _isotropic(bending, self.poisson))

    def strip_rigidity(self, thickness: float, width: float, *, cylindrical: bool) -> float:
        """Return N mm² for cylindrical curvature or a laterally free narrow beam."""
        _positive(width, "Strip width in mm")
        rigidity = width * self.stiffness(thickness).bending.longitudinal
        if not cylindrical:
            rigidity *= 1 - self.poisson * self.poisson
        _positive(rigidity, "Strip rigidity")
        return rigidity


@dataclass(frozen=True)
class MeasuredMaterial:
    """Effective A11 and D11 at the sample thickness, with an assumed Poisson ratio.

    Enter plate coefficients, not raw strip rigidity; record the test and
    width convention used to obtain each coefficient in its source note.
    """

    sample_thickness: float
    membrane_a11: float
    bending_d11: float
    poisson: float
    membrane_source: str
    bending_source: str

    def __post_init__(self) -> None:
        _positive(self.sample_thickness, "Sample thickness in mm")
        _positive(self.membrane_a11, "Measured A11")
        _positive(self.bending_d11, "Measured D11")
        _poisson(self.poisson)
        if not self.membrane_source.strip() or not self.bending_source.strip():
            raise ValueError("Measured stiffness requires both source notes")

    def stiffness(self, thickness: float) -> ShellStiffness:
        if thickness != self.sample_thickness:
            raise ValueError("Measured stiffness applies only at the sample thickness")
        return ShellStiffness(
            _isotropic(self.membrane_a11, self.poisson),
            _isotropic(self.bending_d11, self.poisson),
        )
