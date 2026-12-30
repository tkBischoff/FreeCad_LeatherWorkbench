"""Resolve saved seam identities against the current flat definitions."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from .paths import Point
from .patterns import (
    AlignmentMark,
    PatternInstance,
    PatternPiece,
    RowPunch,
    StitchRow,
    loop_travel_distance,
    resolve_instance_piece,
    select_loop_punches,
    select_row_punches,
)
from .seam_alignment import SeamOrientationCheck, check_seam_orientation
from .stitches import (
    SeamSpan,
    pair_seam_positions,
    sample_seam_positions,
    validate_paired_travel,
    validate_seam_lengths,
)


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

    return (
        _resolve_row(seam_id, first, instances, pieces),
        _resolve_row(seam_id, second, instances, pieces),
    )


def _resolve_piece(
    context: str,
    instance_id: str,
    piece_id: str,
    instances: Sequence[PatternInstance],
    pieces: Sequence[PatternPiece],
) -> PatternPiece:
    try:
        return resolve_instance_piece(instance_id, piece_id, instances, pieces)[1]
    except ValueError as error:
        raise SeamReferenceError(f"{context}: {error}") from error


def _resolve_row(
    context: str,
    reference: SeamRowReference,
    instances: Sequence[PatternInstance],
    pieces: Sequence[PatternPiece],
) -> StitchRow:
    piece = _resolve_piece(context, reference.instance_id, reference.piece_id, instances, pieces)
    return _unique(
        [row for row in piece.stitch_rows if row.mark_id == reference.row_id],
        f"{context}: piece {reference.piece_id!r}",
        f"row {reference.row_id!r}",
    )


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
            span = select_loop_punches(
                row, start=saved.start, end=saved.end, direction=saved.loop_direction
            )
            return ResolvedRowSpan(
                name,
                span.length,
                span.punches,
                row.path.length,
                saved.loop_direction == "positive",
            )
        for endpoint in (saved.start, saved.end):
            if not 0 <= endpoint <= row.path.length:
                raise ValueError(
                    f"endpoint {endpoint:g} mm is outside the {row.path.length:g} mm path"
                )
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
    first: ResolvedRowSpan,
    second: ResolvedRowSpan,
    *,
    reverse_second: bool,
    tolerance: float,
) -> SavedRowPairing:
    validate_seam_lengths(first.name, first.length, second.name, second.length, tolerance)
    if len(first.punches) != len(second.punches):
        raise ValueError(
            f"Side B, {second.name}: expected {len(first.punches)} manual stitch marks"
        )
    right = second.punches[::-1] if reverse_second else second.punches
    validate_paired_travel(
        first.name, first.travel(), second.name, second.travel(reverse=reverse_second), tolerance
    )
    return SavedRowPairing(
        first.length, second.length, tuple(zip(first.punches, right, strict=True))
    )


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
            _current_row_span(first, first_row),
            _current_row_span(second, second_row),
            reverse_second=reverse_second,
            tolerance=tolerance,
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
        seam_id,
        first,
        second,
        instances,
        pieces,
        reverse_second=reverse_second,
        tolerance=tolerance,
    )
    return tuple((a.point, b.point) for a, b in pairing.pairs)


@dataclass(frozen=True)
class SeamPathReference:
    instance_id: str
    piece_id: str
    path_id: str

    def __post_init__(self) -> None:
        if not all(value.strip() for value in (self.instance_id, self.piece_id, self.path_id)):
            raise ValueError("Seam references require nonblank instance, piece and path IDs")


@dataclass(frozen=True)
class SavedPathSpan:
    path: SeamPathReference
    start: float
    end: float


@dataclass(frozen=True)
class PathPosition:
    distance: float
    point: Point


@dataclass(frozen=True)
class SavedPathPairing:
    first_length: float
    second_length: float
    pairs: tuple[tuple[PathPosition, PathPosition], ...]


def _resolve_path_span(
    context: str,
    saved: SavedPathSpan,
    instances: Sequence[PatternInstance],
    pieces: Sequence[PatternPiece],
) -> SeamSpan:
    ref = saved.path
    piece = _resolve_piece(context, ref.instance_id, ref.piece_id, instances, pieces)
    name = f"piece {ref.piece_id!r}, path {ref.path_id!r}"
    named = _unique(
        [item for item in piece.seam_paths if item.path_id == ref.path_id],
        f"{context}: piece {ref.piece_id!r}",
        f"seam path {ref.path_id!r}",
    )
    try:
        return SeamSpan(name, named.path, saved.start, saved.end)
    except ValueError as error:
        raise SeamReferenceError(f"{context}: {error}") from error


def _pair_path_spans(
    first: SeamSpan,
    second: SeamSpan,
    *,
    stitch_count: int,
    reverse_second: bool,
    tolerance: float,
) -> SavedPathPairing:
    distances = pair_seam_positions(
        first,
        second,
        stitch_count=stitch_count,
        reverse_second=reverse_second,
        tolerance=tolerance,
    )
    return SavedPathPairing(
        first.length,
        second.length,
        tuple(
            (
                PathPosition(a, first.path.point_at_distance(a)),
                PathPosition(b, second.path.point_at_distance(b)),
            )
            for a, b in distances
        ),
    )


def pair_saved_path_spans(
    seam_id: str,
    first: SavedPathSpan,
    second: SavedPathSpan,
    instances: Sequence[PatternInstance],
    pieces: Sequence[PatternPiece],
    *,
    stitch_count: int,
    reverse_second: bool,
    tolerance: float,
) -> SavedPathPairing:
    """Revalidate named path intervals and sample preview correspondences only."""
    if not seam_id.strip():
        raise ValueError("Seam ID must not be blank")
    a = _resolve_path_span(seam_id, first, instances, pieces)
    b = _resolve_path_span(seam_id, second, instances, pieces)
    try:
        return _pair_path_spans(
            a, b, stitch_count=stitch_count, reverse_second=reverse_second, tolerance=tolerance
        )
    except ValueError as error:
        raise SeamReferenceError(f"{seam_id}: {error}") from error


@dataclass(frozen=True)
class SeamPick:
    span: SavedSeamSpan | SavedPathSpan
    registration_id: str | None = None


@dataclass(frozen=True)
class SeamProposal:
    seam_id: str
    side_a: SeamPick
    side_b: SeamPick
    join_type: Literal["edge", "overlap"]
    endpoint_policy: Literal["authored", "include-both"]
    reverse_second: bool
    tolerance: float
    stitch_count: int | None = None


type PreviewPosition = RowPunch | PathPosition


@dataclass(frozen=True)
class SeamPreview:
    proposal: SeamProposal
    first_length: float
    second_length: float
    pairs: tuple[tuple[PreviewPosition, PreviewPosition], ...]
    registration: SeamOrientationCheck | None

    @property
    def count(self) -> int:
        return len(self.pairs)

    @property
    def first_pair(self) -> tuple[PreviewPosition, PreviewPosition]:
        return self.pairs[0]

    @property
    def last_pair(self) -> tuple[PreviewPosition, PreviewPosition]:
        return self.pairs[-1]


def preview_seam(
    proposal: SeamProposal,
    instances: Sequence[PatternInstance],
    pieces: Sequence[PatternPiece],
) -> SeamPreview:
    """Validate the same proposal for display and acceptance; neither step alters a pattern."""
    seam_id = proposal.seam_id
    if not seam_id.strip():
        raise ValueError("Seam ID must not be blank")
    if proposal.join_type not in ("edge", "overlap"):
        raise SeamReferenceError(f"{seam_id}: choose an edge or overlap join")
    if type(proposal.reverse_second) is not bool:
        raise SeamReferenceError(f"{seam_id}: Side B reversal must be a boolean")

    def resolve(
        pick: SeamPick, label: str
    ) -> tuple[str, ResolvedRowSpan | SeamSpan, AlignmentMark | None]:
        context = f"{seam_id}, Side {label}"
        saved = pick.span
        ref: SeamRowReference | SeamPathReference
        span: ResolvedRowSpan | SeamSpan
        if isinstance(saved, SavedSeamSpan):
            ref = saved.row
            row = _resolve_row(context, ref, instances, pieces)
            try:
                span = _current_row_span(saved, row)
            except SeamReferenceError as error:
                raise SeamReferenceError(f"{context}: {error}") from error
        else:
            ref = saved.path
            span = _resolve_path_span(context, saved, instances, pieces)
        mark = None
        if pick.registration_id is not None:
            piece = _resolve_piece(context, ref.instance_id, ref.piece_id, instances, pieces)
            mark = _unique(
                [item for item in piece.alignment_marks if item.mark_id == pick.registration_id],
                context,
                f"registration mark {pick.registration_id!r}",
            )
        return ref.instance_id, span, mark

    instance_a, a, mark_a = resolve(proposal.side_a, "A")
    instance_b, b, mark_b = resolve(proposal.side_b, "B")
    if instance_a == instance_b:
        raise SeamReferenceError(
            f"{seam_id}, Side B: instance {instance_b!r} is already picked on Side A"
        )
    if (mark_a is None) != (mark_b is None):
        raise SeamReferenceError(
            f"{seam_id}, Side {'A' if mark_a is None else 'B'}: select a registration mark"
        )

    reverse, tolerance, count = proposal.reverse_second, proposal.tolerance, proposal.stitch_count
    pairs: tuple[tuple[PreviewPosition, PreviewPosition], ...]
    try:
        if isinstance(a, ResolvedRowSpan) and isinstance(b, ResolvedRowSpan):
            if proposal.endpoint_policy != "authored" or count is not None:
                raise ValueError("row spans require authored endpoints and punch count")
            pairs = _pair_row_spans(a, b, reverse_second=reverse, tolerance=tolerance).pairs
        else:
            if proposal.endpoint_policy != "include-both" or count is None:
                raise ValueError("path spans require both endpoints and a shared stitch count")
            if isinstance(a, SeamSpan) and isinstance(b, SeamSpan):
                pairs = _pair_path_spans(
                    a, b, stitch_count=count, reverse_second=reverse, tolerance=tolerance
                ).pairs
            else:
                pairs = _pair_mixed_spans(
                    a, b, count=count, reverse_second=reverse, tolerance=tolerance
                )
    except ValueError as error:
        raise SeamReferenceError(f"{seam_id}: {error}") from error

    marks = (mark_a, mark_b) if mark_a is not None and mark_b is not None else None
    try:
        registration = check_seam_orientation(
            seam_id,
            tuple((left.point, right.point) for left, right in pairs),
            registration=marks,
            tolerance=tolerance,
        )
    except ValueError as error:
        raise SeamReferenceError(str(error)) from error
    if registration is not None and not registration.matches:
        raise SeamReferenceError(
            f"{seam_id}: Side A registration {registration.first_mark_id!r} is in pair {registration.first_pair}, "
            f"but Side B registration {registration.second_mark_id!r} is in pair {registration.second_pair}"
        )
    return SeamPreview(proposal, a.length, b.length, pairs, registration)


def _pair_mixed_spans(
    first: ResolvedRowSpan | SeamSpan,
    second: ResolvedRowSpan | SeamSpan,
    *,
    count: int,
    reverse_second: bool,
    tolerance: float,
) -> tuple[tuple[PreviewPosition, PreviewPosition], ...]:
    def positions(
        span: ResolvedRowSpan | SeamSpan,
        label: str,
        reverse: bool,
    ) -> tuple[tuple[PreviewPosition, ...], tuple[float, ...]]:
        if isinstance(span, ResolvedRowSpan):
            if len(span.punches) != count:
                raise ValueError(f"Side {label}, {span.name}: expected {count} manual stitch marks")
            return (span.punches[::-1] if reverse else span.punches), span.travel(reverse=reverse)
        distances = sample_seam_positions(span, stitch_count=count)
        if reverse:
            distances = distances[::-1]
        return (
            tuple(
                PathPosition(distance, span.path.point_at_distance(distance))
                for distance in distances
            ),
            tuple(abs(distance - distances[0]) for distance in distances),
        )

    validate_seam_lengths(first.name, first.length, second.name, second.length, tolerance)
    a, travel_a = positions(first, "A", False)
    b, travel_b = positions(second, "B", reverse_second)
    validate_paired_travel(first.name, travel_a, second.name, travel_b, tolerance)
    return tuple(zip(a, b, strict=True))


def _unique[T](matches: Sequence[T], context: str, description: str) -> T:
    if len(matches) != 1:
        problem = "missing" if not matches else "ambiguous"
        raise SeamReferenceError(f"{context}: {problem} {description}")
    return matches[0]
