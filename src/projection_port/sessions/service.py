"""Advance one contiguous inference request over multiple worker calls."""
from ..catalog.service import name
from ..depot.service import resolve
from ..runner.service import Window, run_window
from .storage import init, insert, list_open, load, request_counts


def open_request(db, tag, lane):
    name(tag, "request")
    mount, _, base = resolve(db, lane)
    db.execute("INSERT OR IGNORE INTO inference_requests VALUES(?,?,?,?)", (
        tag, lane, base.shape.inputs, mount.generation,
    ))
    request = load(db, tag)
    if request.lane != lane:
        raise ValueError("request already belongs to another lane")
    return request


def append(db, tag, start, values):
    request = load(db, tag)
    window = Window.read(start, values, request.width)
    if window.start < request.progress:
        original = next((part for part in request.chunks if part.lo == window.start), None)
        if original is None or (original.hi, original.values) != (window.stop, window.values):
            raise ValueError("fragment overlaps or revises committed input")
        return request
    if window.start != request.progress:
        raise ValueError("next fragment must start at the committed input boundary")
    execution = run_window(db, request.lane, start, values)
    insert(db, tag, execution)
    return load(db, tag)


def recheck(db, tag):
    """Audit fragments individually from the precise payload that executed them."""
    request = load(db, tag)
    details = []
    for chunk in request.chunks:
        current = run_window(db, request.lane, chunk.lo, chunk.values, generation=chunk.generation)
        details.append(dict(start=chunk.lo, stop=chunk.hi, generation=chunk.generation,
                            artifact=chunk.artifact, replayed=list(current.result),
                            matches=current.result == chunk.sums and current.mount.artifact == chunk.artifact))
    return dict(request=tag, complete=request.complete, fragments=details,
                matches=all(item["matches"] for item in details))


def reopenable(db, lane):
    """Return open requests for one mounted lane, including an empty queue."""
    mount, _, _ = resolve(db, lane)
    return dict(lane=lane, current=mount.generation, requests=list_open(db, lane))


def response(db, tag):
    """Fetch the final vector through the same consumer contract after process restart."""
    request = load(db, tag)
    if not request.complete:
        raise ValueError("request still awaits activation columns")
    wire = request.wire()
    return dict(request=tag, lane=request.lane, result=wire["result"],
                coverage=[[part.lo, part.hi] for part in request.chunks],
                executions=[dict(generation=part.generation, artifact=part.artifact) for part in request.chunks])


def progress_counts(db, lane):
    resolve(db, lane)
    return request_counts(db, lane)


def locate_fragment(db, tag, start):
    """Locate the committed execution covering an activation coordinate."""
    from ..catalog.service import integer

    request = load(db, tag)
    integer(start, "activation coordinate", 0, request.width - 1)
    for chunk in request.chunks:
        if chunk.lo <= start < chunk.hi:
            index = start - chunk.lo
            return dict(request=tag, committed=True, coordinate=start, activation=chunk.values[index],
                        fragment=chunk.wire())
    return dict(request=tag, committed=False, coordinate=start, progress=request.progress)
