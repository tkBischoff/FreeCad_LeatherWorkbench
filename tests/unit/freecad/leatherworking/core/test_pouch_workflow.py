import math
import unittest

from freecad.leatherworking.core.assembly import AssemblyJoin, place_assembly
from freecad.leatherworking.core.fold_preview import FoldHinge, place_fold_regions
from freecad.leatherworking.core.paths import Line, Path
from freecad.leatherworking.core.patterns import (
    FoldLine,
    PatternMetadata,
    PatternPiece,
    StitchRow,
    pair_stitch_rows,
)
from freecad.leatherworking.core.print_geometry import map_pattern_tiles
from freecad.leatherworking.core.print_plan import PrintPiece, build_print_plan
from freecad.leatherworking.core.seam_alignment import inspect_punch_pairs
from freecad.leatherworking.core.tile_layout import PaperSize
from freecad.leatherworking.core.transforms import Frame, RigidTransform


def rectangle(width, height):
    a, b, c, d = (0, 0), (width, 0), (width, height), (0, height)
    return Path((Line(a, b), Line(b, c), Line(c, d), Line(d, a)))


class PouchWorkflowTests(unittest.TestCase):
    def assertPoint(self, actual, expected):
        self.assertAlmostEqual(math.dist(actual, expected), 0, delta=1e-9)

    def test_folded_preview_and_seam_inspection_leave_flat_print_unchanged(self):
        front_hinge, back_hinge = Line((0, 10), (8, 10)), Line((0, 30), (8, 30))
        front_row = StitchRow("front-edge", Path((Line((0, 0), (8, 0)),)), pitch=4)
        side_row = StitchRow("side-edge", Path((Line((0, 10), (8, 10)),)), pitch=4)
        strip = PatternPiece(
            PatternMetadata("strip", "Pouch strip", "grain", 1.5),
            rectangle(8, 40),
            stitch_rows=(front_row,),
            folds=(FoldLine("front", front_hinge), FoldLine("back", back_hinge)),
        )
        side = PatternPiece(
            PatternMetadata("side", "Pouch side", "grain", 1.5),
            rectangle(8, 10),
            stitch_rows=(side_row,),
        )
        pieces = strip, side
        x, z = (1, 0, 0), (0, 0, 1)
        anchor = RigidTransform(Frame((0, 0, 0), x, z))
        pairs = pair_stitch_rows(front_row, side_row, reverse_second=False, tolerance=1e-9)

        def print_pieces():
            plan = build_print_plan(tuple(map(PrintPiece.from_pattern, pieces)), PaperSize.A4)
            return plan, map_pattern_tiles(plan, pieces)

        def preview(front_angle, side_height):
            regions = place_fold_regions(
                {"base": {}, "front": {"tip": (8, 0)}, "back": {"tip": (8, 40)}},
                (
                    FoldHinge("base", "front", front_hinge, front_angle),
                    FoldHinge("base", "back", back_hinge, math.pi / 2),
                ),
                anchor_id="base",
                anchor=anchor,
            )
            side_origin = (0, 10, side_height)
            join = AssemblyJoin(
                "side-placement",
                "strip",
                "side",
                RigidTransform(Frame(side_origin, x, (0, -1, 0))),
                ((side_origin, (0, 0, 0)),),
            )
            assembly = place_assembly(
                ("strip", "side"),
                (join,),
                anchor_id="strip",
                anchor=regions["base"].pose,
                distance_tolerance=1e-9,
                angle_tolerance=1e-9,
            )
            self.assertEqual(assembly.conflicts, ())
            checks = inspect_punch_pairs(
                pairs, regions["front"].pose, assembly.placements["side"], tolerance=1e-9
            )
            return regions, checks

        printed = print_pieces()
        strip_page, _ = printed[1]
        self.assertAlmostEqual(strip_page.outline.segments[1].length, 40, delta=1e-9)
        self.assertEqual(strip_page.stitch_rows[0].punches, ((16, 233), (20, 233), (24, 233)))

        folded, checks = preview(-math.pi / 2, 0)
        self.assertPoint(folded["front"].marks["tip"], (8, 10, 10))
        self.assertPoint(folded["back"].marks["tip"], (8, 30, 10))
        for check, expected_x in zip(checks, (0, 4, 8), strict=True):
            self.assertPoint(check.first, (expected_x, 10, 10))
            self.assertPoint(check.second, (expected_x, 10, 10))
            self.assertFalse(check.outside_tolerance)

        _, displaced = preview(-math.pi / 2, -2)
        self.assertPoint(displaced[-1].second, (8, 10, 8))
        self.assertAlmostEqual(displaced[-1].gap, 2, delta=1e-9)
        self.assertTrue(displaced[-1].outside_tolerance)

        unfolded, _ = preview(0, 0)
        self.assertPoint(unfolded["front"].marks["tip"], (8, 0, 0))
        self.assertEqual(unfolded["back"], folded["back"])
        self.assertEqual(print_pieces(), printed)
