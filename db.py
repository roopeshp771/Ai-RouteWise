import json
import sqlite3
from pathlib import Path
from typing import TypedDict


DB_PATH = Path(__file__).with_name("routewise.db")
RouteSeed = tuple[str, str, str, str, str, int, int, int, str, str]


class RouteRecord(TypedDict):
    id: int
    route_name: str
    transport_mode: str
    corridor_key: str
    travel_time_min: int
    cost_inr: int
    transfers: int
    steps_json: str


class ComparisonRecord(TypedDict):
    origin: str
    destination: str
    priority: str
    recommended_route_id: int
    reason: str
    created_at: str


class ChatRecord(TypedDict):
    id: int
    session_id: str
    role: str
    message: str
    source_docs: str
    created_at: str


SAMPLE_ROUTES: tuple[RouteSeed, ...] = (
    (
        "Central Station",
        "Tech Park",
        "Metro Blue Line + Shuttle CS-1",
        "Metro + Shuttle",
        "blue_line",
        30,
        35,
        1,
        json.dumps(
            [
                "Board the Blue Line Metro at Central Station.",
                "Exit at Knowledge Hub and board Campus Shuttle CS-1.",
                "Alight at Tech Park Main Gate.",
            ]
        ),
        "Fast sample route using the metro and campus shuttle.",
    ),
    (
        "Central Station",
        "Tech Park",
        "Express Bus B-101 Direct",
        "Express Bus",
        "express_corridor",
        42,
        25,
        0,
        json.dumps(
            [
                "Board Express Bus B-101 at Central Station.",
                "Alight at Tech Park Main Gate.",
            ]
        ),
        "Direct sample express bus route with no transfers.",
    ),
    (
        "Central Station",
        "Tech Park",
        "City Bus B-204 + Shuttle CS-1",
        "City Bus + Shuttle",
        "city_bus_corridor",
        55,
        15,
        1,
        json.dumps(
            [
                "Board City Bus B-204 at Central Station.",
                "Transfer at Knowledge Hub to Campus Shuttle CS-1.",
                "Alight at Tech Park Main Gate.",
            ]
        ),
        "Lowest-fare sample route using a city bus and campus shuttle.",
    ),
    (
        "University Campus",
        "City Museum",
        "Green Line Metro to City Museum",
        "Metro",
        "green_line",
        24,
        28,
        0,
        json.dumps(
            [
                "Board the Green Line Metro at University Campus.",
                "Exit at City Museum Station.",
            ]
        ),
        "Sample metro route between the university and museum.",
    ),
    (
        "City Museum",
        "Botanical Garden",
        "City Bus B-310 Direct",
        "City Bus",
        "museum_corridor",
        35,
        20,
        0,
        json.dumps(
            [
                "Board City Bus B-310 outside City Museum.",
                "Alight at the Botanical Garden entrance.",
            ]
        ),
        "Sample direct city bus route between two public landmarks.",
    ),
    (
        "University Campus",
        "Tech Park",
        "Campus Shuttle CS-1 Direct",
        "Campus Shuttle",
        "campus_shuttle",
        18,
        10,
        0,
        json.dumps(
            [
                "Board Campus Shuttle CS-1 at University Campus.",
                "Alight at Tech Park Main Gate.",
            ]
        ),
        "Sample direct campus shuttle route.",
    ),
)


def _connect_db() -> sqlite3.Connection:
    """Open the project database with row names and foreign keys enabled."""
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db() -> None:
    """Create the four application tables if they do not already exist."""
    connection = _connect_db()
    try:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS routes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                origin TEXT NOT NULL,
                destination TEXT NOT NULL,
                route_name TEXT NOT NULL,
                transport_mode TEXT NOT NULL,
                corridor_key TEXT NOT NULL,
                travel_time_min INTEGER NOT NULL,
                cost_inr INTEGER NOT NULL,
                transfers INTEGER NOT NULL,
                steps_json TEXT NOT NULL,
                notes TEXT DEFAULT '',
                UNIQUE (origin, destination, route_name)
            );

            CREATE TABLE IF NOT EXISTS route_comparisons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                origin TEXT NOT NULL,
                destination TEXT NOT NULL,
                priority TEXT NOT NULL,
                recommended_route_id INTEGER NOT NULL,
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (recommended_route_id) REFERENCES routes(id)
            );

            CREATE TABLE IF NOT EXISTS chat_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                message TEXT NOT NULL,
                source_docs TEXT DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS tool_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                origin TEXT NOT NULL,
                destination TEXT NOT NULL,
                selected_route_id INTEGER,
                traffic_summary TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (selected_route_id) REFERENCES routes(id)
            );
            """
        )
        connection.commit()
    finally:
        connection.close()


def seed_routes() -> int:
    """Insert the sample routes once and return the total number of routes."""
    init_db()
    connection = _connect_db()
    try:
        connection.executemany(
            """
            INSERT OR IGNORE INTO routes (
                origin,
                destination,
                route_name,
                transport_mode,
                corridor_key,
                travel_time_min,
                cost_inr,
                transfers,
                steps_json,
                notes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            SAMPLE_ROUTES,
        )
        row = connection.execute(
            "SELECT COUNT(*) FROM routes"
        ).fetchone()
        if row is None:
            raise RuntimeError("Could not count the seeded routes.")
        connection.commit()
        return int(row[0])
    finally:
        connection.close()


