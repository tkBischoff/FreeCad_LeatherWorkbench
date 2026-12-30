"""Place explicitly assigned rigid fold regions; do not split flat geometry."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .paths import Line, Point
from .transforms import RigidTransform, Vector3


@dataclass(frozen=True)
class FoldHinge:
    parent_id: str
    child_id: str
    line: Line
    angle: float


@dataclass(frozen=True)
class PlacedRegion:
    pose: RigidTransform
    marks: dict[str, Vector3]


def place_fold_regions(
    regions: Mapping[str, Mapping[str, Point]],
    hinges: Sequence[FoldHinge],
    *,
    anchor_id: str,
    anchor: RigidTransform,
) -> dict[str, PlacedRegion]:
    """Place an anchored tree with hinges and named marks in shared, flat XY."""
    if anchor_id not in regions or any(not name.strip() for name in regions):
        raise ValueError(f"Unknown anchor {anchor_id!r} or blank fold region ID")
    children: dict[str, list[FoldHinge]] = {region: [] for region in regions}
    assigned = {anchor_id}
    for hinge in hinges:
        if hinge.parent_id not in regions or hinge.child_id not in regions:
            raise ValueError(
                f"Unknown fold region in hinge {hinge.parent_id!r} to {hinge.child_id!r}"
            )
        if hinge.child_id in assigned:
            raise ValueError(f"Fold region {hinge.child_id!r} is anchored or already has a parent")
        assigned.add(hinge.child_id)
        children[hinge.parent_id].append(hinge)
    if missing := regions.keys() - assigned:
        raise ValueError(f"Fold regions missing a parent: {', '.join(sorted(missing))}")

    poses = {anchor_id: anchor}
    pending = [anchor_id]
    while pending:
        parent = pending.pop()
        for hinge in children[parent]:
            rotation = RigidTransform.around_axis(
                (*hinge.line.start, 0), (*hinge.line.end, 0), angle=hinge.angle
            )
            poses[hinge.child_id] = poses[parent].compose(rotation)
            pending.append(hinge.child_id)
    if cyclic := regions.keys() - poses.keys():
        raise ValueError(
            f"Cyclic fold parentage prevents placement of: {', '.join(sorted(cyclic))}"
        )

    return {
        region: PlacedRegion(
            pose,
            {mark_id: pose.apply_point((*point, 0)) for mark_id, point in regions[region].items()},
        )
        for region, pose in poses.items()
    }
