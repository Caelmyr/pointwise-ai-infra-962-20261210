"""Fetch the actual archived operator for inference and base-only requests."""
from ..catalog.service import name, read_probe, vector
from ..depot.service import resolve
from .contracts import Window, compare
from .kernels import execute, split_sum


def run_window(db, lane, start, values, generation=None):
    selected, stored, base = resolve(db, lane, generation)
    window = Window.read(start, values, base.shape.inputs)
    return execute(selected, stored.candidate, base, window)


def evaluate(db, document):
    lane = name(document.get("lane"), "lane")
    selected, stored, base = resolve(db, lane)
    values = vector(document.get("values"), base.shape.inputs, "complete activation")
    window = Window.read(0, values, base.shape.inputs)
    return execute(selected, stored.candidate, base, window)


def audit_windows(db, lane, values, ranges):
    """Evaluate a static generation in caller-supplied chunks for kernel diagnostics."""
    selected, stored, base = resolve(db, lane)
    payload = vector(values, base.shape.inputs, "complete activation")
    windows = []
    cursor = 0
    for stop in ranges:
        window = Window.read(cursor, payload[cursor:stop], base.shape.inputs)
        if window.stop != stop:
            raise ValueError("invalid diagnostic cut")
        windows.append(execute(selected, stored.candidate, base, window))
        cursor = stop
    rows = split_sum(windows, len(payload))
    return dict(lane=lane, generation=selected.generation, result=rows,
                windows=[window.wire() for window in windows])


def batch(db, lane, rows):
    """Resolve once per inference microbatch, then evaluate independent activations."""
    if not isinstance(rows, list) or not 1 <= len(rows) <= 2048:
        raise ValueError("expected 1 through 2048 activations")
    selected, stored, base = resolve(db, lane)
    results = []
    for values in rows:
        values = vector(values, base.shape.inputs, "complete activation")
        window = Window.read(0, values, base.shape.inputs)
        results.append(execute(selected, stored.candidate, base, window).wire()["result"])
    return dict(selected.wire(), format=stored.candidate.format,
                coefficient_words=stored.candidate.words, result=results)


def run_probe(db, lane, probe_tag):
    selected, stored, base = resolve(db, lane)
    probe = read_probe(db, base.tag, probe_tag)
    window = Window.read(0, probe.activation, base.shape.inputs)
    actual = execute(selected, stored.candidate, base, window)
    offsets = []
    for column, (observed, expected) in enumerate(zip(actual.result, probe.expected, strict=True)):
        if observed != expected:
            offsets.append(dict(output=column, observed=observed, expected=expected))
    return dict(actual.wire(), probe=probe.tag, matches=(not offsets), offsets=offsets)


def column(db, lane, index):
    """Feed a unit pulse through the actual selected kernel."""
    selected, stored, base = resolve(db, lane)
    window = Window.read(index, [1], base.shape.inputs)
    return execute(selected, stored.candidate, base, window).wire()


def compare_lanes(db, values, first, second):
    """Compare inference products while retaining each kernel's execution receipt."""
    left = evaluate(db, dict(lane=first, values=values))
    right = evaluate(db, dict(lane=second, values=values))
    delta = compare(left, right)
    return dict(first=left.wire(), second=right.wire(), delta=delta)


def conservation(db, document):
    """Read out full and windowed execution for a single currently mounted operator."""
    lane = name(document.get("lane"), "lane")
    draft = document.get("cuts")
    if not isinstance(draft, list) or any(type(stop) is not int for stop in draft):
        raise ValueError("cuts must be a list of input column counts")
    full = evaluate(db, document)
    divided = audit_windows(db, lane, document.get("values"), draft)
    return dict(full=full.wire(), divided=divided, exact=(list(full.result) == divided["result"]))


def calibration_columns(context, candidate, base):
    """Apply unit activations in column order, with the same kernel used for inference."""
    return tuple(
        execute(context, candidate, base, Window.read(index, [1], base.shape.inputs)).result
        for index in range(base.shape.inputs)
    )


def batch_delta(db, first, second, rows):
    """Compare two lanes across a repeatable set of independent worker inputs."""
    left = batch(db, first, rows)
    right = batch(db, second, rows)
    differences = []
    for example, (a, b) in enumerate(zip(left["result"], right["result"], strict=True)):
        if len(a) != len(b):
            raise ValueError("lanes do not have comparable output signatures")
        if a != b:
            differences.append(dict(index=example, first=a, second=b))
    return dict(first={key: value for key, value in left.items() if key != "result"},
                second={key: value for key, value in right.items() if key != "result"},
                examples=len(rows), differences=differences)
