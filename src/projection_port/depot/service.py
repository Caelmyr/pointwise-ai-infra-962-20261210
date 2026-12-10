"""Release checkpoints only to lanes that can actually load them."""
from ..catalog.service import integer, list_lanes, read_base, read_lane
from .contracts import Mount
from .storage import archives_for_base, download, fetch, history, init, persist, recall


def compatible(db, lane, archive):
    artifact = archive.candidate
    base = read_base(db, artifact.base)
    if artifact.shape != lane.shape or artifact.shape != base.shape:
        raise ValueError("checkpoint shape differs from lane or base")
    if base.digest != artifact.base_digest:
        raise ValueError("checkpoint base digest differs from catalog")
    if artifact.format == "overlay" and artifact.rank > lane.overlay_slots:
        raise ValueError("lane cannot load this overlay rank")
    return base


def mount(db, lane_tag, tag, expected=None):
    lane = read_lane(db, lane_tag)
    archive = fetch(db, tag)
    compatible(db, lane, archive)
    current = recall(db, lane_tag)
    generation = current.generation if current is not None else 0
    if expected is not None:
        integer(expected, "expected generation", 0, 2**63 - 1)
        if expected != generation:
            raise ValueError("lane mount has changed")
    if current is not None and current.checksum == archive.checksum:
        return current
    selected = Mount(lane_tag, generation + 1, tag, archive.checksum)
    db.execute("INSERT INTO layer_mounts VALUES(?,?,?,?)", (
        selected.lane, selected.generation, selected.artifact, selected.checksum,
    ))
    return selected


def lane_history(db, lane_tag):
    lane = read_lane(db, lane_tag)
    return history(db, lane.tag)


def resolve(db, lane_tag, generation=None):
    lane = read_lane(db, lane_tag)
    selected = recall(db, lane.tag, generation)
    if selected is None:
        raise KeyError("lane has no such mounted generation")
    archive = fetch(db, selected.artifact)
    if archive.checksum != selected.checksum:
        raise ValueError("mounted content differs from release record")
    base = compatible(db, lane, archive)
    return selected, archive, base


def availability(db, tag):
    """Report which lanes could activate this artifact without changing their mounts."""
    archive = fetch(db, tag)
    items = []
    for profile in list_lanes(db):
        lane = read_lane(db, profile["lane"])
        current = recall(db, lane.tag)
        reason = None
        try:
            compatible(db, lane, archive)
        except ValueError as exc:
            reason = str(exc)
        items.append(dict(profile, eligible=(reason is None), reason=reason,
                          current=current.wire() if current else None))
    return dict(archive.wire(), lanes=items)


def restore(db, lane, generation, expected=None):
    """Activate a historical payload while keeping a monotonic deployment history."""
    integer(generation, "historical generation", 1, 2**63 - 1)
    version, _, _ = resolve(db, lane, generation)
    return mount(db, lane, version.artifact, expected)


def deployment_inventory(db, tag):
    """Find workers actively consuming a candidate and the workers that once consumed it."""
    archive = fetch(db, tag)
    lanes = []
    for values in list_lanes(db):
        previous = history(db, values["lane"])
        if not previous:
            continue
        generations = [mount["generation"] for mount in previous if mount["checksum"] == archive.checksum]
        if generations:
            lanes.append(dict(lane=values["lane"], generations=generations,
                              active=(generations[-1] == previous[-1]["generation"])))
    return dict(archive.wire(), lanes=lanes)
