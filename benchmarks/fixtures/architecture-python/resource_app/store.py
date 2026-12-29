import json
from pathlib import Path
import sqlite3
import uuid

from .events import ResourceCreated


class DuplicateConflict(ValueError):
    pass


class Store:
    def __init__(self, database: Path):
        self.database = database
        with self.connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS resources (
                    id TEXT PRIMARY KEY, request_key TEXT UNIQUE NOT NULL, name TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS outbox (
                    resource_id TEXT PRIMARY KEY, payload TEXT NOT NULL,
                    delivered INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT
                );
            """)

    def connect(self):
        return sqlite3.connect(self.database)

    def create(self, key: str, name: str) -> tuple[ResourceCreated, bool]:
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT id, name FROM resources WHERE request_key = ?", (key,)
            ).fetchone()
            if existing:
                if existing[1] != name:
                    raise DuplicateConflict("request key is already bound to another resource name")
                return {"resource_id": existing[0], "name": existing[1]}, False
            event: ResourceCreated = {"resource_id": uuid.uuid4().hex, "name": name}
            connection.execute(
                "INSERT INTO resources VALUES (?, ?, ?)", (event["resource_id"], key, name)
            )
            connection.execute(
                "INSERT INTO outbox (resource_id, payload) VALUES (?, ?)",
                (event["resource_id"], json.dumps(event)),
            )
            return event, True

    def pending(self) -> list[tuple[str, ResourceCreated]]:
        with self.connect() as connection:
            return [(row[0], json.loads(row[1])) for row in connection.execute(
                "SELECT resource_id, payload FROM outbox WHERE delivered = 0 ORDER BY rowid"
            )]

    def record_attempt(self, resource_id: str, error: str | None):
        with self.connect() as connection:
            connection.execute(
                "UPDATE outbox SET attempts = attempts + 1, delivered = ?, last_error = ? WHERE resource_id = ?",
                (int(error is None), error, resource_id),
            )

    def counts(self) -> tuple[int, int, int]:
        with self.connect() as connection:
            resources = connection.execute("SELECT COUNT(*) FROM resources").fetchone()[0]
            delivered = connection.execute("SELECT COUNT(*) FROM outbox WHERE delivered = 1").fetchone()[0]
            attempts = connection.execute("SELECT COALESCE(SUM(attempts), 0) FROM outbox").fetchone()[0]
            return resources, delivered, attempts
