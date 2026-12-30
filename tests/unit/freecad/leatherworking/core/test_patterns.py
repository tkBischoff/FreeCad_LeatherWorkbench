import math
import unittest
from dataclasses import asdict, replace

from freecad.leatherworking.core.glue_joints import (
    GlueJoint,
    bind_glue_joint,
    resolve_glue_joint,
    summarize_adhesive_coverage,
)
from freecad.leatherworking.core.paths import Line, Path
from freecad.leatherworking.core.patterns import (
    AlignmentMark,
    FoldLine,
    GlueZone,
    PatternInstance,
    PatternMetadata,
    PatternPiece,
    SeamPath,
    StitchRow,
    pair_stitch_rows,
    preview_pattern_mark,
    select_loop_punches,
    select_row_punches,
)
from freecad.leatherworking.core.print_geometry import map_tile_geometry
from freecad.leatherworking.core.print_plan import PrintPiece, build_print_plan
from freecad.leatherworking.core.seam_references import (
    SavedPathSpan,
    SavedSeamSpan,
    SeamPathReference,
    SeamPick,
    SeamProposal,
    SeamReferenceError,
    SeamRowReference,
    pair_saved_path_spans,
    pair_saved_row_punches,
    pair_saved_seam,
    preview_seam,
    resolve_seam_rows,
)
from freecad.leatherworking.core.tile_layout import PaperSize


def rectangle(x, y, width, height):
    corners = ((x, y), (x + width, y), (x + width, y + height), (x, y + height))
    return Path(tuple(Line(start, end) for start, end in zip(corners, corners[1:] + corners[:1])))


