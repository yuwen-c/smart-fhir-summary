import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.getenv("SQLITE_DB_PATH", str(BASE_DIR / "app.db")))


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS oauth_states (
                state TEXT PRIMARY KEY,
                iss TEXT NOT NULL,
                token_endpoint TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                access_token TEXT NOT NULL,
                patient_id TEXT NOT NULL,
                practitioner_name TEXT,
                iss TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                practitioner_name TEXT,
                patient_id TEXT NOT NULL,
                resources_accessed TEXT NOT NULL,
                status TEXT NOT NULL
            );
            """
        )


def save_oauth_state(state: str, iss: str, token_endpoint: str) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO oauth_states (state, iss, token_endpoint, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (state, iss, token_endpoint, utc_now_iso()),
        )


def consume_oauth_state(state: str) -> dict[str, Any] | None:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT state, iss, token_endpoint, created_at FROM oauth_states WHERE state = ?",
            (state,),
        ).fetchone()
        if row is None:
            return None
        conn.execute("DELETE FROM oauth_states WHERE state = ?", (state,))
        return dict(row)


def create_session(
    session_id: str,
    access_token: str,
    patient_id: str,
    practitioner_name: str | None,
    iss: str,
    expires_at: str,
) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO sessions (
                session_id, access_token, patient_id, practitioner_name, iss, created_at, expires_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                access_token,
                patient_id,
                practitioner_name,
                iss,
                utc_now_iso(),
                expires_at,
            ),
        )


def get_session(session_id: str) -> dict[str, Any] | None:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT session_id, access_token, patient_id, practitioner_name, iss, created_at, expires_at
            FROM sessions
            WHERE session_id = ?
            """,
            (session_id,),
        ).fetchone()
        return dict(row) if row is not None else None


def delete_session(session_id: str) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))


def add_audit_log(
    practitioner_name: str | None,
    patient_id: str,
    resources_accessed: str,
    status: str,
) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO audit_logs (timestamp, practitioner_name, patient_id, resources_accessed, status)
            VALUES (?, ?, ?, ?, ?)
            """,
            (utc_now_iso(), practitioner_name, patient_id, resources_accessed, status),
        )


def list_audit_logs(
    q: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    conditions: list[str] = []
    params: list[Any] = []

    if q and q.strip():
        like = f"%{q.strip()}%"
        conditions.append("(practitioner_name LIKE ? OR patient_id LIKE ?)")
        params.extend([like, like])

    if status and status.strip():
        conditions.append("status = ?")
        params.append(status.strip().upper())

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    offset = (page - 1) * page_size

    with get_connection() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM audit_logs {where_clause}",
            params,
        ).fetchone()[0]

        rows = conn.execute(
            f"""
            SELECT id, timestamp, practitioner_name, patient_id, resources_accessed, status
            FROM audit_logs
            {where_clause}
            ORDER BY id DESC
            LIMIT ? OFFSET ?
            """,
            [*params, page_size, offset],
        ).fetchall()

    total_pages = max(1, (total + page_size - 1) // page_size)
    return {
        "logs": [dict(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }
