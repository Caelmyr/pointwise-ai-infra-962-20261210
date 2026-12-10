"""Reference inference kernels with an explicit input-column window."""
from .contracts import Execution


def dot(coefficients, values):
    return sum(coefficient * value for coefficient, value in zip(coefficients, values, strict=True))


def dense_part(rows, window):
    return tuple(dot(row[window.start:window.stop], window.values) for row in rows)


def overlay_part(base, left, right, window):
    middle = dense_part(right, window)
    original = dense_part(base, window)
    return tuple(value + dot(row, middle) for value, row in zip(original, left, strict=True))


def execute(mount, candidate, base, window):
    if not 0 <= window.start < window.stop <= candidate.shape.inputs:
        raise ValueError("activation window exceeds mounted input width")
    if candidate.format == "overlay":
        output = overlay_part(base.rows, candidate.left, candidate.right, window)
    elif candidate.format == "resident-base":
        return base_execution(mount, base, window)
    elif candidate.format == "dense":
        output = dense_part(candidate.dense, window)
    else:
        raise ValueError("cannot run unknown kernel format")
    return Execution(mount, window, output, candidate.format, candidate.words, base.tag, base.digest)


def base_execution(mount, base, window):
    projected = dense_part(base.rows, window)
    return Execution(mount, window, projected, "resident-base", 0, base.tag, base.digest)


def split_sum(parts, width):
    """Combine outputs from contiguous partitions for a full input vector."""
    edge = 0
    for result in parts:
        if result.window.start != edge:
            raise ValueError("execution results do not cover contiguous input columns")
        edge = result.window.stop
    if edge != width or not parts:
        raise ValueError("execution results do not cover the input width")
    return [sum(words) for words in zip(*(item.result for item in parts), strict=True)]
