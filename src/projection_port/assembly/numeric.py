"""Use exact signed integer arithmetic for a folded checkpoint."""
from ..catalog.service import matrix, name, Shape, vector
from .contracts import Candidate, MAX_COEFFICIENT, MAX_OVERLAY_RANK


def accumulate(shape, terms):
    output = [[0] * shape.inputs for _ in range(shape.outputs)]
    for term in terms:
        if term.scale == 0:
            continue
        for weight, row in zip(term.output, output, strict=True):
            signed_weight = term.scale * weight
            if signed_weight:
                for index, value in enumerate(term.input):
                    row[index] += signed_weight * value
    return tuple(tuple(row) for row in output)


def fold(base, delta):
    return tuple(
        tuple(x + y for x, y in zip(base_row, delta_row, strict=True))
        for base_row, delta_row in zip(base.rows, delta, strict=True)
    )


def unpack(header, body):
    shape = Shape.read(header.get("shape"))
    common = (name(header.get("tag"), "artifact"), name(header.get("base"), "base"),
              name(header.get("base_digest"), "base digest"), shape,
              name(header.get("source"), "artifact source"))
    mode = header.get("format")
    if mode == "dense":
        return Candidate(*common, mode, dense=matrix(body.get("dense"), shape, bound=MAX_COEFFICIENT))
    if mode == "resident-base":
        if body:
            raise ValueError("resident base pointer contains coefficients")
        return Candidate(*common, mode)
    if mode != "overlay":
        raise ValueError("unknown checkpoint format")
    right = body.get("right")
    if not isinstance(right, (list, tuple)) or not 1 <= len(right) <= MAX_OVERLAY_RANK:
        raise ValueError("invalid overlay rank")
    rank = len(right)
    left = matrix(body.get("left"), Shape(shape.outputs, rank), "left factor", MAX_COEFFICIENT)
    right = tuple(vector(row, shape.inputs, "right factor", MAX_COEFFICIENT) for row in right)
    return Candidate(*common, mode, left=left, right=right)


def materialize(candidate, base):
    """Build an inspectable grid in output-by-input order for any stored ABI."""
    if candidate.format == "dense":
        return candidate.dense
    if candidate.format == "resident-base":
        return base.rows
    columns = tuple(zip(*candidate.right, strict=True))
    return tuple(tuple(
        value + sum(left * right for left, right in zip(factors, column, strict=True))
        for value, column in zip(base_row, columns, strict=True)
    ) for base_row, factors in zip(base.rows, candidate.left, strict=True))


def changes(original, replacement, row_start, row_stop, col_start, col_stop):
    grid = []
    for i in range(row_start, row_stop):
        for j in range(col_start, col_stop):
            before, after = original[i][j], replacement[i][j]
            if before != after:
                grid.append(dict(output=i, input=j, before=before, after=after))
    return grid
