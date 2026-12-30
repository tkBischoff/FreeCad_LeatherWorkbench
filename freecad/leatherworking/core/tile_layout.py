"""Compute life-size tile grids in millimetres without a PDF backend.

Source and page coordinates both use XY with Y increasing upwards. Page
coordinates are relative to the sheet's lower-left corner. Each source clip
maps to its page clip by translation only, anchored at the viewport's top left.
"""

import math
from dataclasses import dataclass
from enum import Enum


class PaperSize(Enum):
    A4 = (210.0, 297.0)
    LETTER = (215.9, 279.4)

    @property
    def width(self) -> float:
        return self.value[0]

    @property
    def height(self) -> float:
        return self.value[1]


@dataclass(frozen=True)
class Rect:
    x_min: float
    y_min: float
    x_max: float
    y_max: float

    def __post_init__(self) -> None:
        if not (0 < self.width < math.inf and 0 < self.height < math.inf):
            raise ValueError("Rectangle must have finite bounds and positive width and height")

    @property
    def width(self) -> float:
        return self.x_max - self.x_min

    @property
    def height(self) -> float:
        return self.y_max - self.y_min


@dataclass(frozen=True)
class Insets:
    left: float = 0
    bottom: float = 0
    right: float = 0
    top: float = 0


@dataclass(frozen=True)
class Tile:
    number: int
    row: int
    column: int
    source_clip: Rect
    page_clip: Rect

    @property
    def translation(self) -> tuple[float, float]:
        return (
            self.page_clip.x_min - self.source_clip.x_min,
            self.page_clip.y_max - self.source_clip.y_max,
        )


@dataclass(frozen=True)
class TileGrid:
    paper: PaperSize
    viewport: Rect
    tiles: tuple[Tile, ...]


def printable_area(paper: PaperSize, margins: Insets) -> Rect:
    """Return the sheet area inside the configured printer margins."""
    return _inset_rect(Rect(0, 0, paper.width, paper.height), margins, "Margins")


def layout_tiles(
    bounds: Rect,
    paper: PaperSize,
    *,
    margins: Insets = Insets(),
    guides: Insets = Insets(),
    overlap: float = 0,
) -> TileGrid:
    """Lay out one piece, numbering tiles from 1, left to right then down.

    Margins and guide reservations are additive per edge. Apply the same
    overlap on both axes; it must be smaller than either viewport dimension.
    """
    viewport = _inset_rect(printable_area(paper, margins), guides, "Guide reservations")
    if not 0 <= overlap < min(viewport.width, viewport.height):
        raise ValueError("Overlap must be nonnegative and smaller than both viewport dimensions")

    columns = _axis_clips(bounds.x_min, bounds.x_max, viewport.width, overlap)
    # Negation lets the same ascending clip calculation walk rows from top to bottom.
    rows = _axis_clips(-bounds.y_max, -bounds.y_min, viewport.height, overlap)
    tiles = []
    for row, (row_start, row_end) in enumerate(rows, start=1):
        for column, (x_min, x_max) in enumerate(columns, start=1):
            source_clip = Rect(x_min, -row_end, x_max, -row_start)
            page_clip = Rect(
                viewport.x_min,
                viewport.y_max - source_clip.height,
                viewport.x_min + source_clip.width,
                viewport.y_max,
            )
            tiles.append(Tile(len(tiles) + 1, row, column, source_clip, page_clip))
    return TileGrid(paper, viewport, tuple(tiles))


def _inset_rect(bounds: Rect, inset: Insets, label: str) -> Rect:
    if any(
        not 0 <= value < math.inf for value in (inset.left, inset.bottom, inset.right, inset.top)
    ):
        raise ValueError(f"{label} must be finite and nonnegative")
    left = bounds.x_min + inset.left
    bottom = bounds.y_min + inset.bottom
    right = bounds.x_max - inset.right
    top = bounds.y_max - inset.top
    if left >= right or bottom >= top:
        raise ValueError(f"{label} must leave a positive area")
    return Rect(left, bottom, right, top)


def _axis_clips(
    lower: float, upper: float, extent: float, overlap: float
) -> list[tuple[float, float]]:
    clips: list[tuple[float, float]] = []
    start = end = lower
    advance = extent - overlap
    while end < upper:
        travel = len(clips) * advance
        # Anchor the grid to the source edge so rounding does not accumulate per tile.
        nominal_end = math.fsum((lower, travel, extent))
        roundoff = min(
            1e-9, 2 * max(math.ulp(lower), math.ulp(travel), math.ulp(extent), math.ulp(upper))
        )
        next_end = upper if upper - nominal_end <= roundoff else nominal_end
        if next_end <= end:
            raise ValueError("Tile advance is too small to represent at the source coordinates")
        clips.append((start, next_end))
        end = next_end
        start = end - overlap
    return clips
