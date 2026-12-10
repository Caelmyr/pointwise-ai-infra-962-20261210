"""Canonical lossless integer factorization of the precise update matrix.

A training release must be judged on the *net* update matrix ``Delta`` that
all effective replica contributions define together: opposing rank-one
contributions cancel across shards, identical revisions delivered by several
replicas count once, and the slot decision is the factor rank of the combined
matrix -- never the number of shards, terms, row/column totals or a single
probe.

The factorization below is an exact integer rank factorization with exactly
``rank_Q(Delta)`` factor columns.  It reduces the matrix with unimodular
integer row operations built from extended-gcd pair merges, keeps the echelon
rows as the right factors, and inverts the recorded transformation (its
determinant is +/-1, so the inverse is integral) to obtain the left factors.
The result is deterministic for a given matrix, hence identical whenever the
same effective contribution set is reordered, resent or repartitioned.
"""
from fractions import Fraction

from ..assembly.contracts import Candidate, MAX_COEFFICIENT, MAX_OVERLAY_RANK
from ..catalog.service import Shape, integer


def extended_gcd(a, b):
    """Return ``(g, x, y)`` with ``x*a + y*b = g = gcd(a, b)`` for non-negative a,b."""
    old_r, r = a, b
    old_s, s = 1, 0
    old_t, t = 0, 1
    while r:
        q = old_r // r
        old_r, r = r, old_r - q * r
        old_s, s = s, old_s - q * s
        old_t, t = t, old_t - q * t
    return old_r, old_s, old_t


def integer_rank_factor(matrix):
    """Return ``(left, right)`` integer tuples with ``matrix == left @ right``.

    ``left`` is ``outputs x r`` and ``right`` is ``r x inputs`` where ``r`` is
    the rational rank of ``matrix`` (``r == 0`` for the zero matrix).  Every
    coefficient is a Python signed integer and the decomposition is verified
    before returning.
    """
    rows = len(matrix)
    cols = len(matrix[0]) if rows else 0
    work = [list(map(int, row)) for row in matrix]
    # coeff[i] is the original-row combination currently stored in work[i].
    coeff = [[1 if i == j else 0 for j in range(rows)] for i in range(rows)]

    pivot = 0
    for col in range(cols):
        if pivot >= rows:
            break
        if work[pivot][col] == 0:
            swap = next((k for k in range(pivot + 1, rows) if work[k][col] != 0), None)
            if swap is None:
                continue
            work[pivot], work[swap] = work[swap], work[pivot]
            coeff[pivot], coeff[swap] = coeff[swap], coeff[pivot]

        for k in range(pivot + 1, rows):
            x = work[pivot][col]
            y = work[k][col]
            if y == 0:
                continue
            g, a, b = extended_gcd(abs(x), abs(y))
            sx = 1 if x >= 0 else -1
            sy = 1 if y >= 0 else -1
            u, v = a * sx, b * sy  # u*x + v*y == g
            pivot_row = work[pivot][:]
            partner_row = work[k][:]
            pivot_coeff = coeff[pivot][:]
            partner_coeff = coeff[k][:]
            # Unimodular pair transform (determinant exactly 1):
            #   new pivot  = u*row_p + v*row_k      (column value g)
            #   new partner = -(y/g)*row_p + (x/g)*row_k  (column value 0)
            work[pivot] = [u * pivot_row[j] + v * partner_row[j] for j in range(cols)]
            work[k] = [
                -(y // g) * pivot_row[j] + (x // g) * partner_row[j]
                for j in range(cols)
            ]
            coeff[pivot] = [u * pivot_coeff[j] + v * partner_coeff[j] for j in range(rows)]
            coeff[k] = [
                -(y // g) * pivot_coeff[j] + (x // g) * partner_coeff[j]
                for j in range(rows)
            ]

        if work[pivot][col] != 0:
            pivot += 1

    rank = pivot
    right = tuple(tuple(work[k]) for k in range(rank))

    # coeff is the unimodular transform C with work[:] == C * matrix.
    # Invert C over Fractions; because det(C) == +/-1 the inverse is integral.
    augmented = [
        [Fraction(coeff[i][j]) for j in range(rows)]
        + [Fraction(1 if i == j else 0) for j in range(rows)]
        for i in range(rows)
    ]
    for col in range(rows):
        chosen = next(i for i in range(col, rows) if augmented[i][col] != 0)
        augmented[col], augmented[chosen] = augmented[chosen], augmented[col]
        divisor = augmented[col][col]
        augmented[col] = [value / divisor for value in augmented[col]]
        for i in range(rows):
            if i == col or augmented[i][col] == 0:
                continue
            factor = augmented[i][col]
            augmented[i] = [
                augmented[i][j] - factor * augmented[col][j] for j in range(2 * rows)
            ]
    inverse = [[int(augmented[i][rows + j]) for j in range(rows)] for i in range(rows)]
    left = tuple(tuple(inverse[i][k] for k in range(rank)) for i in range(rows))

    for i in range(rows):
        for j in range(cols):
            observed = sum(left[i][k] * right[k][j] for k in range(rank))
            if observed != matrix[i][j]:
                raise ValueError("internal error: canonical factor decomposition failed exact check")
    return left, right


def build_overlay_candidate(tag, base, ledger_digest, delta):
    """Encode the net delta as the release's single overlay artifact.

    The candidate is re-parsed through the same ABI validation as operator
    supplied factor packages, so rank and coefficient limits are enforced.
    Returns the validated :class:`Candidate` (caller persists it).
    """
    shape = base.shape
    left, right = integer_rank_factor(delta)
    rank = len(right)
    if rank == 0:
        raise ValueError("zero update has no overlay factor columns; use the base payload")
    if rank > MAX_OVERLAY_RANK:
        raise ValueError(f"exact update needs rank {rank} beyond overlay rank limit {MAX_OVERLAY_RANK}")
    for row in left:
        for word in row:
            integer(word, "left factor coefficient", -MAX_COEFFICIENT, MAX_COEFFICIENT)
    for row in right:
        for word in row:
            integer(word, "right factor coefficient", -MAX_COEFFICIENT, MAX_COEFFICIENT)
    candidate = Candidate(
        tag=tag,
        base=base.tag,
        base_digest=base.digest,
        shape=Shape(shape.outputs, shape.inputs),
        source=ledger_digest,
        format="overlay",
        left=left,
        right=right,
    )
    # Round-trip through the archived-payload parser to validate the contract.
    from ..assembly.numeric import unpack

    return unpack(candidate.identity(), candidate.payload())
