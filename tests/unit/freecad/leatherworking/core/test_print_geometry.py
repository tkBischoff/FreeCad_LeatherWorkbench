import math
import unittest
from dataclasses import replace

from freecad.leatherworking.core.paths import Arc, Line, Path
from freecad.leatherworking.core.patterns import (
    AlignmentMark,
    FoldLine,
    GlueZone,
    PatternInstance,
    PatternMetadata,
    PatternPiece,
    StitchRow,
    pair_stitch_rows,
)
from freecad.leatherworking.core.print_geometry import map_pattern_tiles, map_tile_geometry
from freecad.leatherworking.core.print_plan import PrintPiece, build_print_plan
from freecad.leatherworking.core.tile_layout import PaperSize, Rect


def rectangle(x, y, width, height):
    a, b, c, d = (x, y), (x + width, y), (x + width, y + height), (x, y + height)
    return Path((Line(a, b), Line(b, c), Line(c, d), Line(d, a)))


def example_piece():
    return PatternPiece(
        PatternMetadata("body", "Body", face="grain", thickness=1, mirrored=True),
        rectangle(0, 0, 250, 80),
        cutouts=(Path((Arc((173, 40), 4, 0, math.tau),)),),
        stitch_rows=(
            StitchRow("stitch", Path((Arc((173, 50), 4, 0, -math.pi / 2),)), pitch=math.pi),
        ),
        folds=(FoldLine("fold", Line((170, 20), (176, 20))),),
        glue_zones=(GlueZone("glue", rectangle(170, 25, 4, 2), "flesh"),),
    )