class PatternTests(unittest.TestCase):
    def test_glue_binding_preserves_selected_lining_and_revalidates_its_links(self):
        outline = rectangle(0, 0, 10, 10)
        adhesive = GlueZone("adhesive", rectangle(1, 1, 8, 8), "flesh")
        patch = GlueZone("patch", rectangle(2, 2, 6, 6), "grain")
        shell = PatternPiece(
            PatternMetadata("shell", "Shell", "grain", 2), outline, glue_zones=(adhesive,)
        )
        lining = PatternPiece(
            PatternMetadata("lining", "Lining", "grain", 1), outline, glue_zones=(patch,)
        )
        source = PatternInstance("outer", "shell")
        a = PatternInstance("lining-A", "lining")
        b = PatternInstance("lining-B", "lining")
        whole = GlueJoint("liner-bond", "adhesive", "flesh", "grain")
        zoned = replace(whole, target_zone_id="patch")

        result = bind_glue_joint(whole, source, b, (source, a, b), (shell, lining))
        self.assertEqual((result.source, result.target), (source, b))
        self.assertIs(result.mate.source_zone, adhesive)
        self.assertIsNone(result.mate.target_zone)
        result = bind_glue_joint(zoned, source, b, (source, a, b), (shell, lining))
        self.assertIs(result.mate.target_zone, patch)
        for instances, pieces, joint, message in (
            ((source, a), (shell, lining), whole, "target.*missing instance 'lining-B'"),
            (
                (source, a, replace(b, piece_id="shell")),
                (shell, lining),
                whole,
                "target.*'lining-B'.*'lining'.*'shell'",
            ),
            (
                (source, a, b),
                (shell, replace(lining, glue_zones=())),
                zoned,
                "piece 'lining'.*zone 'patch'.*missing",
            ),
        ):
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(ValueError, f"liner-bond.*{message}"),
            ):
                bind_glue_joint(joint, source, b, instances, pieces)

    def test_glue_binding_requires_distinct_instance_ids_not_distinct_definitions(self):
        outline = rectangle(0, 0, 10, 10)
        zone = GlueZone("adhesive", rectangle(1, 1, 8, 8), "flesh")
        shell = PatternPiece(
            PatternMetadata("shell", "Shell", "grain", 2), outline, glue_zones=(zone,)
        )
        first = PatternInstance("outer", "shell")
        second = PatternInstance("inner", "shell")
        joint = GlueJoint("liner-bond", "adhesive", "flesh", "grain")

        with self.assertRaisesRegex(ValueError, "liner-bond, target.*'outer'.*source"):
            bind_glue_joint(joint, first, replace(first), (first, second), (shell,))
        bound = bind_glue_joint(joint, first, second, (first, second), (shell,))
        self.assertEqual((bound.source, bound.target), (first, second))

    def test_row_edit_previews_punches_without_touching_original_or_sibling(self):
        outline = rectangle(0, 0, 12, 6)
        path = Path((Line((0, 1), (12, 1)),))
        sibling = StitchRow("sibling", path, pitch=6)
        row = StitchRow("edge", path, pitch=4)
        original = PatternPiece(
            PatternMetadata("pocket", "Pocket", "grain", 1),
            outline,
            stitch_rows=(sibling, row),
        )
        candidate = preview_pattern_mark(original, "edit", replace(row, pitch=3))
        self.assertIs(candidate.outline, outline)
        self.assertIs(candidate.stitch_rows[0], sibling)
        self.assertEqual(candidate.stitch_rows[1].mark_id, "edge")
        for piece, distances in ((candidate, (0, 3, 6, 9, 12)), (original, (0, 4, 8, 12))):
            for actual, expected in zip(piece.stitch_rows[1].distances(), distances, strict=True):
                self.assertAlmostEqual(actual, expected, delta=1e-9)

    def test_mark_preview_routes_added_and_edited_marks_by_kind_and_id(self):
        outline = rectangle(0, 0, 12, 6)
        piece = PatternPiece(PatternMetadata("pocket", "Pocket", "grain", 1), outline)
        fold = FoldLine("fold", Line((0, 3), (12, 3)))
        cross = AlignmentMark("cross", (3, 3))
        glue = GlueZone("glue", rectangle(1, 1, 4, 3), "grain")
        for mark in (fold, cross, glue):
            piece = preview_pattern_mark(piece, "add", mark)
        edited_fold = replace(fold, line=Line((0, 4), (12, 4)))
        edited_cross = replace(cross, center=(4, 3))
        edited_glue = replace(glue, face="flesh")
        candidate = piece
        for edit in (edited_fold, edited_cross, edited_glue):
            candidate = preview_pattern_mark(candidate, "edit", edit)
        self.assertEqual(
            (piece.folds, piece.alignment_marks, piece.glue_zones), ((fold,), (cross,), (glue,))
        )
        self.assertEqual(
            (candidate.folds, candidate.alignment_marks, candidate.glue_zones),
            ((edited_fold,), (edited_cross,), (edited_glue,)),
        )
        with self.assertRaisesRegex(ValueError, "pocket.*duplicate mark_id 'fold'"):
            preview_pattern_mark(piece, "add", replace(cross, mark_id="fold"))
        with self.assertRaisesRegex(ValueError, "pocket.*'fold'.*no existing AlignmentMark"):
            preview_pattern_mark(piece, "edit", replace(cross, mark_id="fold"))
        with self.assertRaisesRegex(ValueError, "pocket.*'glue'.*no existing GlueZone"):
            preview_pattern_mark(replace(piece, glue_zones=()), "edit", edited_glue)

    def test_piece_keeps_manufacturing_data_separate_from_instances(self):
        outline = rectangle(0, 0, 8, 6)
        cutout = rectangle(2, 2, 2, 1)
        stitch_path = Path((Line((1, 1), (7, 1)),))
        row = StitchRow("stitch", stitch_path, pitch=2, start_inset=1, end_inset=1)
        fold = FoldLine("fold", Line((0, 4), (8, 4)))
        region = rectangle(1, 1, 1, 4)
        glue = GlueZone("glue", region, face="flesh")
        metadata = PatternMetadata("pocket", "Wallet pocket", face="grain", thickness=1.5)
        piece = PatternPiece(metadata, outline, (cutout,), (row,), (fold,), (glue,))

        self.assertIs(piece.outline, outline)
        self.assertEqual(piece.cutouts, (cutout,))
        self.assertIs(piece.stitch_rows[0].path, stitch_path)
        self.assertEqual(tuple(piece.stitch_rows[0].points()), ((2, 1), (4, 1), (6, 1)))
        self.assertEqual(piece.folds, (fold,))
        self.assertIs(piece.glue_zones[0].region, region)
        self.assertEqual(piece.glue_zones[0].face, "flesh")
        self.assertEqual(piece.metadata.face, "grain")

        first = PatternInstance("front", piece.metadata.piece_id)
        second = PatternInstance("back", piece.metadata.piece_id)
        self.assertNotEqual(first.instance_id, second.instance_id)
        self.assertEqual(first.piece_id, second.piece_id)

    def test_metadata_round_trip_preserves_face_and_handedness(self):
        data = {
            "piece_id": "pocket",
            "name": "Wallet pocket",
            "face": "grain",
            "mirrored": True,
            "quantity": 2,
            "thickness": 1.5,
        }
        metadata = PatternMetadata(
            "pocket", "Wallet pocket", face="grain", thickness=1.5, quantity=2, mirrored=True
        )
        self.assertEqual(asdict(metadata), data)
        self.assertEqual(PatternMetadata(**asdict(metadata)), metadata)

    def test_mark_ids_are_unique_within_one_piece(self):
        outline = rectangle(0, 0, 8, 6)
        line = Line((1, 1), (7, 1))
        metadata = PatternMetadata("pocket", "Wallet pocket", face="grain", thickness=1.5)
        row = StitchRow("shared", Path((line,)), pitch=2)
        fold = FoldLine("shared", line)
        with self.assertRaisesRegex(ValueError, "pocket.*shared"):
            PatternPiece(metadata, outline, stitch_rows=(row,), folds=(fold,))

        front = PatternPiece(metadata, outline, stitch_rows=(row,))
        back = PatternPiece(replace(metadata, piece_id="back"), outline, folds=(fold,))
        self.assertEqual(front.stitch_rows[0].mark_id, back.folds[0].mark_id)

    def test_invalid_metadata_and_mark_inputs(self):
        metadata = PatternMetadata("pocket", "Wallet pocket", face="grain", thickness=1.5)
        for field, value in (
            ("piece_id", ""),
            ("name", " "),
            ("face", "top"),
            ("mirrored", 1),
            ("quantity", 0),
            ("quantity", 1.5),
            ("quantity", True),
            ("thickness", 0),
            ("thickness", -1),
            ("thickness", math.inf),
            ("thickness", math.nan),
        ):
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, field):
                replace(metadata, **{field: value})

        line = Line((1, 1), (7, 1))
        path = Path((line,))
        with self.assertRaisesRegex(ValueError, "mark_id"):
            FoldLine(" ", line)
        with self.assertRaisesRegex(ValueError, "face"):
            GlueZone("glue", rectangle(0, 0, 2, 1), face="top")
        with self.assertRaisesRegex(ValueError, "instance_id"):
            PatternInstance("", "pocket")
        with self.assertRaisesRegex(ValueError, "piece_id"):
            PatternInstance("front", " ")
        with self.assertRaisesRegex(ValueError, "pitch"):
            StitchRow("stitch", path, pitch=0)
        with self.assertRaisesRegex(ValueError, "insets"):
            StitchRow("stitch", path, pitch=2, start_inset=4, end_inset=3)

    def test_explicit_distances_reject_invalid_or_mixed_settings(self):
        path = Path((Line((0, 0), (6, 0)),))
        for distances in ((), (0, 1, 1), (0, 2, 1), (-1, 0), (0, 7), (0, math.nan), (0, math.inf)):
            with self.subTest(distances=distances), self.assertRaisesRegex(ValueError, "edge"):
                StitchRow("edge", path, explicit_distances=distances)
        for settings in ({"pitch": 2}, {"start_inset": 1}, {"end_inset": 1}):
            with self.subTest(settings=settings), self.assertRaisesRegex(ValueError, "edge"):
                StitchRow("edge", path, explicit_distances=(0, 6), **settings)

    def test_pitch_and_explicit_rows_pair_without_filling_the_remainder(self):
        path = Path((Line((0, 0), (6, 0)),))
        pitch_row = StitchRow("fixed-pitch", path, pitch=2.5)
        explicit_row = StitchRow("authored", path, explicit_distances=(0, 2.5, 5))
        points = ((0, 0), (2.5, 0), (5, 0))
        self.assertEqual(tuple(pitch_row.points()), points)
        self.assertEqual(
            pair_stitch_rows(pitch_row, explicit_row, reverse_second=False, tolerance=1e-9),
            tuple((point, point) for point in points),
        )

    def test_loop_pitch_does_not_duplicate_the_datum_in_print(self):
        square = rectangle(0, 0, 10, 10)
        for pitch, distances, gap in (
            (5, tuple(range(0, 40, 5)), 5),
            (6, tuple(range(0, 40, 6)), 4),
        ):
            with self.subTest(pitch=pitch):
                row = StitchRow("loop", square, pitch=pitch, loop_datum=0)
                self.assertEqual(tuple(row.distances()), distances)
                self.assertEqual(row.closing_gap, gap)
                self.assertEqual(tuple(row.points()).count((0, 0)), 1)
                piece = PatternPiece(
                    PatternMetadata("square", "Square", "grain", 1), square, stitch_rows=(row,)
                )
                (page,) = build_print_plan((PrintPiece.from_pattern(piece),), PaperSize.A4).tiles
                (mapped,) = map_tile_geometry(piece, page.tile).stitch_rows
                self.assertEqual(len(mapped.punches), len(distances))
                self.assertEqual(mapped.punches.count((16, 263)), 1)

    def test_decimal_loop_pitch_omits_the_nominal_return_punch(self):
        square = rectangle(0, 0, 30.75, 30.75)
        row = StitchRow("loop", square, pitch=4.1, loop_datum=0)
        self.assertEqual(len(tuple(row.points())), 30)
        self.assertAlmostEqual(row.closing_gap, 4.1, delta=1e-9)
        piece = PatternPiece(
            PatternMetadata("square", "Square", "grain", 1), square, stitch_rows=(row,)
        )
        (page,) = build_print_plan((PrintPiece.from_pattern(piece),), PaperSize.A4).tiles
        (mapped,) = map_tile_geometry(piece, page.tile).stitch_rows
        self.assertEqual(len(mapped.punches), 30)
        self.assertEqual(mapped.punches.count((16, 242.25)), 1)

    def test_loop_can_wrap_a_nonzero_datum(self):
        square = rectangle(0, 0, 10, 10)
        row = StitchRow("loop", square, pitch=6, loop_datum=35)
        self.assertEqual(tuple(row.distances()), (35, 1, 7, 13, 19, 25, 31))
        self.assertEqual(
            tuple(row.points()), ((0, 5), (1, 0), (7, 0), (10, 3), (10, 9), (5, 10), (0, 9))
        )
        self.assertEqual(row.closing_gap, 4)
        sparse = replace(row, pitch=45)
        self.assertEqual(tuple(sparse.distances()), (35,))
        self.assertEqual(sparse.closing_gap, 40)

    def test_loop_requires_closed_path_and_exclusive_settings(self):
        square = rectangle(0, 0, 10, 10)
        with self.assertRaisesRegex(ValueError, "closed path"):
            StitchRow("loop", Path((Line((0, 0), (10, 0)),)), pitch=5, loop_datum=0)
        for settings in ({"loop_datum": 40}, {"start_inset": 1}, {"explicit_distances": (0, 5)}):
            with self.subTest(settings=settings), self.assertRaisesRegex(ValueError, "loop"):
                StitchRow("loop", square, **({"pitch": 5, "loop_datum": 0} | settings))
        open_policy = StitchRow("open-policy", square, pitch=5)
        self.assertEqual(tuple(open_policy.distances()), tuple(range(0, 41, 5)))
        self.assertIsNone(open_policy.closing_gap)
        loop = replace(open_policy, loop_datum=0)
        with self.assertRaisesRegex(ValueError, "whole-row seam pairing"):
            pair_stitch_rows(open_policy, loop, reverse_second=False, tolerance=0)

    def test_selecting_adjacent_punch_spans_preserves_row_punch_identity(self):
        row = StitchRow("edge", Path((Line((0, 0), (12, 0)),)), explicit_distances=(0, 2, 5, 9, 12))
        first = select_row_punches(row, start=2, end=9)
        second = select_row_punches(row, start=12, end=9)
        for punches, distances, numbers in (
            (first, (2, 5, 9), (2, 3, 4)),
            (second, (12, 9), (5, 4)),
        ):
            self.assertEqual(tuple(punch.distance for punch in punches), distances)
            self.assertEqual(tuple(punch.number for punch in punches), numbers)
        self.assertEqual(first[-1], second[-1])
        self.assertEqual((first[-1].row_id, first[-1].point), ("edge", (9, 0)))

        piece = PatternPiece(
            PatternMetadata("piece", "Piece", "grain", 1),
            rectangle(0, 0, 12, 6),
            stitch_rows=(row,),
        )
        (page,) = build_print_plan((PrintPiece.from_pattern(piece),), PaperSize.A4).tiles
        (mapped,) = map_tile_geometry(piece, page.tile).stitch_rows
        self.assertEqual(mapped.punches, ((16, 267), (18, 267), (21, 267), (25, 267), (28, 267)))
        with self.assertRaisesRegex(ValueError, "edge.*8 mm.*not an existing punch"):
            select_row_punches(row, start=12, end=8)
        with self.assertRaisesRegex(ValueError, "edge.*distinct punches"):
            select_row_punches(row, start=9, end=9)

    def test_closed_punch_spans_follow_explicit_direction_and_keep_original_numbers(self):
        square = rectangle(0, 0, 10, 10)
        row = StitchRow("loop", square, pitch=5, loop_datum=0)
        forward = select_loop_punches(row, start=35, end=10, direction="positive")
        backward = select_loop_punches(row, start=35, end=10, direction="negative")
        for span, length, distances, numbers in (
            (forward, 15, (35, 0, 5, 10), (8, 1, 2, 3)),
            (backward, 25, (35, 30, 25, 20, 15, 10), (8, 7, 6, 5, 4, 3)),
        ):
            self.assertEqual(span.length, length)
            self.assertEqual(tuple(punch.distance for punch in span.punches), distances)
            self.assertEqual(tuple(punch.number for punch in span.punches), numbers)
            self.assertTrue(all(punch.row_id == "loop" for punch in span.punches))

        authored = StitchRow("authored", square, explicit_distances=tuple(range(0, 41, 5)))
        route = select_loop_punches(authored, start=35, end=10, direction="positive")
        self.assertEqual(tuple(punch.number for punch in route.punches), (8, 1, 2, 3))
        self.assertEqual(tuple(authored.distances()), tuple(range(0, 41, 5)))

    def test_closed_punch_selection_rejects_open_and_unpunched_spans(self):
        open_row = StitchRow("open", Path((Line((0, 0), (40, 0)),)), pitch=5)
        with self.assertRaisesRegex(ValueError, "open.*closed path"):
            select_loop_punches(open_row, start=35, end=10, direction="positive")
        row = StitchRow("loop", rectangle(0, 0, 10, 10), pitch=5, loop_datum=0)
        with self.assertRaisesRegex(ValueError, "loop.*8 mm.*not an existing punch"):
            select_loop_punches(row, start=35, end=8, direction="negative")
        with self.assertRaisesRegex(ValueError, "loop.*distinct punches"):
            select_loop_punches(row, start=35, end=35, direction="positive")


