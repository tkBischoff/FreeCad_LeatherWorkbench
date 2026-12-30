import math
import unittest
from dataclasses import replace

from freecad.leatherworking.core.flex_material import EstimatedMaterial, MeasuredMaterial


class FlexibleMaterialTests(unittest.TestCase):
    def test_plane_stress_coefficients_and_thickness_scaling(self):
        material = EstimatedMaterial(12, 0.25, "synthetic firm preset")
        self.assertIn("Qualitative", material.provenance)
        for thickness, a_factor, d_factor in ((2, 1, 1), (4, 2, 8)):
            stiffness = material.stiffness(thickness)
            for entries, factor, expected in (
                (stiffness.membrane, a_factor, (25.6, 6.4, 9.6)),
                (stiffness.bending, d_factor, (128 / 15, 32 / 15, 3.2)),
            ):
                for actual, nominal in zip(
                    (entries.longitudinal, entries.coupling, entries.shear), expected
                ):
                    self.assertAlmostEqual(actual, factor * nominal, delta=1e-9)
        self.assertAlmostEqual(
            material.strip_rigidity(2, 10, cylindrical=True), 256 / 3, delta=1e-9
        )
        self.assertAlmostEqual(material.strip_rigidity(2, 10, cylindrical=False), 80, delta=1e-9)

    def test_measured_coefficients_are_independent_and_not_rescaled(self):
        measured = MeasuredMaterial(
            2, 24, 7, 0, "tension; normalized by width", "cylindrical bending per unit width"
        )
        values = measured.stiffness(2)
        self.assertAlmostEqual(values.membrane.longitudinal, 24, delta=1e-9)
        self.assertAlmostEqual(values.bending.longitudinal, 7, delta=1e-9)
        with self.assertRaisesRegex(ValueError, "sample thickness"):
            measured.stiffness(3)
        for change in ({"bending_d11": math.nan}, {"membrane_a11": -1}, {"bending_source": " "}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                replace(measured, **change)

    def test_invalid_isotropic_inputs(self):
        for modulus, poisson, thickness in (
            (0, 0, 2),
            (12, -1, 2),
            (12, 0.5, 2),
            (12, 0, math.inf),
        ):
            with self.subTest(modulus=modulus, poisson=poisson, thickness=thickness):
                with self.assertRaises(ValueError):
                    EstimatedMaterial(modulus, poisson, "synthetic").stiffness(thickness)
