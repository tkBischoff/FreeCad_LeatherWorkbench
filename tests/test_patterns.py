from dataclasses import asdict, replace
import math
import unittest

from freecad.leatherworking.core.paths import Line, Path
from freecad.leatherworking.core.patterns import (
    FoldLine, GlueZone, PatternInstance, PatternMetadata, PatternPiece, StitchRow, pair_stitch_rows,
)


def rectangle(x, y, width, height):
    corners = ((x, y), (x + width, y), (x + width, y + height), (x, y + height))
    return Path(tuple(Line(start, end) for start, end in zip(corners, corners[1:] + corners[:1])))


class PatternTests(unittest.TestCase):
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
            "piece_id": "pocket", "name": "Wallet pocket", "face": "grain",
            "mirrored": True, "quantity": 2, "thickness": 1.5,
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
            ("piece_id", ""), ("name", " "), ("face", "top"), ("mirrored", 1),
            ("quantity", 0), ("quantity", 1.5), ("quantity", True),
            ("thickness", 0), ("thickness", -1), ("thickness", math.inf), ("thickness", math.nan),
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
