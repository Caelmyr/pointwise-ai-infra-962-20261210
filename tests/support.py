from unittest import TestCase

from projection_port.experiments import read_case, setup
from projection_port.gateway.contracts import connect
from projection_port.gateway.service import dispatch


class ProjectionCase(TestCase):
    def setUp(self):
        connection = connect(":memory:")
        self.db = connection.__enter__()
        self.addCleanup(connection.__exit__, None, None, None)
        self.case = read_case()
        setup(self.db, self.case)

    def call(self, operation, **payload):
        return dispatch(self.db, operation, payload)

    def prepare(self):
        self.call("ingest", **self.case["job"])
        return self.call("export", job="day-shards", tag="day")

    def overlay(self, tag="overlay"):
        return self.call("supplied-overlay", tag=tag, base="decoder-q", source="vendor",
                         left=[[1], [2], [0], [-1]], right=[[1, 0, 2, -1]])
