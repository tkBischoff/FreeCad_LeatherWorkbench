"""Resolve glue joint references without measuring or simulating adhesion."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from .patterns import (
    Face,
    GlueZone,
    PatternInstance,
    PatternPiece,
    _require_text,
    _validate_face,
    resolve_instance_piece,
)


@dataclass(frozen=True)
class GlueJoint:
    joint_id: str
    source_zone_id: str
    source_face: Face
    target_face: Face
    target_zone_id: str | None = None

    def __post_init__(self) -> None:
        _require_text(self.joint_id, "joint_id")
        _require_text(self.source_zone_id, "source_zone_id")
        _validate_face(self.source_face)
        _validate_face(self.target_face)
        if self.target_zone_id is not None:
            _require_text(self.target_zone_id, "target_zone_id")


@dataclass(frozen=True)
class ResolvedGlueJoint:
    joint: GlueJoint
    source_zone: GlueZone
    target_zone: GlueZone | None


def resolve_glue_joint(
    joint: GlueJoint, source: PatternPiece, target: PatternPiece
) -> ResolvedGlueJoint:
    """Resolve named zones on the requested faces of the supplied definitions."""

    def zone_on(piece: PatternPiece, zone_id: str, face: Face) -> GlueZone:
        context = f"{joint.joint_id}: piece {piece.metadata.piece_id!r}, zone {zone_id!r}"
        for zone in piece.glue_zones:
            if zone.mark_id == zone_id:
                if zone.face != face:
                    raise ValueError(f"{context} is on {zone.face}, not {face}")
                return zone
        raise ValueError(f"{context} is missing")

    source_zone = zone_on(source, joint.source_zone_id, joint.source_face)
    target_zone = None
    if joint.target_zone_id is not None:
        target_zone = zone_on(target, joint.target_zone_id, joint.target_face)
    return ResolvedGlueJoint(joint, source_zone, target_zone)


@dataclass(frozen=True)
class BoundGlueJoint:
    source: PatternInstance
    target: PatternInstance
    mate: ResolvedGlueJoint


def bind_glue_joint(
    joint: GlueJoint,
    source: PatternInstance,
    target: PatternInstance,
    instances: Sequence[PatternInstance],
    pieces: Sequence[PatternPiece],
) -> BoundGlueJoint:
    """Revalidate both instance picks before resolving the faces and zones."""

    def resolve(pick: PatternInstance, side: str) -> tuple[PatternInstance, PatternPiece]:
        try:
            return resolve_instance_piece(pick.instance_id, pick.piece_id, instances, pieces)
        except ValueError as error:
            raise ValueError(f"{joint.joint_id}, {side}: {error}") from error

    source_instance, source_piece = resolve(source, "source")
    target_instance, target_piece = resolve(target, "target")
    if source_instance.instance_id == target_instance.instance_id:
        raise ValueError(
            f"{joint.joint_id}, target: instance {target_instance.instance_id!r} is already the source"
        )
    return BoundGlueJoint(
        source_instance, target_instance, resolve_glue_joint(joint, source_piece, target_piece)
    )


@dataclass(frozen=True)
class AdhesiveCoverage:
    uncovered_area: float
    coverage_percent: float
    exceeds_allowance: bool


def summarize_adhesive_coverage(
    zone_area: float | None,
    covered_area: float | None,
    *,
    allowable_uncovered_area: float,
) -> AdhesiveCoverage | None:
    """Assess areas in mm² supplied by the host; missing measurements are not evaluated."""
    if not math.isfinite(allowable_uncovered_area) or allowable_uncovered_area < 0:
        raise ValueError("Allowable uncovered area must be finite and nonnegative")
    if zone_area is not None and (not math.isfinite(zone_area) or zone_area <= 0):
        raise ValueError("Adhesive zone area must be finite and positive")
    if covered_area is not None and (not math.isfinite(covered_area) or covered_area < 0):
        raise ValueError("Covered adhesive area must be finite and nonnegative")
    if zone_area is None or covered_area is None:
        return None
    if covered_area > zone_area:
        raise ValueError("Covered adhesive area cannot exceed the zone area")
    uncovered = zone_area - covered_area
    return AdhesiveCoverage(
        uncovered, covered_area / zone_area * 100, uncovered > allowable_uncovered_area
    )