class GlueJointTests(unittest.TestCase):
    def test_glue_resolves_the_selected_face_or_zone_without_stitches(self):
        source_zone = GlueZone("adhesive", rectangle(1, 1, 2, 2), "flesh")
        target_zone = GlueZone("patch", rectangle(2, 1, 2, 2), "grain")
        source = PatternPiece(
            PatternMetadata("shell", "Shell", "grain", 2),
            rectangle(0, 0, 8, 6),
            glue_zones=(source_zone,),
        )
        target = PatternPiece(
            PatternMetadata("lining", "Lining", "grain", 1),
            rectangle(0, 0, 8, 6),
            glue_zones=(target_zone,),
        )
        whole = GlueJoint("bond", "adhesive", "flesh", "grain")
        resolved = resolve_glue_joint(whole, source, target)
        self.assertIs(resolved.source_zone, source_zone)
        self.assertIsNone(resolved.target_zone)
        self.assertEqual(resolved.joint.target_face, "grain")

        named = replace(whole, target_zone_id="patch")
        self.assertIs(resolve_glue_joint(named, source, target).target_zone, target_zone)
        with self.assertRaisesRegex(ValueError, "bond.*lining.*patch.*missing"):
            resolve_glue_joint(named, source, replace(target, glue_zones=()))
        with self.assertRaisesRegex(ValueError, "bond.*patch.*grain, not flesh"):
            resolve_glue_joint(replace(named, target_face="flesh"), source, target)

    def test_adhesive_coverage_keeps_inclusive_allowance_and_missing_measurements(self):
        for allowance, warns in ((15, False), (14, True)):
            report = summarize_adhesive_coverage(200, 185, allowable_uncovered_area=allowance)
            assert report is not None
            self.assertAlmostEqual(report.uncovered_area, 15, delta=1e-9)
            self.assertAlmostEqual(report.coverage_percent, 92.5, delta=1e-9)
            self.assertEqual(report.exceeds_allowance, warns)
        for zone, covered in ((None, 185), (200, None), (None, None)):
            self.assertIsNone(
                summarize_adhesive_coverage(zone, covered, allowable_uncovered_area=15)
            )
        report = summarize_adhesive_coverage(200, 0, allowable_uncovered_area=15)
        assert report is not None
        self.assertEqual(
            (report.uncovered_area, report.coverage_percent, report.exceeds_allowance),
            (200, 0, True),
        )

    def test_adhesive_coverage_rejects_invalid_host_measurements(self):
        for zone, covered, allowance, field in (
            (0, 0, 0, "zone area"),
            (math.inf, 0, 0, "zone area"),
            (10, -1, 0, "Covered"),
            (10, 11, 0, "exceed"),
            (10, 0, -1, "Allowable"),
            (10, 0, math.nan, "Allowable"),
        ):
            with self.subTest(zone=zone, covered=covered, allowance=allowance):
                with self.assertRaisesRegex(ValueError, field):
                    summarize_adhesive_coverage(zone, covered, allowable_uncovered_area=allowance)