def get_routes(origin: str, destination: str) -> list[RouteRecord]:
    """Fetch routes for one journey, ignoring differences in letter case."""
    connection = _connect_db()
    try:
        rows = connection.execute(
            """
            SELECT
                id,
                route_name,
                transport_mode,
                corridor_key,
                travel_time_min,
                cost_inr,
                transfers,
                steps_json
            FROM routes
            WHERE origin = ? COLLATE NOCASE AND destination = ? COLLATE NOCASE
            ORDER BY id
            """,
            (origin.strip(), destination.strip()),
        ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "route_name": str(row["route_name"]),
                "transport_mode": str(row["transport_mode"]),
                "corridor_key": str(row["corridor_key"]),
                "travel_time_min": int(row["travel_time_min"]),
                "cost_inr": int(row["cost_inr"]),
                "transfers": int(row["transfers"]),
                "steps_json": str(row["steps_json"]),
            }
            for row in rows
        ]
    finally:
        connection.close()


def save_comparison(
    origin: str,
    destination: str,
    priority: str,
    recommended_route_id: int,
    reason: str,
) -> None:
    """Save one route comparison using bound SQL parameters."""
    connection = _connect_db()
    try:
        connection.execute(
            """
            INSERT INTO route_comparisons (
                origin,
                destination,
                priority,
                recommended_route_id,
                reason
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (origin, destination, priority, recommended_route_id, reason),
        )
        connection.commit()
    finally:
        connection.close()


def get_recent_comparisons(limit: int = 10) -> list[ComparisonRecord]:
    """Return the newest route comparisons first."""
    if limit < 1:
        raise ValueError("Limit must be at least 1.")

    connection = _connect_db()
    try:
        rows = connection.execute(
            """
            SELECT origin, destination, priority, recommended_route_id, reason, created_at
            FROM route_comparisons
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            {
                "origin": str(row["origin"]),
                "destination": str(row["destination"]),
                "priority": str(row["priority"]),
                "recommended_route_id": int(row["recommended_route_id"]),
                "reason": str(row["reason"]),
                "created_at": str(row["created_at"]),
            }
            for row in rows
        ]
    finally:
        connection.close()


def save_chat_message(
    session_id: str,
    role: str,
    message: str,
    source_docs: str = "",
) -> None:
    """Save one user or assistant chat message."""
    if role not in {"user", "assistant"}:
        raise ValueError("Chat role must be 'user' or 'assistant'.")

    connection = _connect_db()
    try:
        connection.execute(
            """
            INSERT INTO chat_history (session_id, role, message, source_docs)
            VALUES (?, ?, ?, ?)
            """,
            (session_id, role, message, source_docs),
        )
        connection.commit()
    finally:
        connection.close()


def save_tool_log(
    session_id: str,
    tool_name: str,
    origin: str,
    destination: str,
    selected_route_id: int,
    traffic_summary: str,
) -> None:
    """Save one traffic tool execution with parameterized values."""
    connection = _connect_db()
    try:
        connection.execute(
            """
            INSERT INTO tool_logs (
                session_id,
                tool_name,
                origin,
                destination,
                selected_route_id,
                traffic_summary
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                tool_name,
                origin,
                destination,
                selected_route_id,
                traffic_summary,
            ),
        )
        connection.commit()
    finally:
        connection.close()


def get_chat_history(session_id: str, limit: int = 100) -> list[ChatRecord]:
    """Return the latest messages for a session in conversation order."""
    if limit < 1:
        raise ValueError("Limit must be at least 1.")

    connection = _connect_db()
    try:
        rows = connection.execute(
            """
            SELECT id, session_id, role, message, source_docs, created_at
            FROM chat_history
            WHERE session_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (session_id, limit),
        ).fetchall()
        messages = [
            {
                "id": int(row["id"]),
                "session_id": str(row["session_id"]),
                "role": str(row["role"]),
                "message": str(row["message"]),
                "source_docs": str(row["source_docs"]),
                "created_at": str(row["created_at"]),
            }
            for row in rows
        ]
        messages.reverse()
        return messages
    finally:
        connection.close()


if __name__ == "__main__":
    total_routes = seed_routes()
    print(f"Sample routes in database: {total_routes}")
    print(f"Database file: {DB_PATH}")
