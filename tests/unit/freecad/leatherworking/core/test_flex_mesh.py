import unittest

from freecad.leatherworking.core.flex_mesh import DeformedPanel, MeshedPanel, RestMesh
from freecad.leatherworking.core.patterns import PatternInstance


class FlexibleMeshTests(unittest.TestCase):
    def test_rest_binding_survives_remeshing_and_translation(self):
        vertices = ((0, 0), (10, 0), (0, 10))
        instance = PatternInstance("front", "panel")
        coarse = MeshedPanel(instance, RestMesh(vertices, ((0, 1, 2),), "grain"))
        fine = MeshedPanel(
            instance,
            RestMesh(
                (*vertices, (5, 0), (5, 5), (0, 5)),
                ((0, 3, 5), (3, 1, 4), (5, 4, 2), (3, 4, 5)),
                "grain",
            ),
        )
        landmark = coarse.bind("datum", (2, 3))
        for actual, expected in zip(landmark.weights, (0.5, 0.2, 0.3)):
            self.assertAlmostEqual(actual, expected, delta=1e-9)
        for panel in (coarse, fine):
            deformed = DeformedPanel(
                panel, tuple((x + 4, y - 2, 7) for x, y in panel.mesh.vertices)
            )
            for actual, expected in zip(deformed.sample(panel.bind("datum", (2, 3))), (6, 1, 7)):
                self.assertAlmostEqual(actual, expected, delta=1e-9)
        with self.assertRaisesRegex(ValueError, "rebind"):
            deformed.sample(landmark)

    def test_instances_share_rest_mesh_but_not_state(self):
        mesh = RestMesh(((0, 0), (10, 0), (0, 10)), ((0, 1, 2),), "flesh")
        a, b = (MeshedPanel(PatternInstance(name, "panel"), mesh) for name in ("front", "back"))
        landmark = a.bind("datum", (2, 3))
        for panel, height in ((a, 0), (b, 5)):
            state = DeformedPanel(panel, tuple((x, y, height) for x, y in mesh.vertices))
            self.assertAlmostEqual(state.sample(panel.bind("datum", (2, 3)))[2], height, delta=1e-9)
        with self.assertRaisesRegex(ValueError, "another instance"):
            state.sample(landmark)

    def test_cutout_material_binding_and_invalid_meshes(self):
        vertices = ((0, 0), (10, 0), (10, 10), (0, 10), (4, 4), (6, 4), (6, 6), (4, 6))
        triangles = (
            (0, 1, 5),
            (0, 5, 4),
            (1, 2, 6),
            (1, 6, 5),
            (2, 3, 7),
            (2, 7, 6),
            (3, 0, 4),
            (3, 4, 7),
        )
        panel = MeshedPanel(
            PatternInstance("front", "panel"),
            RestMesh(vertices, triangles, "grain", ((4, 5, 6, 7),)),
        )
        RestMesh(vertices, triangles, "grain", ((7, 6, 5, 4),))
        for outer in ((0, 1, 2, 3), (3, 2, 1, 0)):
            with self.subTest(outer=outer), self.assertRaisesRegex(ValueError, "enclose a hole"):
                RestMesh(vertices, triangles, "grain", (outer,))
        with self.assertRaisesRegex(ValueError, "hole.*outside"):
            panel.bind("hole", (5, 5))
        self.assertEqual(panel.bind("edge", (4, 5)).rest_point, (4, 5))
        for indices in ((0, 5, 1), (0, 4, 6), (0, 1, 9)):
            with self.subTest(indices=indices), self.assertRaises(ValueError):
                RestMesh(vertices, (indices,), "grain")
        with self.assertRaisesRegex(ValueError, "mesh boundary"):
            RestMesh(vertices, triangles, "grain", ((0, 5, 4),))

    def test_deformed_positions_require_xyz_at_construction(self):
        mesh = RestMesh(((0, 0), (10, 0), (0, 10)), ((0, 1, 2),), "grain")
        panel = MeshedPanel(PatternInstance("front", "panel"), mesh)
        for point in ((0, 0), (0, 0, 0, 1)):
            with self.subTest(point=point), self.assertRaisesRegex(ValueError, "front.*XYZ"):
                DeformedPanel(panel, ((0, 0, 0), (10, 0, 0), point))
