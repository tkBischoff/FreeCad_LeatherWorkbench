import unittest
from dataclasses import replace

from freecad.leatherworking.core.paths import Line, Path
from freecad.leatherworking.core.patterns import PatternMetadata, PatternPiece
from freecad.leatherworking.core.print_geometry import map_pattern_tiles
from freecad.leatherworking.core.print_plan import (
    PrintPiece,
    TilePage,
    build_print_plan,
    plan_pattern_export,
)
from freecad.leatherworking.core.tile_layout import Insets, PaperSize, Rect


def example_pieces():
    return (
        PrintPiece("Body", Rect(0, 0, 300, 400), quantity=2),
        PrintPiece("Pocket", Rect(0, 0, 80, 50), mirrored=True),
    )


class PrintPlanTests(unittest.TestCase):
    def test_selected_definition_order_drives_summary_and_mapping(self):
        def rectangle(width, height):
            corners = ((0, 0), (width, 0), (width, height), (0, height), (0, 0))
            return Path(tuple(Line(start, end) for start, end in zip(corners, corners[1:])))

        a = PatternPiece(PatternMetadata("A", "Pocket", "grain", 1, quantity=2), rectangle(80, 40))
        b = PatternPiece(
            PatternMetadata("B", "Pocket", "flesh", 1, mirrored=True), rectangle(60, 30)
        )
        plan = plan_pattern_export(("B", "A"), (a, b), PaperSize.A4)
        self.assertIs(plan.sheets[0], plan.calibration)
        self.assertEqual([page.page_number for page in plan.sheets], [1, 2, 3])
        self.assertEqual(
            [
                (
                    page.tile_id,
                    page.piece.piece_id,
                    page.piece.face,
                    page.piece.mirrored,
                    page.piece.quantity,
                )
                for page in plan.sheets
                if isinstance(page, TilePage)
            ],
            [("P1-R1-C1", "B", "flesh", True, 1), ("P2-R1-C1", "A", "grain", False, 2)],
        )
        self.assertIn("Cut 2", plan.tiles[1].label)
        for geometry, expected in zip(map_pattern_tiles(plan, (a, b)), (60, 80), strict=True):
            self.assertAlmostEqual(geometry.outline.segments[0].length, expected, delta=1e-9)
        for ids, pieces, message in (
            ((), (a, b), "at least one"),
            (("A", "C"), (a, b), "missing pattern piece 'C'"),
            (("A",), (a, a, b), "ambiguous pattern piece 'A'"),
        ):
            with (
                self.subTest(ids=ids, message=message),
                self.assertRaisesRegex(ValueError, message),
            ):
                plan_pattern_export(ids, pieces, PaperSize.A4)
        with self.assertRaisesRegex(ValueError, "P2-R1-C1.*stale print plan.*'A'"):
            map_pattern_tiles(plan, (replace(a, metadata=replace(a.metadata, quantity=3)), b))

    def test_replacement_retains_original_tile_clip_and_join_guides(self):
        plan = build_print_plan((PrintPiece("Body", Rect(0, 0, 300, 400)),), PaperSize.A4)
        page = plan.replacement_tile("P1-R2-C2")
        self.assertIs(page, plan.tiles[-1])
        self.assertEqual(page.label, "P1-R2-C2 | Page 5 | Body | Cut 1")
        self.assertEqual(page.tile.source_clip, Rect(168, 0, 300, 153))
        self.assertEqual(page.tile.translation, (-152, 120))
        top, left = page.joins
        self.assertEqual(top.neighbor_id, "P1-R1-C2")
        self.assertEqual(tuple(mark.center for mark in top.registration), ((13, 268), (197, 268)))
        self.assertEqual(left.neighbor_id, "P1-R2-C1")
        self.assertEqual(tuple(mark.center for mark in left.registration), ((21, 13), (21, 276)))
        with self.assertRaisesRegex(ValueError, "Unknown print tile ID: 'P1-R3-C1'"):
            plan.replacement_tile("P1-R3-C1")

    def assertRect(self, rect, expected):
        for value, reference in zip((rect.x_min, rect.y_min, rect.x_max, rect.y_max), expected):
            self.assertAlmostEqual(value, reference, delta=1e-9)

    def assertInside(self, point, bounds):
        x, y = point
        self.assertLessEqual(bounds.x_min, x)
        self.assertLessEqual(x, bounds.x_max)
        self.assertLessEqual(bounds.y_min, y)
        self.assertLessEqual(y, bounds.y_max)

    def test_multiple_pieces_keep_distinct_numbered_tiles_and_labels(self):
        plan = build_print_plan(example_pieces(), PaperSize.A4)
        self.assertEqual(plan.calibration.page_number, 1)
        self.assertEqual(
            [
                (
                    page.page_number,
                    page.tile_id,
                    page.piece.name,
                    page.piece.quantity,
                    page.piece.mirrored,
                )
                for page in plan.tiles
            ],
            [
                (2, "P1-R1-C1", "Body", 2, False),
                (3, "P1-R1-C2", "Body", 2, False),
                (4, "P1-R2-C1", "Body", 2, False),
                (5, "P1-R2-C2", "Body", 2, False),
                (6, "P2-R1-C1", "Pocket", 1, True),
            ],
        )
        self.assertIn("Body | Cut 2", plan.tiles[0].label)
        self.assertIn("Pocket (mirrored) | Cut 1", plan.tiles[-1].label)
        self.assertEqual(plan.tiles[-1].joins, ())

    def test_registration_matches_in_source_space_and_one_side_is_trimmed(self):
        plan = build_print_plan(example_pieces(), PaperSize.A4)
        first, right, below = plan.tiles[:3]
        for neighbor, axis, source_value, first_position, neighbor_position in (
            (right, 0, 173, 189, 21),
            (below, 1, 148, 21, 268),
        ):
            with self.subTest(neighbor=neighbor.tile_id):
                outgoing = next(
                    join for join in first.joins if join.neighbor_id == neighbor.tile_id
                )
                incoming = next(
                    join for join in neighbor.joins if join.neighbor_id == first.tile_id
                )
                for page, join, coordinate in (
                    (first, outgoing, first_position),
                    (neighbor, incoming, neighbor_position),
                ):
                    self.assertEqual(len(join.registration), 2)
                    for mark in join.registration:
                        self.assertAlmostEqual(mark.center[axis], coordinate, delta=1e-9)
                        self.assertAlmostEqual(
                            mark.center[axis] - page.tile.translation[axis],
                            source_value,
                            delta=1e-9,
                        )
                self.assertEqual(outgoing.trim_ticks, ())
                self.assertEqual(len(incoming.trim_ticks), 2)
                for tick in incoming.trim_ticks:
                    for point in tick:
                        self.assertAlmostEqual(point[axis], neighbor_position, delta=1e-9)

    def test_calibration_and_guide_placements_are_printable(self):
        for paper in (PaperSize.A4, PaperSize.LETTER):
            with self.subTest(paper=paper):
                plan = build_print_plan(example_pieces()[:1], paper)
                check = plan.calibration
                self.assertAlmostEqual(check.square.width, 100, delta=1e-9)
                self.assertAlmostEqual(check.square.height, 100, delta=1e-9)
                if paper is PaperSize.A4:
                    self.assertRect(check.square, (55, 179, 155, 279))
                self.assertIn("100 x 100 mm", check.size_label)
                self.assertIn("Actual Size", " ".join(check.instructions))
                self.assertIn("100%", " ".join(check.instructions))
                self.assertEqual(
                    {entry.layer for entry in check.legend},
                    {"cut", "stitch", "punch", "fold", "alignment"},
                )
                self.assertEqual(len({entry.style for entry in check.legend}), 5)
                for bounds in (check.square, check.label_box, check.notes_box):
                    self.assertInside((bounds.x_min, bounds.y_min), plan.printable)
                    self.assertInside((bounds.x_max, bounds.y_max), plan.printable)
                self.assertLessEqual(check.notes_box.y_max, check.square.y_min)
                self.assertGreaterEqual(check.label_box.y_min, check.square.y_max)
                for page in plan.tiles:
                    label = page.label_box
                    self.assertGreaterEqual(label.y_min, page.tile.page_clip.y_max)
                    self.assertInside((label.x_min, label.y_min), plan.printable)
                    self.assertInside((label.x_max, label.y_max), plan.printable)
                    for join in page.joins:
                        for mark in join.registration:
                            x, y = mark.center
                            size = mark.half_size
                            self.assertInside((x - size, y - size), plan.printable)
                            self.assertInside((x + size, y + size), plan.printable)
                            clip = page.tile.page_clip
                            self.assertTrue(
                                x + size <= clip.x_min
                                or x - size >= clip.x_max
                                or y + size <= clip.y_min
                                or y - size >= clip.y_max
                            )
                        for tick in join.trim_ticks:
                            for point in tick:
                                self.assertInside(point, plan.printable)

    def test_invalid_print_plan_inputs(self):
        bounds = Rect(0, 0, 10, 10)
        for name, quantity in (("", 1), (" ", 1), ("Pocket", 0), ("Pocket", 1.5)):
            with self.subTest(name=name, quantity=quantity), self.assertRaises(ValueError):
                build_print_plan((PrintPiece(name, bounds, quantity=quantity),), PaperSize.A4)
        with self.assertRaisesRegex(ValueError, "at least one"):
            build_print_plan((), PaperSize.A4)
        for margins in (Insets(left=60, right=60), Insets(top=80, bottom=80)):
            with self.subTest(margins=margins), self.assertRaisesRegex(ValueError, "calibration"):
                build_print_plan((PrintPiece("Pocket", bounds),), PaperSize.A4, margins=margins)
