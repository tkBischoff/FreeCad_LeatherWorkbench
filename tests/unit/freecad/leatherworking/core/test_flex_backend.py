"""Optional FL4 feasibility check; this is not a shell equilibrium test."""

import unittest


class NGSolveKinematicsTests(unittest.TestCase):
    def test_affine_fields_on_triangular_mesh(self):
        try:
            from netgen.geom2d import unit_square
            from ngsolve import H1, GridFunction, Integrate, Mesh, grad, x, y
        except ModuleNotFoundError as error:
            if error.name not in ("ngsolve", "netgen"):
                raise
            self.skipTest("Optional FL4 NGSolve backend is not installed")

        mesh = Mesh(unit_square.GenerateMesh(maxh=0.25))
        space = H1(mesh, order=1)
        for label, expressions, strain, stretch in (
            ("rigid rotation", (0, y, -x), 0, 1),
            ("extension", (1.1 * x, y, 0), 0.105, 1.1),
        ):
            with self.subTest(case=label):
                fields = [GridFunction(space) for _ in expressions]
                for field, expression in zip(fields, expressions, strict=True):
                    field.Set(expression)
                gradients = [grad(field) for field in fields]
                c11 = sum(g[0] * g[0] for g in gradients)
                c22 = sum(g[1] * g[1] for g in gradients)
                c12 = sum(g[0] * g[1] for g in gradients)
                # Check the whole unit domain, not only an average that could hide local errors.
                for error in ((c11 - 1) / 2 - strain, (c22 - 1) / 2, c12 / 2):
                    self.assertLess(Integrate(error * error, mesh) ** 0.5, 1e-10)
                self.assertAlmostEqual(Integrate(c11, mesh) ** 0.5, stretch, delta=1e-10)
                self.assertAlmostEqual(Integrate(c22, mesh) ** 0.5, 1, delta=1e-10)


class IPCContactFeasibilityTests(unittest.TestCase):
    def test_swept_triangles_detect_crossing_despite_clear_endpoints(self):
        try:
            import ipctk
        except ModuleNotFoundError as error:
            if error.name != "ipctk":
                raise
            self.skipTest("Optional FL4 IPC Toolkit is not installed")
        import numpy as np

        start = np.array(
            ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 2), (1, 0, 2), (0, 1, 2)), dtype=float
        )
        faces = np.array(((0, 1, 2), (3, 4, 5)), dtype=np.int32)
        mesh = ipctk.CollisionMesh(start, ipctk.edges(faces), faces)
        crossed, separated = start.copy(), start.copy()
        crossed[3:, 2] = -2
        separated[3:, 2] = 3
        for endpoint in (start, crossed):
            self.assertTrue(ipctk.is_step_collision_free(mesh, endpoint, endpoint, 1.5))
        self.assertFalse(ipctk.is_step_collision_free(mesh, start, crossed, 1.5))
        self.assertTrue(ipctk.is_step_collision_free(mesh, start, separated, 1.5))
        approached = start.copy()
        approached[3:, 2] = 1
        self.assertTrue(ipctk.is_step_collision_free(mesh, start, approached, 0.0))
        self.assertFalse(ipctk.is_step_collision_free(mesh, start, approached, 1.5))
