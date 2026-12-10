"""Service connection rules shared by the CLI and HTTP adapter."""
from contextlib import contextmanager
import sqlite3

from ..catalog import service as catalog
from ..certification import service as certification
from ..contributions import service as contributions
from ..depot import service as depot
from ..release import service as release
from ..sessions import service as sessions

MAX_BODY = 8 * 1024 * 1024


@contextmanager
def connect(path):
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        for module in (catalog, contributions, depot, sessions, certification, release):
            module.init(db)
        yield db
    finally:
        db.close()


@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise
