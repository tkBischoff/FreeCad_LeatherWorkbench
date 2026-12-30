import unittest
from dataclasses import replace

from freecad.leatherworking.core.flex_equilibrium import _layout, _PanelSystem
from tests.unit.freecad.leatherworking.core.fl9_acceptance import (
    _section_points,
    _sections,
    make_fixture,
    measure_profile,
)


class FlexibleFixtureTests(unittest.TestCase):
    def test_signed_depth_ruler_is_relative_to_registered_chord(self):
        # A radius-50 circle over a 60 mm chord has a 10 mm sagitta.
        left, right, up = (4, 8, 1), (4, 68, 1), (0, 0, 1)
        for sign in (-1, 1):
            chord, depths, turns = measure_profile(
                left, right, up, (left, (4 + sign * 10, 38, 1), right)
            )
            self.assertAlmostEqual(chord, 60, delta=1e-9)
            self.assertAlmostEqual(depths[1], sign * 10, delta=1e-9)
            self.assertLess(turns[0] * sign, 0)
        _, depth, curvature = measure_profile(left, right, up, (left, (4, 38, 1), right))
        self.assertEqual(depth, (0, 0, 0))
        self.assertEqual(curvature, (0,))

    def test_lens_and_wall_pairs_keep_authored_travel_after_refinement(self):
        before = None
        for refined in (False, True):
            fixture = make_fixture("bag", refined=refined)
            for seam, (count, length) in zip(
                fixture.seams, ((5, 100), (5, 100), (3, 200), (3, 230)), strict=True
            ):
                pairs = seam.preview.pairs
                self.assertEqual(len(pairs), count)
                for side in (0, 1):
                    self.assertAlmostEqual(
                        pairs[-1][side].distance - pairs[0][side].distance, length, delta=1e-8
                    )
            flat = fixture.flat_snapshot()
            if before is not None:
                self.assertEqual(flat, before)
            before = flat


class RealSectionTests(unittest.TestCase):
    def test_sections_measure_cubic_field_between_mesh_vertices(self):
        try:
            import ngsolve as ng
            import scipy  # noqa: F401 - probe the optional solver dependency
            from netgen import meshing
        except ModuleNotFoundError as error:
            if error.name not in ("ngsolve", "netgen", "scipy"):
                raise
            self.skipTest(f"Optional FL9 shell trial requires {error.name}")

        states = []
        for shell in make_fixture("control").shells:
            shell = replace(shell, seed_z_mm=(), sample_points_xy_mm=_section_points(200))
            system = _PanelSystem(
                ng, meshing, shell, _layout(shell, False, False), (0, 0, 0), ng.Parameter(0)
            )
            if shell.panel.instance.instance_id == "front":
                u = ng.x * (50 - ng.x) * (200 - ng.x) / (625 * 175)
                system.solution.components[0].Set(ng.CF((0, 0, u)))
            states.append(system.result(ng, (0, 0, 0)))

        for (_, back_depth, _), (chord, front_depth, _) in _sections(tuple(states)):
            self.assertAlmostEqual(chord, 200, delta=1e-9)
            self.assertAlmostEqual(back_depth[1], -4, delta=1e-9)
            self.assertAlmostEqual(front_depth[1], 5, delta=1e-9)

    def test_bag_base_punches_do_not_require_collision_clearance(self):
        try:
            import ipctk  # noqa: F401 - probe the optional contact dependency
            import ngsolve as ng
            import numpy as np
            import scipy  # noqa: F401 - probe the optional solver dependency
            from netgen import meshing
        except ModuleNotFoundError as error:
            if error.name not in ("ipctk", "ngsolve", "netgen", "scipy"):
                raise
            self.skipTest(f"Optional FL9 contact trial requires {error.name}")

        from freecad.leatherworking.core.flex_contact import ContactSettings, _ShellContact
        from freecad.leatherworking.core.flex_stitches import _bind_seams

        for refined in (False, True):
            fixture = make_fixture("bag", refined=refined)
            shells = fixture.shells
            seams = _bind_seams(
                fixture.seams, tuple(s.panel for s in shells), tuple(s.thickness_mm for s in shells)
            )
            systems = tuple(
                _PanelSystem(
                    ng, meshing, shell, _layout(shell, False, i == 0), (0, 0, 0), ng.Parameter(0)
                )
                for i, shell in enumerate(shells)
            )
            ends = np.cumsum([s.space.ndof + len(s.multipliers) for s in systems])
            contact = _ShellContact(
                ng, systems, (0, *ends[:-1]), ends[-1], ContactSettings(), seams, (), ()
            )
            original = contact.positions()
            for seam in seams:
                name = seam.preview.proposal.seam_id
                if not name.endswith("-base"):
                    continue
                names = tuple(shells[i].panel.instance.instance_id for i in seam.sides)
                pair = next(pair for pair, _ in contact.pairs if pair.names == names)
                rest, split = pair.mesh.rest_positions[:, :2], pair.first_count
                for n, (a, b) in enumerate(seam.pairs, 1):
                    with self.subTest(refined=refined, seam=name, punch=n):
                        left = set(
                            np.flatnonzero(
                                np.max(np.abs(rest[:split] - a.rest_point), axis=1) < 1e-8
                            )
                        )
                        right = set(
                            split
                            + np.flatnonzero(
                                np.max(np.abs(rest[split:] - b.rest_point), axis=1) < 1e-8
                            )
                        )
                        self.assertTrue(left and right)
                        p = original[pair.indices]
                        p[split:] += p[min(left)] - p[min(right)]
                        candidates = ipctk.Candidates()
                        candidates.build(pair.mesh, p, pair.minimum / 2)
                        for candidate in (*candidates.fv_candidates, *candidates.ee_candidates):
                            ids = set(candidate.vertex_ids(pair.mesh.edges, pair.mesh.faces))
                            self.assertFalse(ids & left and ids & right)
