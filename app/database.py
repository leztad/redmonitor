import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "monitor.db"


def get_connection():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def column_exists(conn, table_name: str, column_name: str) -> bool:
    columns = [row[1] for row in conn.execute(f"PRAGMA table_info({table_name})")]
    return column_name in columns


def init_db():
    conn = get_connection()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                host TEXT NOT NULL,
                type TEXT DEFAULT 'host',
                check_type TEXT DEFAULT 'http',
                snmp_community TEXT DEFAULT 'public',
                warning_threshold REAL DEFAULT 150,
                critical_threshold REAL DEFAULT 300,
                enabled INTEGER DEFAULT 1,
                status TEXT DEFAULT 'unknown',
                latency REAL DEFAULT 0,
                last_check TEXT DEFAULT CURRENT_TIMESTAMP,
                last_error TEXT,
                UNIQUE(name, host)
            );

            CREATE TABLE IF NOT EXISTS checks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id INTEGER NOT NULL,
                check_type TEXT NOT NULL,
                status TEXT NOT NULL,
                response_time REAL DEFAULT 0,
                detail TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(device_id) REFERENCES devices(id)
            );

            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id INTEGER NOT NULL,
                level TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                resolved_at TEXT,
                acknowledged INTEGER DEFAULT 0,
                FOREIGN KEY(device_id) REFERENCES devices(id)
            );
            """
        )

        if not column_exists(conn, "devices", "check_type"):
            conn.execute("ALTER TABLE devices ADD COLUMN check_type TEXT DEFAULT 'http'")
        if not column_exists(conn, "devices", "snmp_community"):
            conn.execute("ALTER TABLE devices ADD COLUMN snmp_community TEXT DEFAULT 'public'")
        if not column_exists(conn, "devices", "warning_threshold"):
            conn.execute("ALTER TABLE devices ADD COLUMN warning_threshold REAL DEFAULT 150")
        if not column_exists(conn, "devices", "critical_threshold"):
            conn.execute("ALTER TABLE devices ADD COLUMN critical_threshold REAL DEFAULT 300")
        if not column_exists(conn, "devices", "enabled"):
            conn.execute("ALTER TABLE devices ADD COLUMN enabled INTEGER DEFAULT 1")
        if not column_exists(conn, "devices", "last_error"):
            conn.execute("ALTER TABLE devices ADD COLUMN last_error TEXT")
        if not column_exists(conn, "checks", "detail"):
            conn.execute("ALTER TABLE checks ADD COLUMN detail TEXT")

        conn.commit()
    finally:
        conn.close()


def seed_demo_data():
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO devices(
                name, host, type, check_type, snmp_community, warning_threshold, critical_threshold,
                enabled, status, latency, last_check, last_error
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, NULL)
            """,
            ("Router principal", "8.8.8.8", "router", "ping", "public", 100, 200, 1, "online", 12.4),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO devices(
                name, host, type, check_type, snmp_community, warning_threshold, critical_threshold,
                enabled, status, latency, last_check, last_error
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, NULL)
            """,
            ("Servidor web", "https://example.com", "server", "http", "public", 120, 250, 1, "online", 35.1),
        )
        conn.commit()
    finally:
        conn.close()
