import math
import unittest

from freecad.leatherworking.core.assembly import AssemblyJoin, flat_stack_spacing, place_assembly
from freecad.leatherworking.core.paths import Arc, Line, Path
from freecad.leatherworking.core.patterns import (
    PatternInstance,
    PatternMetadata,
    PatternPiece,
    StitchRow,
    pair_stitch_rows,
)
from freecad.leatherworking.core.print_geometry import map_pattern_tiles
from freecad.leatherworking.core.print_plan import PrintPiece, build_print_plan
from freecad.leatherworking.core.tile_layout import PaperSize
from freecad.leatherworking.core.transforms import Frame, RigidTransform, align_flat_faces


def stitch_row(mark_id, offset):
    a = 2 + offset
    c, d = (10 + offset, 10 + offset), (180 + offset, 10 + offset)
    b = 188 + offset
    return StitchRow(
        mark_id,
        Path(
            (
                Line((a, 50 + offset), (a, c[1])),
                Arc(c, 8, math.pi, math.pi / 2),
                Line((c[0], a), (d[0], a)),
                Arc(d, 8, -math.pi / 2, math.pi / 2),
                Line((b, d[1]), (b, 50 + offset)),
            )
        ),
        pitch=10,
    )


def wallet_pieces():
    pocket = PatternPiece(
        PatternMetadata("pocket", "Wallet pocket", face="grain", thickness=1.5),
        Path(
            (
                Line((10, 0), (180, 0)),
                Arc((180, 10), 10, -math.pi / 2, math.pi / 2),
                Line((190, 10), (190, 60)),
                Line((190, 60), (0, 60)),
                Line((0, 60), (0, 10)),
                Arc((10, 10), 10, math.pi, math.pi / 2),
            )
        ),
        stitch_rows=(stitch_row("pocket-stitch", 0),),
    )
    a, b, c, d = (0, 0), (200, 0), (200, 70), (0, 70)
    backing = PatternPiece(
        PatternMetadata("back", "Wallet backing", face="grain", thickness=1.5),
        Path((Line(a, b), Line(b, c), Line(c, d), Line(d, a))),
        stitch_rows=(stitch_row("back-stitch", 5),),
    )
    return pocket, backing


def preview_wallet(pocket, backing, pairs, spacing):
    pocket_instance = PatternInstance("pocket-preview", pocket.metadata.piece_id)
    back_instance = PatternInstance("back-preview", backing.metadata.piece_id)
    (px, py), (bx, by) = pairs[0]
    reference_direction = (1, 0, 0)
    pocket_face = Frame((px, py, 0), reference_direction, (0, 0, -1))
    back_face = Frame((bx, by, 0), reference_direction, (0, 0, 1))
    join = AssemblyJoin(
        "pocket-to-back",
        back_instance.instance_id,
        pocket_instance.instance_id,
        align_flat_faces(back_face, pocket_face, spacing=spacing),
        tuple(((bx, by, spacing), (px, py, 0)) for (px, py), (bx, by) in pairs),
    )
    return place_assembly(
        (back_instance.instance_id, pocket_instance.instance_id),
        (join,),
        anchor_id=back_instance.instance_id,
        anchor=RigidTransform(Frame((0, 0, 0), reference_direction, (0, 0, 1))),
        distance_tolerance=1e-9,
        angle_tolerance=1e-9,
    )


def wallet_print(pocket, backing):
    pieces = pocket, backing
    plan = build_print_plan(tuple(map(PrintPiece.from_pattern, pieces)), PaperSize.A4)
    return plan, map_pattern_tiles(plan, pieces)


class WalletWorkflowTests(unittest.TestCase):
    def assertCoordinates(self, actual, expected):
        for value, reference in zip(actual, expected, strict=True):
            self.assertAlmostEqual(value, reference, delta=1e-9)

    def test_sampled_stitches_pair_and_align_in_the_wallet_stack(self):
        pocket, backing = wallet_pieces()
        (pocket_row,), (back_row,) = pocket.stitch_rows, backing.stitch_rows
        pocket_marks, back_marks = tuple(pocket_row.points()), tuple(back_row.points())
        self.assertAlmostEqual(pocket_row.path.length, 250 + 8 * math.pi, delta=1e-9)
        self.assertEqual(len(pocket_marks), 28)
        self.assertCoordinates(pocket_marks[0], (2, 50))
        self.assertCoordinates(pocket_marks[22], (190 - 4 * math.pi, 2))
        self.assertCoordinates(pocket_marks[-1], (188, 70 - 8 * math.pi))

        pairs = pair_stitch_rows(pocket_row, back_row, reverse_second=False, tolerance=1e-9)
        preview = preview_wallet(pocket, backing, pairs, 1.5)
        self.assertEqual(preview.unplaced, ())
        self.assertEqual(preview.conflicts, ())
        pose = preview.placements["pocket-preview"]
        self.assertCoordinates(pose.apply_point((0, 0, 0)), (5, 5, 1.5))
        for (pocket_pair, back_pair), pocket_mark, back_mark in zip(
            pairs, pocket_marks, back_marks, strict=True
        ):
            self.assertCoordinates(pocket_pair, pocket_mark)
            self.assertCoordinates(back_pair, back_mark)
            x, y = pocket_mark
            self.assertCoordinates(back_mark, (x + 5, y + 5))
            self.assertCoordinates(pose.apply_point((x, y, 0)), (*back_mark, 1.5))

    def test_stack_spacing_edit_leaves_print_plan_and_geometry_unchanged(self):
        pocket, backing = wallet_pieces()
        pairs = pair_stitch_rows(
            pocket.stitch_rows[0], backing.stitch_rows[0], reverse_second=False, tolerance=1e-9
        )
        thicknesses = (backing.metadata.thickness, pocket.metadata.thickness)
        first = preview_wallet(pocket, backing, pairs, flat_stack_spacing(*thicknesses))
        plan, pages = wallet_print(pocket, backing)

        self.assertEqual(plan.calibration.page_number, 1)
        self.assertEqual(
            [(page.page_number, page.tile_id) for page in plan.tiles],
            [(2, "P1-R1-C1"), (3, "P1-R1-C2"), (4, "P2-R1-C1"), (5, "P2-R1-C2")],
        )
        self.assertCoordinates(pages[0].stitch_rows[0].punches[22], (206 - 4 * math.pi, 215))
        self.assertCoordinates(pages[1].stitch_rows[0].punches[22], (38 - 4 * math.pi, 215))

        edited = preview_wallet(
            pocket, backing, pairs, flat_stack_spacing(*thicknesses, clearance=1.5)
        )
        self.assertNotEqual(first.placements["pocket-preview"], edited.placements["pocket-preview"])
        self.assertEqual(first.placements["back-preview"], edited.placements["back-preview"])
        self.assertCoordinates(
            edited.placements["pocket-preview"].apply_point((0, 0, 0)), (5, 5, 3)
        )
        self.assertEqual(wallet_print(pocket, backing), (plan, pages))
