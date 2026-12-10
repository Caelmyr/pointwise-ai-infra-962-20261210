"""Structured failures that entry points can report recognizably.

Business code raises :class:`PortError` subclasses with a stable ``code`` so
the CLI and HTTP adapters never have to parse an English message to decide
whether a request can be retried or must be rejected.
"""


class PortError(Exception):
    code = "PORT_ERROR"
    http_status = 400

    def __init__(self, message, *, code=None, http_status=None, details=None):
        super().__init__(message)
        if code is not None:
            self.code = code
        if http_status is not None:
            self.http_status = http_status
        self.details = dict(details or {})

    def wire(self):
        payload = {"error": str(self), "code": self.code}
        payload.update(self.details)
        return payload


class CommitmentUnavailable(PortError):
    """A request's acceptance-time weight payload can no longer continue it."""

    code = "COMMITMENT_UNAVAILABLE"
    http_status = 409


class ReceiptConflict(PortError):
    """Stored fragment receipts cannot be replayed under their recorded payload."""

    code = "RECEIPT_CONFLICT"
    http_status = 409
