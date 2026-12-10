"""Advance one contiguous inference request over multiple worker calls.

A request carries an *acceptance commitment*: the lane mount generation (and
its archived artifact/checksum) resolved when ``open`` was accepted.  Every
later fragment of that request is executed against that exact generation,
even if the lane has since been switched back to the base, upgraded, or the
database was reopened.  Fragment receipts are durable and idempotent; the
final response assembles only fragments that belong to the same commitment,
so two weight generations can never be summed into one delivered result.
"""
from ..catalog.service import name
from ..depot.service import resolve
from ..errors import CommitmentUnavailable, ReceiptConflict
from ..runner.service import Window, run_window
from .storage import init, insert, list_open, load, request_counts


def open_request(db, tag, lane):
    name(tag, "request")
    mount, _, base = resolve(db, lane)
    db.execute(
        "INSERT OR IGNORE INTO inference_requests "
        "(tag,lane,width,admitted,admitted_artifact,admitted_checksum) "
        "VALUES(?,?,?,?,?,?)",
        (tag, lane, base.shape.inputs, mount.generation, mount.artifact, mount.checksum),
    )
    request = load(db, tag)
    if request.lane != lane:
        raise ValueError("request already belongs to another lane")
    return request


def _run_committed(db, request, start, values):
    """Execute a continuation window under the acceptance-time generation."""
    try:
        return run_window(db, request.lane, start, values, generation=request.admitted)
    except (KeyError, ValueError) as exc:
        # The pinned payload is gone or no longer loadable.  Fail recognizably
        # instead of silently executing the lane's current generation and
        # producing a mixed-generation partial sum.
        raise CommitmentUnavailable(
            f"request {request.tag} cannot continue under its accepted weight "
            f"generation {request.admitted}: {exc}",
            details=dict(request=request.tag, lane=request.lane,
                         admitted_generation=request.admitted,
                         admitted_artifact=request.admitted_artifact,
                         cause=str(exc)),
        ) from exc


def append(db, tag, start, values):
    request = load(db, tag)
    window = Window.read(start, values, request.width)
    if window.start < request.progress:
        original = next((part for part in request.chunks if part.lo == window.start), None)
        if original is None or (original.hi, original.values) != (window.stop, window.values):
            raise ValueError("fragment overlaps or revises committed input")
        # A legitimate resend returns the original receipt; it never re-executes
        # or accumulates the fragment a second time.
        return request
    if window.start != request.progress:
        raise ValueError("next fragment must start at the committed input boundary")
    execution = _run_committed(db, request, start, values)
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
    return dict(request=tag, complete=request.complete, commitment=request.commitment(),
                fragments=details,
                matches=all(item["matches"] for item in details))


def reopenable(db, lane):
    """Return open requests for one mounted lane, including an empty queue."""
    mount, _, _ = resolve(db, lane)
    return dict(lane=lane, current=mount.generation, requests=list_open(db, lane))


def _assert_single_commitment(request):
    stray = [
        dict(start=part.lo, generation=part.generation, artifact=part.artifact)
        for part in request.chunks
        if part.generation != request.admitted
        or (request.admitted_artifact is not None and part.artifact != request.admitted_artifact)
    ]
    if stray:
        raise ReceiptConflict(
            f"request {request.tag} contains fragments from more than one accepted weight "
            "semantics; refusing to deliver a mixed-generation result",
            details=dict(request=request.tag, commitment=request.commitment(), fragments=stray),
        )


def response(db, tag):
    """Fetch the final vector through the same consumer contract after process restart."""
    request = load(db, tag)
    if not request.complete:
        raise ValueError("request still awaits activation columns")
    _assert_single_commitment(request)
    wire = request.wire()
    return dict(request=tag, lane=request.lane, result=wire["result"],
                commitment=wire["commitment"],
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
