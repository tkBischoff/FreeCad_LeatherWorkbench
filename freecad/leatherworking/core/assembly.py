"""Place joined instances from an anchor without solving or deforming geometry."""

import math
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass

from .transforms import RigidTransform, Vector3


def flat_stack_spacing(
    fixed_thickness: float,
    moving_thickness: float,
    *,
    clearance: float = 0,
) -> float:
    """Return mm between panel mid-surfaces for use with explicit face alignment."""
    if not all(math.isfinite(value) and value > 0 for value in (fixed_thickness, moving_thickness)):
        raise ValueError("Panel thicknesses must be finite and positive in mm")
    if not math.isfinite(clearance) or clearance < 0:
        raise ValueError("Face clearance must be finite and nonnegative in mm")
    spacing = fixed_thickness / 2 + moving_thickness / 2 + clearance
    if not math.isfinite(spacing):
        raise ValueError("Flat stack spacing must be finite")
    return spacing


@dataclass(frozen=True)
class AssemblyJoin:
    """Relative placement and ordered (fixed target, moving reference) pairs."""

    join_id: str
    fixed_id: str
    moving_id: str
    moving_to_fixed: RigidTransform
    reference_pairs: tuple[tuple[Vector3, Vector3], ...]

    def __post_init__(self) -> None:
        if not all(name.strip() for name in (self.join_id, self.fixed_id, self.moving_id)):
            raise ValueError("Join and instance IDs must not be blank")
        if self.fixed_id == self.moving_id:
            raise ValueError(f"{self.join_id}: a join must connect distinct instances")
        if not self.reference_pairs:
            raise ValueError(f"{self.join_id}: at least one reference pair is required")
        if any(
            not math.isfinite(value)
            for pair in self.reference_pairs
            for point in pair
            for value in point
        ):
            raise ValueError(f"{self.join_id}: reference coordinates must be finite")


@dataclass(frozen=True)
class JoinConflict:
    join_id: str
    gaps: tuple[float, ...]
    angular_error: float
    accepted_path: tuple[str, ...] = ()


@dataclass(frozen=True)
class AssemblyPlacement:
    placements: dict[str, RigidTransform]
    unplaced: tuple[str, ...]
    conflicts: tuple[JoinConflict, ...]


def place_assembly(
    instance_ids: Sequence[str],
    joins: Sequence[AssemblyJoin],
    *,
    anchor_id: str,
    anchor: RigidTransform,
    distance_tolerance: float,
    angle_tolerance: float,
) -> AssemblyPlacement:
    """Place the anchored component, preferring joins in their given order.

    Poses map piece-local coordinates to world coordinates. Compare each
    placed join's reference gaps (mm) and each closure's orientation error
    (rad) without applying corrective motion. Report conflicts in input order.
    """
    if not all(
        math.isfinite(value) and value >= 0 for value in (distance_tolerance, angle_tolerance)
    ):
        raise ValueError("Assembly tolerances must be finite and nonnegative")
    if any(not name.strip() for name in instance_ids) or len(set(instance_ids)) != len(
        instance_ids
    ):
        raise ValueError("Instance IDs must be unique and nonblank")
    if anchor_id not in instance_ids:
        raise ValueError(f"Unknown assembly anchor: {anchor_id!r}")

    parents = {name: name for name in instance_ids}
    tree: dict[str, list[AssemblyJoin]] = {name: [] for name in instance_ids}
    seen_joins: set[str] = set()

    def root(name: str) -> str:
        while parents[name] != name:
            parents[name] = parents[parents[name]]
            name = parents[name]
        return name

    for join in joins:
        if join.join_id in seen_joins:
            raise ValueError(f"Duplicate assembly join ID: {join.join_id!r}")
        seen_joins.add(join.join_id)
        if join.fixed_id not in tree or join.moving_id not in tree:
            raise ValueError(f"{join.join_id}: join references an unknown assembly instance")
        fixed_root, moving_root = root(join.fixed_id), root(join.moving_id)
        if fixed_root != moving_root:
            parents[moving_root] = fixed_root
            tree[join.fixed_id].append(join)
            tree[join.moving_id].append(join)

    placements = {anchor_id: anchor}
    queue = deque([anchor_id])
    while queue:
        current = queue.popleft()
        for join in tree[current]:
            forward = current == join.fixed_id
            neighbor = join.moving_id if forward else join.fixed_id
            if neighbor in placements:
                continue
            relative = join.moving_to_fixed if forward else join.moving_to_fixed.inverse()
            placements[neighbor] = placements[current].compose(relative)
            queue.append(neighbor)

    conflicts = []
    for join in joins:
        if join.fixed_id not in placements or join.moving_id not in placements:
            continue
        fixed, moving = placements[join.fixed_id], placements[join.moving_id]
        gaps = tuple(
            math.dist(fixed.apply_point(target), moving.apply_point(reference))
            for target, reference in join.reference_pairs
        )
        if not all(math.isfinite(gap) for gap in gaps):
            raise ValueError(f"{join.join_id}: reference gap must be finite")
        is_tree_join = join in tree[join.fixed_id]
        angle = (
            0.0 if is_tree_join else _rotation_error(fixed.compose(join.moving_to_fixed), moving)
        )
        if max(gaps) > distance_tolerance or angle > angle_tolerance:
            path = () if is_tree_join else _tree_path(tree, join.fixed_id, join.moving_id)
            conflicts.append(JoinConflict(join.join_id, gaps, angle, path))
    return AssemblyPlacement(
        placements, tuple(name for name in instance_ids if name not in placements), tuple(conflicts)
    )


def _tree_path(tree: dict[str, list[AssemblyJoin]], start: str, end: str) -> tuple[str, ...]:
    previous: dict[str, tuple[str, str]] = {}
    pending = deque([start])
    while end not in previous:
        current = pending.popleft()
        for join in tree[current]:
            neighbor = join.moving_id if current == join.fixed_id else join.fixed_id
            if neighbor != start and neighbor not in previous:
                previous[neighbor] = current, join.join_id
                pending.append(neighbor)
    path = []
    current = end
    while current != start:
        current, join_id = previous[current]
        path.append(join_id)
    return tuple(reversed(path))


def _rotation_error(expected: RigidTransform, actual: RigidTransform) -> float:
    a, b = expected.frame, actual.frame
    relative = tuple(
        tuple(sum(x * y for x, y in zip(axis, other)) for other in (b.x_axis, b.y_axis, b.z_axis))
        for axis in (a.x_axis, a.y_axis, a.z_axis)
    )
    # Trace and skew give cosine and sine of the relative rotation angle.
    r0, r1, r2 = relative
    cosine = (r0[0] + r1[1] + r2[2] - 1) / 2
    sine = math.hypot(r2[1] - r1[2], r0[2] - r2[0], r1[0] - r0[1]) / 2
    return math.atan2(sine, cosine)