class SeamReferenceTests(unittest.TestCase):
    def setUp(self):
        outline = rectangle(0, 0, 8, 6)
        row = StitchRow("edge", Path((Line((1, 1), (7, 1)),)), pitch=2)
        self.pocket = PatternPiece(
            PatternMetadata("pocket", "Pocket", "grain", 1.5), outline, stitch_rows=(row,)
        )
        self.back = PatternPiece(
            PatternMetadata("back", "Backing", "grain", 1.5),
            outline,
            stitch_rows=(replace(row, pitch=3),),
        )
        self.front = PatternInstance("front", "pocket")
        self.rear = PatternInstance("rear", "back")
        self.first = SeamRowReference("front", "pocket", "edge")
        self.second = SeamRowReference("rear", "back", "edge")

    def resolve(self, instances, pieces):
        return resolve_seam_rows("pocket-seam", self.first, self.second, instances, pieces)

    def test_removed_row_does_not_bind_to_identical_geometry_or_block_print(self):
        instances = (self.front, self.rear)
        first, second = self.resolve(instances, (self.back, self.pocket))
        self.assertIs(first, self.pocket.stitch_rows[0])
        self.assertIs(second, self.back.stitch_rows[0])

        spare = replace(first, mark_id="spare")
        pieces = (replace(self.pocket, stitch_rows=(spare,)), self.back)
        with self.assertRaisesRegex(SeamReferenceError, "pocket-seam.*pocket.*missing row 'edge'"):
            self.resolve(instances, pieces)
        plan = build_print_plan(
            tuple(PrintPiece.from_pattern(piece) for piece in pieces), PaperSize.A4
        )
        self.assertEqual(
            [
                map_tile_geometry(piece, page.tile).stitch_rows[0].mark_id
                for piece, page in zip(pieces, plan.tiles, strict=True)
            ],
            ["spare", "edge"],
        )

    def test_missing_ambiguous_and_reassigned_ids_are_distinguished(self):
        for instances, pieces, message in (
            ((self.rear,), (self.pocket, self.back), "missing instance 'front'"),
            (
                (self.front, self.front, self.rear),
                (self.pocket, self.back),
                "ambiguous instance 'front'",
            ),
            ((self.front, self.rear), (self.back,), "missing piece 'pocket'"),
            (
                (self.front, self.rear),
                (self.pocket, self.pocket, self.back),
                "ambiguous piece 'pocket'",
            ),
            (
                (replace(self.front, piece_id="back"), self.rear),
                (self.pocket, self.back),
                "instance 'front'.*'pocket'.*'back'",
            ),
        ):
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(SeamReferenceError, f"pocket-seam.*{message}"),
            ):
                self.resolve(instances, pieces)

    def test_saved_endpoints_remain_fixed_when_rows_change(self):
        first, second = SavedSeamSpan(self.first, 2, 18), SavedSeamSpan(self.second, 2, 18)
        instances = self.front, self.rear

        def resize(piece, length, *, pitch=2, start_inset=0):
            row = StitchRow(
                "edge", Path((Line((0, 0), (length, 0)),)), pitch=pitch, start_inset=start_inset
            )
            return replace(piece, stitch_rows=(row,))

        def pair(pocket, back):
            return pair_saved_seam(
                "pocket-seam",
                first,
                second,
                instances,
                (pocket, back),
                reverse_second=False,
                tolerance=1e-9,
            )

        pocket, back = resize(self.pocket, 20), resize(self.back, 20)
        expected = tuple(((x, 0), (x, 0)) for x in range(2, 19, 2))
        self.assertEqual(pair(pocket, back), expected)
        for (a, b), (expected_a, expected_b) in zip(
            pair(resize(pocket, 22), back), expected, strict=True
        ):
            self.assertAlmostEqual(math.dist(a, expected_a), 0, delta=1e-9)
            self.assertAlmostEqual(math.dist(b, expected_b), 0, delta=1e-9)
        with self.assertRaisesRegex(ValueError, "pocket-seam.*row 'edge'.*18 mm.*outside.*15 mm"):
            pair(resize(pocket, 15), back)
        with self.assertRaisesRegex(SeamReferenceError, "pocket-seam.*missing row 'edge'"):
            pair(replace(pocket, stitch_rows=()), back)
        with self.assertRaisesRegex(
            ValueError, "pocket-seam.*piece 'back'.*expected 9 manual stitch marks"
        ):
            pair(pocket, resize(back, 20, pitch=4, start_inset=2))
        self.assertEqual(pair(pocket, back), expected)
        self.assertEqual((first.start, first.end, second.start, second.end), (2, 18, 2, 18))

    def test_saved_loop_direction_keeps_ordered_punches_and_revalidates(self):
        square = rectangle(0, 0, 10, 10)
        loop = StitchRow("edge", square, pitch=5, loop_datum=0)
        pocket = replace(self.pocket, stitch_rows=(loop,))
        first = SavedSeamSpan(self.first, 35, 10, "positive")
        second = SavedSeamSpan(self.second, 0, 15)

        def pair(a=first, source=pocket, *, length=15, reverse=False):
            straight = StitchRow("edge", Path((Line((0, 0), (length, 0)),)), pitch=5)
            return pair_saved_row_punches(
                "loop-seam",
                a,
                second if length == 15 else replace(second, end=length),
                (self.front, self.rear),
                (source, replace(self.back, stitch_rows=(straight,))),
                reverse_second=reverse,
                tolerance=1e-9,
            )

        for reverse, numbers in ((False, (1, 2, 3, 4)), (True, (4, 3, 2, 1))):
            result = pair(reverse=reverse)
            self.assertAlmostEqual(result.first_length, 15, delta=1e-9)
            self.assertEqual(tuple(a.distance for a, _ in result.pairs), (35, 0, 5, 10))
            self.assertEqual(tuple(a.number for a, _ in result.pairs), (8, 1, 2, 3))
            self.assertEqual(tuple(b.number for _, b in result.pairs), numbers)
        negative = replace(first, loop_direction="negative")
        result = pair(negative, length=25)
        self.assertAlmostEqual(result.first_length, 25, delta=1e-9)
        self.assertEqual(tuple(a.distance for a, _ in result.pairs), (35, 30, 25, 20, 15, 10))
        with self.assertRaisesRegex(SeamReferenceError, "loop-seam.*lengths differ"):
            pair(negative)
        with self.assertRaisesRegex(
            SeamReferenceError, "loop-seam.*35 mm is not an existing punch"
        ):
            pair(source=replace(pocket, stitch_rows=(replace(loop, pitch=4),)))

    def test_explicit_path_pairs_are_preview_only_and_never_resolve_to_cut_edge(self):
        pieces = []
        for piece, y in ((self.pocket, 0), (self.back, 2)):
            outline = rectangle(0, y, 12, 6)
            path = SeamPath("guide", Path((Line((0, y), (12, y)),)))
            pieces.append(replace(piece, outline=outline, stitch_rows=(), seam_paths=(path,)))
        first = SavedPathSpan(SeamPathReference("front", "pocket", "guide"), 0, 12)
        second = SavedPathSpan(SeamPathReference("rear", "back", "guide"), 0, 12)

        def pair(current):
            return pair_saved_path_spans(
                "guide-seam",
                first,
                second,
                (self.front, self.rear),
                current,
                stitch_count=4,
                reverse_second=True,
                tolerance=1e-9,
            )

        result = pair(pieces)
        self.assertAlmostEqual(result.first_length, 12, delta=1e-9)
        self.assertAlmostEqual(result.second_length, 12, delta=1e-9)
        for (a, b), x in zip(result.pairs, (0, 4, 8, 12), strict=True):
            self.assertAlmostEqual(a.distance, x, delta=1e-9)
            self.assertAlmostEqual(b.distance, 12 - x, delta=1e-9)
            self.assertAlmostEqual(math.dist(a.point, (x, 0)), 0, delta=1e-9)
            self.assertAlmostEqual(math.dist(b.point, (12 - x, 2)), 0, delta=1e-9)
        plan = build_print_plan(
            tuple(PrintPiece.from_pattern(piece) for piece in pieces), PaperSize.A4
        )
        for piece, page in zip(pieces, plan.tiles, strict=True):
            self.assertEqual(piece.stitch_rows, ())
            self.assertEqual(map_tile_geometry(piece, page.tile).stitch_rows, ())
        with self.assertRaisesRegex(
            SeamReferenceError, "guide-seam.*back.*missing seam path 'guide'"
        ):
            pair((pieces[0], replace(pieces[1], seam_paths=())))

    def test_seam_preview_preserves_the_picked_instance_and_checks_registration(self):
        path = Path((Line((0, 0), (12, 0)),))
        marks = (AlignmentMark("near", (3, 0)), AlignmentMark("far", (9, 0)))
        pocket = replace(
            self.pocket, stitch_rows=(StitchRow("edge", path, pitch=3),), alignment_marks=marks
        )
        pocket_1, pocket_2 = (
            PatternInstance("pocket-1", "pocket"),
            PatternInstance("pocket-2", "pocket"),
        )
        a = SeamPick(SavedSeamSpan(self.first, 0, 12))
        b = SeamPick(SavedSeamSpan(SeamRowReference("pocket-2", "pocket", "edge"), 0, 12))
        proposal = SeamProposal("pocket-seam", a, b, "overlap", "authored", False, 1e-9)
        instances = (self.front, pocket_1, pocket_2)
        for reverse, (b_first, b_last) in ((False, (0, 12)), (True, (12, 0))):
            requested = replace(proposal, reverse_second=reverse)
            result = preview_seam(requested, instances, (pocket,))
            self.assertEqual(result.proposal, requested)
            self.assertEqual(result.proposal.side_b, b)
            self.assertEqual(result.count, 5)
            self.assertAlmostEqual(result.first_length, 12, delta=1e-9)
            self.assertAlmostEqual(result.second_length, 12, delta=1e-9)
            self.assertEqual(tuple(p.distance for p in result.first_pair), (0, b_first))
            self.assertEqual(tuple(p.distance for p in result.last_pair), (12, b_last))
            self.assertIsNone(result.registration)
        with self.assertRaisesRegex(
            SeamReferenceError, "pocket-seam, Side B.*missing instance 'pocket-2'"
        ):
            preview_seam(result.proposal, (self.front, pocket_1), (pocket,))
        with self.assertRaisesRegex(SeamReferenceError, "pocket-seam, Side B.*'front'.*Side A"):
            preview_seam(replace(proposal, side_b=a), instances, (pocket,))
        registered = replace(
            proposal,
            side_a=replace(a, registration_id="near"),
            side_b=replace(b, registration_id="far"),
        )
        with self.assertRaisesRegex(SeamReferenceError, "Side A.*pair 2.*Side B.*pair 4"):
            preview_seam(registered, instances, (pocket,))
        reversed_proposal = replace(registered, reverse_second=True)
        check = preview_seam(reversed_proposal, instances, (pocket,)).registration
        assert check is not None
        self.assertEqual((check.first_pair, check.second_pair), (2, 2))
        with self.assertRaisesRegex(SeamReferenceError, "Side B.*missing registration mark 'far'"):
            preview_seam(
                reversed_proposal, instances, (replace(pocket, alignment_marks=marks[:1]),)
            )

    def test_seam_preview_pairs_explicit_path_with_existing_row(self):
        path = Path((Line((0, 0), (12, 0)),))
        pocket = replace(self.pocket, seam_paths=(SeamPath("guide", path),), stitch_rows=())
        back = replace(self.back, stitch_rows=(StitchRow("edge", path, pitch=4),))
        a = SeamPick(SavedPathSpan(SeamPathReference("front", "pocket", "guide"), 0, 12))
        b = SeamPick(SavedSeamSpan(self.second, 0, 12))
        proposal = SeamProposal(
            "mixed-seam", a, b, "edge", "include-both", False, 1e-9, stitch_count=4
        )
        instances, pieces = (self.front, self.rear), (pocket, back)
        result = preview_seam(proposal, instances, pieces)
        for (left, right), x in zip(result.pairs, (0, 4, 8, 12), strict=True):
            self.assertAlmostEqual(left.distance, x, delta=1e-9)
            self.assertAlmostEqual(right.distance, x, delta=1e-9)
        with self.assertRaisesRegex(
            SeamReferenceError, "mixed-seam.*Side B.*expected 5 manual stitch marks"
        ):
            preview_seam(replace(proposal, stitch_count=5), instances, pieces)
