import math
import unittest

from freecad.leatherworking.core.tile_layout import Insets, PaperSize, Rect, layout_tiles


class TileLayoutTests(unittest.TestCase):
    def assertRect(self, rect, expected):
        actual = (rect.x_min, rect.y_min, rect.x_max, rect.y_max)
        for value, reference in zip(actual, expected):
            self.assertAlmostEqual(value, reference, delta=1e-9)

    def test_exact_single_sheet_on_a4_and_letter(self):
        margins = Insets(left=10, bottom=10, right=10, top=10)
        for paper, page_size, usable_size in (
            (PaperSize.A4, (210, 297), (190, 277)),
            (PaperSize.LETTER, (215.9, 279.4), (195.9, 259.4)),
        ):
            with self.subTest(paper=paper):
                width, height = usable_size
                grid = layout_tiles(Rect(0, 0, width, height), paper, margins=margins)
                self.assertEqual((grid.paper.width, grid.paper.height), page_size)
                (tile,) = grid.tiles
                self.assertEqual((tile.number, tile.row, tile.column), (1, 1, 1))
                self.assertRect(tile.source_clip, (0, 0, width, height))
                self.assertRect(tile.page_clip, (10, 10, page_size[0] - 10, page_size[1] - 10))
                for actual, expected in zip(tile.translation, (10, 10)):
                    self.assertAlmostEqual(actual, expected, delta=1e-9)

    def test_two_axis_grid_has_shared_overlaps_and_clips_partial_tiles(self):
        grid = layout_tiles(
            Rect(-20, -30, 310, 420),
            PaperSize.A4,
            margins=Insets(left=10, bottom=10, right=10, top=10),
            guides=Insets(left=5, bottom=5, right=5, top=5),
            overlap=10,
        )
        self.assertRect(grid.viewport, (15, 15, 195, 282))
        self.assertEqual(len(grid.tiles), 4)
        for tile, position, clip, mapped_point in zip(
            grid.tiles,
            ((1, 1, 1), (2, 1, 2), (3, 2, 1), (4, 2, 2)),
            (
                (-20, 153, 160, 420),
                (150, 153, 310, 420),
                (-20, -30, 160, 163),
                (150, -30, 310, 163),
            ),
            ((190, 20), (20, 20), (190, 277), (20, 277)),
        ):
            self.assertEqual((tile.number, tile.row, tile.column), position)
            self.assertRect(tile.source_clip, clip)
            tx, ty = tile.translation
            self.assertAlmostEqual(155 + tx, mapped_point[0], delta=1e-9)
            self.assertAlmostEqual(158 + ty, mapped_point[1], delta=1e-9)
        self.assertRect(grid.tiles[-1].page_clip, (15, 89, 175, 282))

    def test_exact_two_sheet_width_has_no_extra_tile(self):
        grid = layout_tiles(Rect(0, 0, 420, 100), PaperSize.A4)
        self.assertEqual(len(grid.tiles), 2)
        self.assertRect(grid.tiles[0].source_clip, (0, 0, 210, 100))
        self.assertRect(grid.tiles[1].source_clip, (210, 0, 420, 100))

    def test_exact_decimal_overlap_does_not_create_a_redundant_column(self):
        margins = Insets(10, 10, 10, 10)
        guides = Insets(6, 6, 6, 14)
        for paper, width, count in ((PaperSize.A4, 681.7, 4), (PaperSize.LETTER, 879.1, 5)):
            for excess in (0, 0.000001):
                with self.subTest(paper=paper, excess=excess):
                    edge = width + excess
                    grid = layout_tiles(
                        Rect(0, 0, edge, 40),
                        paper,
                        margins=margins,
                        guides=guides,
                        overlap=10.1,
                    )
                    self.assertEqual(len(grid.tiles), count + bool(excess))
                    last, preceding = grid.tiles[-1].source_clip, grid.tiles[-2].source_clip
                    self.assertEqual(last.x_max, edge)
                    self.assertAlmostEqual(preceding.x_max - last.x_min, 10.1, delta=1e-9)

    def test_invalid_source_bounds(self):
        for bounds in (
            (0, 0, 0, 5),
            (0, 4, 5, 0),
            (0, 0, math.inf, 5),
            (math.nan, 0, 5, 5),
        ):
            with self.subTest(bounds=bounds), self.assertRaises(ValueError):
                layout_tiles(Rect(*bounds), PaperSize.A4)

    def test_invalid_layout_settings(self):
        bounds = Rect(0, 0, 5, 5)
        for options in (
            {"margins": Insets(left=-1)},
            {"margins": Insets(right=math.inf)},
            {"guides": Insets(top=-1)},
            {"guides": Insets(bottom=math.nan)},
            {"margins": Insets(left=100), "guides": Insets(right=110)},
            {"overlap": -1},
            {"overlap": math.nan},
            {"overlap": 210},
            {"overlap": 211},
            {"margins": Insets(bottom=100), "overlap": 197},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                layout_tiles(bounds, PaperSize.A4, **options)
