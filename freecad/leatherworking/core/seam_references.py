"""Resolve saved seam row identities against the current flat definitions."""

from collections.abc import Sequence
from dataclasses import dataclass

from .paths import Point
from .patterns import PatternInstance, PatternPiece, StitchRow, select_row_punches
from .stitches import SeamSpan, pair_seam_stitches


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
    first_row, second_row = resolve_seam_rows(seam_id, first.row, second.row, instances, pieces)

    def current_span(saved: SavedSeamSpan, row: StitchRow) -> tuple[SeamSpan, tuple[float, ...]]:
        name = f"piece {saved.row.piece_id!r}, row {row.mark_id!r}"
        for endpoint in (saved.start, saved.end):
            if not 0 <= endpoint <= row.path.length:
                raise ValueError(f"{name}: endpoint {endpoint:g} mm is outside the {row.path.length:g} mm path")
        punches = select_row_punches(row, start=saved.start, end=saved.end)
        return SeamSpan(name, row.path, saved.start, saved.end), tuple(punch.distance for punch in punches)

    try:
        first_span, first_marks = current_span(first, first_row)
        second_span, second_marks = current_span(second, second_row)
        return pair_seam_stitches(
            first_span, second_span, stitch_count=len(first_marks), reverse_second=reverse_second,
            tolerance=tolerance, first_manual=first_marks, second_manual=second_marks,
        )
    except ValueError as error:
        raise ValueError(f"{seam_id}: {error}") from error


def _unique[T](matches: Sequence[T], context: str, description: str) -> T:
    if len(matches) != 1:
        problem = "missing" if not matches else "ambiguous"
        raise SeamReferenceError(f"{context}: {problem} {description}")
    return matches[0]
