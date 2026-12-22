"""Creates tables and brings older QuizFlow databases up to date.

Checked once per process, on the first API request. Additive only: it never
drops a table, a column or a row.
"""
import hashlib
from threading import Lock

from sqlalchemy import inspect, text
from sqlalchemy.exc import OperationalError, ProgrammingError

from .models import Setting, db

_lock = Lock()
VERSION = 1  # raise this when _add_missing_columns changes


def _fingerprint():
    """Changes whenever a table or column is added to the models."""
    columns = sorted(f"{t.name}.{c.name}" for t in db.metadata.tables.values() for c in t.columns)
    return hashlib.sha256(f"{VERSION}:{','.join(columns)}".encode()).hexdigest()


def _up_to_date(fingerprint):
    """One query instead of about twenty, so a new serverless instance answers sooner."""
    try:
        with db.engine.connect() as conn:
            return conn.scalar(db.select(Setting.value).where(Setting.key == "schema")) == fingerprint
    except (OperationalError, ProgrammingError):  # a new or older database has no settings table
        return False


def ensure_schema(app):
    if app.extensions.get("quizflow_schema_ready"):
        return
    with _lock:
        if app.extensions.get("quizflow_schema_ready"):
            return
        fingerprint = _fingerprint()
        if _up_to_date(fingerprint):
            app.extensions["quizflow_schema_ready"] = True
            return
        with db.engine.begin() as conn:
            postgres = conn.dialect.name == "postgresql"
            if postgres:  # several serverless instances may start together
                conn.execute(text("SELECT pg_advisory_xact_lock(774411)"))
            db.metadata.create_all(conn)
            _add_missing_columns(conn, postgres)
            conn.execute(db.delete(Setting).where(Setting.key == "schema"))
            conn.execute(db.insert(Setting).values(key="schema", value=fingerprint))
        app.extensions["quizflow_schema_ready"] = True


def _add_missing_columns(conn, postgres):
    inspector = inspect(conn)
    quote = conn.dialect.identifier_preparer.quote
    added = set()
    for table in db.metadata.sorted_tables:
        existing = {c["name"]: c for c in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in existing:
                continue
            kind = column.type.compile(conn.dialect)
            conn.execute(text(
                f"ALTER TABLE {quote(table.name)} ADD COLUMN {quote(column.name)} {kind}"))
            added.add((table.name, column.name))

        if postgres and table.name == "submissions":
            code = existing.get("access_code")
            if code and (getattr(code["type"], "length", None) or 20) < 20:
                conn.execute(text(
                    "ALTER TABLE submissions ALTER COLUMN access_code TYPE VARCHAR(20)"))

    if ("submissions", "quiz_id") in added:
        # Older submissions only recorded the access code.
        conn.execute(text(
            "UPDATE submissions SET quiz_id = (SELECT q.id FROM quizzes q "
            "WHERE q.quiz_access_code = submissions.access_code) "
            "WHERE access_code IS NOT NULL"))