class PrintGeometryTests(unittest.TestCase):
    def setUp(self):
        self.piece = example_piece()
        plan = build_print_plan((PrintPiece.from_pattern(self.piece),), PaperSize.A4)
        self.tiles = tuple(page.tile for page in plan.tiles)
        self.pages = tuple(map_tile_geometry(self.piece, tile) for tile in self.tiles)

    def assertCoordinates(self, actual, expected):
        for value, reference in zip(actual, expected, strict=True):
            self.assertAlmostEqual(value, reference, delta=1e-9)

    def test_print_bounds_follow_the_swept_arc_in_either_direction(self):
        for start, sweep in ((0, math.pi), (3 * math.pi, -math.pi)):
            with self.subTest(sweep=sweep):
                arc = Arc((0, 0), 10, start, sweep)
                piece = PatternPiece(
                    PatternMetadata("pocket", "Pocket", "grain", 1, quantity=2, mirrored=True),
                    Path((arc, Line(arc.end, arc.start))),
                )
                print_piece = PrintPiece.from_pattern(piece)
                bounds = print_piece.bounds
                self.assertCoordinates(
                    (bounds.x_min, bounds.y_min, bounds.x_max, bounds.y_max), (-10, 0, 10, 10)
                )
                (page,) = build_print_plan((print_piece,), PaperSize.A4).tiles
                self.assertEqual(
                    page.label, "P1-R1-C1 | Page 2 | Pocket (mirrored) | Face: grain | Cut 2"
                )
                mapped_arc = map_tile_geometry(piece, page.tile).outline.segments[0]
                self.assertIsInstance(mapped_arc, Arc)
                self.assertCoordinates(mapped_arc.center, (26, 263))
                dx, dy = page.tile.translation
                expected_x = 10 if sweep > 0 else -10
                self.assertCoordinates(
                    (mapped_arc.start[0] - dx, mapped_arc.start[1] - dy), (expected_x, 0)
                )

    def test_print_bounds_include_all_printable_layers(self):
        piece = PatternPiece(
            self.piece.metadata,
            rectangle(0, 0, 20, 10),
            cutouts=(Path((Arc((10, 0), 2, 0, -math.tau),)),),
            stitch_rows=(StitchRow("row", Path((Line((19, 4), (23, 4)),)), pitch=2),),
            folds=(FoldLine("fold", Line((0, 0), (-1, 5))),),
            glue_zones=(GlueZone("zone", rectangle(2, 9, 4, 4), "flesh"),),
        )
        self.assertEqual(PrintPiece.from_pattern(piece).bounds, Rect(-1, -2, 23, 13))

    def test_degenerate_print_bounds_name_the_piece(self):
        piece = PatternPiece(self.piece.metadata, Path((Line((0, 0), (20, 0)),)))
        with self.assertRaisesRegex(ValueError, "Body:.*positive width and height"):
            PrintPiece.from_pattern(piece)

    def test_geometry_is_translated_at_one_to_one_and_clip_is_separate(self):
        first, second = self.pages
        self.assertEqual(first.clip, Rect(16, 193, 194, 273))
        self.assertEqual(second.clip, Rect(16, 193, 98, 273))
        for page, start in ((first, (16, 193)), (second, (-152, 193))):
            bottom, right, *_ = page.outline.segments
            self.assertCoordinates(bottom.start, start)
            self.assertAlmostEqual(bottom.length, 250, delta=1e-9)
            self.assertAlmostEqual(right.length, 80, delta=1e-9)

    def test_curves_and_punches_match_in_the_shared_overlap(self):
        diagonal = math.sqrt(8)
        punches = ((177, 50), (173 + diagonal, 50 - diagonal), (173, 46))
        for page, tx, cutout_center, stitch_center in (
            (self.pages[0], 16, (189, 233), (189, 243)),
            (self.pages[1], -152, (21, 233), (21, 243)),
        ):
            (cutout,) = page.cutouts[0].segments
            (row,) = page.stitch_rows
            (stitch,) = row.path.segments
            for segment, center, sweep in (
                (cutout, cutout_center, math.tau),
                (stitch, stitch_center, -math.pi / 2),
            ):
                self.assertIsInstance(segment, Arc)
                self.assertCoordinates(segment.center, center)
                self.assertEqual(
                    (segment.radius, segment.start_angle, segment.sweep), (4, 0, sweep)
                )
            self.assertEqual(row.mark_id, "stitch")
            for (x, y), source in zip(row.punches, punches, strict=True):
                self.assertCoordinates((x - tx, y - 193), source)
                self.assertTrue(page.clip.x_min <= x <= page.clip.x_max)

    def test_fold_and_glue_preserve_mark_identity_and_face(self):
        first = self.pages[0]
        (fold,) = first.folds
        (glue,) = first.glue_zones
        self.assertEqual(fold.mark_id, "fold")
        self.assertCoordinates(fold.line.start, (186, 213))
        self.assertCoordinates(fold.line.end, (192, 213))
        self.assertEqual((glue.mark_id, glue.face), ("glue", "flesh"))
        self.assertCoordinates(glue.region.segments[0].start, (186, 218))
        self.assertCoordinates(self.piece.folds[0].line.start, (170, 20))
        self.assertCoordinates(self.piece.glue_zones[0].region.segments[0].start, (170, 25))

    def test_optional_glue_only_changes_adhesive_instructions(self):
        (source_zone,) = self.piece.glue_zones
        for tile, source_page, x in zip(self.tiles, self.pages, (186, 18), strict=True):
            enabled = map_tile_geometry(self.piece, tile, include_glue=True)
            disabled = map_tile_geometry(self.piece, tile, include_glue=False)
            self.assertEqual(enabled, source_page)
            (zone,) = enabled.glue_zones
            self.assertEqual(
                (zone.mark_id, zone.face, enabled.glue_label), ("glue", "flesh", "GLUE")
            )
            self.assertCoordinates(zone.region.segments[0].start, (x, 218))
            self.assertIsNone(disabled.glue_label)
            self.assertEqual(disabled, replace(enabled, glue_zones=()))
        self.assertIs(self.piece.glue_zones[0], source_zone)
        self.assertCoordinates(source_zone.region.segments[0].start, (170, 25))

    def test_alignment_cross_keeps_its_identity_across_tiles(self):
        marked = replace(self.piece, alignment_marks=(AlignmentMark("datum", (173, 40)),))
        plan = build_print_plan((PrintPiece.from_pattern(marked),), PaperSize.A4)
        original = build_print_plan((PrintPiece.from_pattern(self.piece),), PaperSize.A4)
        self.assertEqual(plan, original)
        for tile, source_page, x in zip(self.tiles, self.pages, (189, 21), strict=True):
            page = map_tile_geometry(marked, tile)
            (mark,) = page.alignment_marks
            self.assertEqual((mark.mark_id, mark.half_size), ("datum", 1))
            self.assertCoordinates(mark.center, (x, 233))
            self.assertEqual(replace(page, alignment_marks=()), source_page)

    def test_print_bounds_include_both_arms_of_alignment_cross(self):
        piece = PatternPiece(
            self.piece.metadata,
            rectangle(0, 0, 20, 10),
            alignment_marks=(AlignmentMark("corner", (20, 10), half_size=2),),
        )
        self.assertEqual(PrintPiece.from_pattern(piece).bounds, Rect(0, 0, 22, 12))

    def test_alignment_cross_requires_unique_id_and_finite_geometry(self):
        with self.assertRaisesRegex(ValueError, "duplicate mark_id 'fold'"):
            replace(self.piece, alignment_marks=(AlignmentMark("fold", (173, 40)),))
        for center, size in (((math.nan, 40), 1), ((173, 40), 0), ((173, 40), math.inf)):
            with (
                self.subTest(center=center, size=size),
                self.assertRaisesRegex(ValueError, "datum"),
            ):
                AlignmentMark("datum", center, half_size=size)

    def test_round_cut_holes_replace_dots_but_keep_row_centres(self):
        dots = StitchRow("edge", Path((Line((2, 0), (6, 0)),)), pitch=4)
        holes = replace(dots, hole_diameter=1.5)
        piece = PatternPiece(self.piece.metadata, rectangle(0, 0, 20, 10), stitch_rows=(dots,))
        cut_piece = replace(piece, stitch_rows=(holes,))
        for definition in (piece, cut_piece):
            printed = PrintPiece.from_pattern(definition)
            (page,) = build_print_plan((printed,), PaperSize.A4).tiles
            geometry = map_tile_geometry(definition, page.tile)
            (row,) = geometry.stitch_rows
            self.assertEqual(row.path.length, 4)
            dx, dy = page.tile.translation
            expected = ((2, 0), (6, 0))
            if definition is piece:
                self.assertEqual(geometry.cutouts, ())
                self.assertEqual(tuple((x - dx, y - dy) for x, y in row.punches), expected)
            else:
                self.assertEqual(row.punches, ())
                self.assertEqual(printed.bounds, Rect(0, -0.75, 20, 10))
                for cutout, center in zip(geometry.cutouts, expected, strict=True):
                    (circle,) = cutout.segments
                    self.assertIsInstance(circle, Arc)
                    self.assertEqual((circle.radius, circle.sweep), (0.75, math.tau))
                    self.assertCoordinates((circle.center[0] - dx, circle.center[1] - dy), center)
        self.assertEqual(
            pair_stitch_rows(dots, holes, reverse_second=False, tolerance=0),
            (((2, 0), (2, 0)), ((6, 0), (6, 0))),
        )
        for diameter in (0, -1, math.inf, math.nan):
            with (
                self.subTest(diameter=diameter),
                self.assertRaisesRegex(ValueError, "edge.*diameter"),
            ):
                replace(dots, hole_diameter=diameter)

    def test_equal_display_names_and_bounds_do_not_mix_tile_geometry(self):
        first = PatternPiece(
            PatternMetadata("A", "Pocket", "grain", 1, quantity=2),
            rectangle(0, 0, 20, 10),
            cutouts=(Path((Arc((5, 5), 1, 0, math.tau),)),),
        )
        second = replace(
            first,
            metadata=replace(first.metadata, piece_id="B"),
            cutouts=(Path((Arc((15, 5), 1, 0, math.tau),)),),
        )
        instances = tuple(PatternInstance(f"preview-{index}", "A") for index in range(3))
        selections = PrintPiece.from_pattern(second), PrintPiece.from_pattern(first)
        plan = build_print_plan(selections, PaperSize.A4)
        self.assertEqual(
            [(page.tile_id, page.piece.piece_id) for page in plan.tiles],
            [("P1-R1-C1", "B"), ("P2-R1-C1", instances[0].piece_id)],
        )
        self.assertEqual(plan.tiles[1].label, "P2-R1-C1 | Page 3 | Pocket | Face: grain | Cut 2")
        mapped = map_pattern_tiles(plan, (first, second))
        for geometry, expected in zip(mapped, ((31, 268), (21, 268)), strict=True):
            (cutout,) = geometry.cutouts
            (circle,) = cutout.segments
            self.assertIsInstance(circle, Arc)
            self.assertCoordinates(circle.center, expected)
        with self.assertRaisesRegex(ValueError, "missing pattern piece 'B'"):
            map_pattern_tiles(plan, (first,))
        with self.assertRaisesRegex(ValueError, "ambiguous pattern piece 'B'"):
            map_pattern_tiles(plan, (first, second, second))
        with self.assertRaisesRegex(ValueError, "Duplicate print selection: 'B'"):
            build_print_plan((selections[0], selections[0]), PaperSize.A4)

    def test_pattern_edits_require_rebuilding_the_print_plan(self):
        piece = PatternPiece(
            PatternMetadata("pocket", "Pocket", "grain", 1), rectangle(0, 0, 20, 10)
        )
        plan = build_print_plan((PrintPiece.from_pattern(piece),), PaperSize.A4)
        resized = replace(piece, outline=rectangle(0, 0, 30, 10))
        relabeled = replace(piece, metadata=replace(piece.metadata, quantity=2))
        cutout = Path((Arc((10, 5), 1, 0, math.tau),))
        for edited in (resized, relabeled, replace(piece, cutouts=(cutout,))):
            with (
                self.subTest(edited=edited),
                self.assertRaisesRegex(ValueError, "P1-R1-C1:.*stale.*pocket"),
            ):
                map_pattern_tiles(plan, (edited,))

        self.assertEqual(
            map_pattern_tiles(plan, (replace(piece),)), map_pattern_tiles(plan, (piece,))
        )
        updated = replace(resized, metadata=relabeled.metadata)
        rebuilt = build_print_plan((PrintPiece.from_pattern(updated),), PaperSize.A4)
        (geometry,) = map_pattern_tiles(rebuilt, (updated,))
        self.assertAlmostEqual(geometry.outline.segments[0].length, 30, delta=1e-9)
        self.assertIn("Cut 2", rebuilt.tiles[0].label)

    def test_reference_face_and_handedness_label_without_reflecting_geometry(self):
        a, b, c = (0, 0), (20, 0), (0, 10)
        outline = Path((Line(a, b), Line(b, c), Line(c, a)))
        for face, mirrored, name in (
            ("grain", False, "Pocket"),
            ("flesh", False, "Pocket"),
            ("grain", True, "Pocket (mirrored)"),
            ("flesh", True, "Pocket (mirrored)"),
        ):
            with self.subTest(face=face, mirrored=mirrored):
                piece = PatternPiece(
                    PatternMetadata("pocket", "Pocket", face, 1, mirrored=mirrored),
                    outline,
                    alignment_marks=(AlignmentMark("datum", (2, 7)),),
                )
                plan = build_print_plan((PrintPiece.from_pattern(piece),), PaperSize.A4)
                (page,) = plan.tiles
                self.assertEqual(page.label, f"P1-R1-C1 | Page 2 | {name} | Face: {face} | Cut 1")
                (geometry,) = map_pattern_tiles(plan, (piece,))
                (mark,) = geometry.alignment_marks
                self.assertCoordinates(mark.center, (18, 270))
                for segment, expected in zip(
                    geometry.outline.segments, ((16, 263), (36, 263), (16, 273)), strict=True
                ):
                    self.assertCoordinates(segment.start, expected)
        layout_only = build_print_plan((PrintPiece("Pocket", Rect(0, 0, 20, 10)),), PaperSize.A4)
        self.assertNotIn("Face:", layout_only.tiles[0].label)

    def test_explicit_punches_pair_in_reverse_but_print_in_source_order(self):
        first = StitchRow(
            "rightward", Path((Line((170, 40), (176, 40)),)), explicit_distances=(0, 1, 4, 6)
        )
        second = StitchRow(
            "leftward", Path((Line((176, 40), (170, 40)),)), explicit_distances=(0, 2, 5, 6)
        )
        expected = ((170, 40), (171, 40), (174, 40), (176, 40))
        with self.assertRaisesRegex(ValueError, "rightward and leftward: stitch 2"):
            pair_stitch_rows(first, second, reverse_second=False, tolerance=1e-9)
        pairs = pair_stitch_rows(first, second, reverse_second=True, tolerance=1e-9)
        for (a, b), reference in zip(pairs, expected, strict=True):
            self.assertCoordinates(a, reference)
            self.assertCoordinates(b, reference)

        piece = replace(self.piece, stitch_rows=(first, second))
        for tile in self.tiles:
            dx, dy = tile.translation
            page = map_tile_geometry(piece, tile)
            self.assertEqual(
                tuple(row.mark_id for row in page.stitch_rows), ("rightward", "leftward")
            )
            for row, references in zip(page.stitch_rows, (expected, expected[::-1]), strict=True):
                for (x, y), reference in zip(row.punches, references, strict=True):
                    self.assertCoordinates((x - dx, y - dy), reference)
