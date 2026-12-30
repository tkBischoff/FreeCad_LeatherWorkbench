"""Resolve saved seam row identities against the current flat definitions."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from .paths import Point
from .patterns import (
    PatternInstance, PatternPiece, RowPunch, StitchRow, loop_travel_distance,
    select_loop_punches, select_row_punches,
)
from .stitches import validate_paired_travel, validate_seam_lengths


class SeamReferenceError(ValueError):
    """An assembly reference failed; this does not invalidate flat printing."""


@dataclass(frozen=True)
class SeamRowReference:
    instance_id: str
    piece_id: str
    row_id: str

    def __post_init__(self) -> None:
        if not all(value.strip() for value in (self.instance_id, self.piece_id, self.row_id)):
            raise ValueError("Seam references require nonblank instance, piece and row IDs")


def resolve_seam_rows(
    seam_id: str,
    first: SeamRowReference,
    second: SeamRowReference,
    instances: Sequence[PatternInstance],
    pieces: Sequence[PatternPiece],
) -> tuple[StitchRow, StitchRow]:
    """Return both rows in seam order, without matching geometry or altering the rows."""
    if not seam_id.strip():
        raise ValueError("Seam ID must not be blank")

    def resolve(reference: SeamRowReference) -> StitchRow:
        instance = _unique(
            [item for item in instances if item.instance_id == reference.instance_id],
            seam_id, f"instance {reference.instance_id!r}",
        )
        if instance.piece_id != reference.piece_id:
            raise SeamReferenceError(
                f"{seam_id}: instance {reference.instance_id!r} no longer points to "
                f"piece {reference.piece_id!r}; now points to {instance.piece_id!r}"
            )
        piece = _unique(
            [item for item in pieces if item.metadata.piece_id == reference.piece_id],
            seam_id, f"piece {reference.piece_id!r}",
        )
        return _unique(
            [row for row in piece.stitch_rows if row.mark_id == reference.row_id],
            f"{seam_id}: piece {reference.piece_id!r}", f"row {reference.row_id!r}",
        )

    return resolve(first), resolve(second)


@dataclass(frozen=True)
class SavedSeamSpan:
    """Unadjusted absolute path distances for a saved seam row reference."""

    row: SeamRowReference
    start: float
    end: float
    loop_direction: Literal["positive", "negative"] | None = None


@dataclass(frozen=True)
class ResolvedRowSpan:
    name: str
    length: float
    punches: tuple[RowPunch, ...]
    circuit: float | None = None
    positive: bool = True

    def travel(self, *, reverse: bool = False) -> tuple[float, ...]:
        ordered = self.punches[::-1] if reverse else self.punches
        length = self.circuit
        if length is None:
            return tuple(abs(punch.distance - ordered[0].distance) for punch in ordered)
        positions = tuple(0 if punch.distance == length else punch.distance for punch in ordered)
        return tuple(
            loop_travel_distance(positions[0], position, length, positive=self.positive != reverse)
            for position in positions
        )


def _current_row_span(saved: SavedSeamSpan, row: StitchRow) -> ResolvedRowSpan:
    name = f"piece {saved.row.piece_id!r}, row {row.mark_id!r}"
    try:
        if saved.loop_direction is not None:
            span = select_loop_punches(row, start=saved.start, end=saved.end, direction=saved.loop_direction)
            return ResolvedRowSpan(
                name, span.length, span.punches, row.path.length, saved.loop_direction == "positive",
            )
        for endpoint in (saved.start, saved.end):
            if not 0 <= endpoint <= row.path.length:
                raise ValueError(f"endpoint {endpoint:g} mm is outside the {row.path.length:g} mm path")
        punches = select_row_punches(row, start=saved.start, end=saved.end)
        return ResolvedRowSpan(name, abs(saved.end - saved.start), punches)
    except ValueError as error:
        raise SeamReferenceError(f"{name}: {error}") from error


@dataclass(frozen=True)
class SavedRowPairing:
    first_length: float
    second_length: float
    pairs: tuple[tuple[RowPunch, RowPunch], ...]


def _pair_row_spans(
    first: ResolvedRowSpan, second: ResolvedRowSpan, *, reverse_second: bool, tolerance: float,
) -> SavedRowPairing:
    validate_seam_lengths(first.name, first.length, second.name, second.length, tolerance)
    if len(first.punches) != len(second.punches):
        raise ValueError(f"{second.name}: expected {len(first.punches)} manual stitch marks")
    right = second.punches[::-1] if reverse_second else second.punches
    validate_paired_travel(first.name, first.travel(), second.name, second.travel(reverse=reverse_second), tolerance)
    return SavedRowPairing(first.length, second.length, tuple(zip(first.punches, right, strict=True)))


def pair_saved_row_punches(
    seam_id: str,
    first: SavedSeamSpan,
    second: SavedSeamSpan,
    instances: Sequence[PatternInstance],
    pieces: Sequence[PatternPiece],
    *,
    reverse_second: bool,
    tolerance: float,
) -> SavedRowPairing:
    """Revalidate both spans and retain the original punch identities in pair order."""
    first_row, second_row = resolve_seam_rows(seam_id, first.row, second.row, instances, pieces)
    try:
        return _pair_row_spans(
            _current_row_span(first, first_row), _current_row_span(second, second_row),
            reverse_second=reverse_second, tolerance=tolerance,
        )
    except ValueError as error:
        raise SeamReferenceError(f"{seam_id}: {error}") from error


def pair_saved_seam(
    seam_id: str,
    first: SavedSeamSpan,
    second: SavedSeamSpan,
    instances: Sequence[PatternInstance],
    pieces: Sequence[PatternPiece],
    *,
    reverse_second: bool,
    tolerance: float,
) -> tuple[tuple[Point, Point], ...]:
    """Revalidate both saved spans against current rows, retaining existing punches."""
    pairing = pair_saved_row_punches(
        seam_id, first, second, instances, pieces, reverse_second=reverse_second, tolerance=tolerance,
    )
    return tuple((a.point, b.point) for a, b in pairing.pairs)


def _unique[T](matches: Sequence[T], context: str, description: str) -> T:
    if len(matches) != 1:
        problem = "missing" if not matches else "ambiguous"
        raise SeamReferenceError(f"{context}: {problem} {description}")
    return matches[0]
