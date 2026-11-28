"""
Turso SQLite Dual Database Connection Layer
Database 1 (core_db): Users, Admins, Finances, Settings
Database 2 (gmail_db): Persistent Recovery Emails, Legacy Gmail Pool, Submissions
"""

import os
import sqlite3

try:
    import libsql_experimental as libsql
except ImportError:  # pragma: no cover - local fallback when libsql is unavailable
    libsql = None


def _connect(url_env: str, token_env: str):
    url = os.environ.get(url_env, "").strip()
    token = os.environ.get(token_env, "").strip()

    # Allow local sqlite3 files for local dev/testing when no Turso token is set
    if url.startswith("sqlite:///"):
        return sqlite3.connect(url[len("sqlite:///"):], check_same_thread=False)
    if libsql is None or (not token and (url == ":memory:" or url.endswith(".db") or url.endswith(".sqlite"))):
        if not url:
            raise KeyError(f"Environment variable {url_env} is not set")
        return sqlite3.connect(url, check_same_thread=False)

    if not url:
        raise KeyError(f"Environment variable {url_env} is not set")
    return libsql.connect(database=url, auth_token=token)


def _get_core_db():
    return _connect("TURSO_CORE_DB_URL", "TURSO_CORE_DB_TOKEN")


def _get_gmail_db():
    return _connect("TURSO_GMAIL_DB_URL", "TURSO_GMAIL_DB_TOKEN")


# ---------------------------------------------------------------------------
# FastAPI Dependencies
# ---------------------------------------------------------------------------

def get_core_db():
    db = _get_core_db()
    try:
        yield db
    finally:
        db.close()


def get_gmail_db():
    db = _get_gmail_db()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

CORE_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    telegram_id            INTEGER PRIMARY KEY,
    username               TEXT,
    main_balance           REAL    DEFAULT 0.0,
    pending_balance        REAL    DEFAULT 0.0,
    total_completed_gmails INTEGER DEFAULT 0,
    total_strikes          INTEGER DEFAULT 0,
    is_banned              INTEGER DEFAULT 0,
    block_until            TEXT,
    created_at             TEXT    DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS admins (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    UNIQUE NOT NULL,
    password_hash TEXT    NOT NULL,
    role          TEXT    NOT NULL CHECK(role IN ('owner','admin'))
);

CREATE TABLE IF NOT EXISTS bot_settings (
    key_name  TEXT PRIMARY KEY,
    key_value TEXT
);

CREATE TABLE IF NOT EXISTS withdrawals (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id      INTEGER NOT NULL,
    method           TEXT    NOT NULL,
    wallet_or_number TEXT    NOT NULL,
    amount           REAL    NOT NULL,
    status           TEXT    DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
    requested_at     TEXT    DEFAULT (datetime('now'))
);
"""

GMAIL_SCHEMA = """
CREATE TABLE IF NOT EXISTS recovery_emails (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    email        TEXT    UNIQUE NOT NULL,
    is_active    INTEGER DEFAULT 1,
    usage_count  INTEGER DEFAULT 0,
    last_used_at TEXT,
    created_at   TEXT    DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS gmail_pool (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    email          TEXT    UNIQUE NOT NULL,
    password       TEXT    NOT NULL,
    recovery_email TEXT,
    is_assigned    INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS submissions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id     INTEGER NOT NULL,
    submission_type TEXT    NOT NULL CHECK(submission_type IN ('normal','2fa')),
    email           TEXT    UNIQUE NOT NULL,
    password        TEXT    NOT NULL,
    recovery_email  TEXT,
    secret_key_2fa  TEXT,
    status          TEXT    DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
    exported        INTEGER DEFAULT 0,
    submitted_at    TEXT    DEFAULT (datetime('now'))
);
"""

DEFAULT_SETTINGS = {
    "banner_image_url": "",
    "bot_description": "Welcome to Gmail Bot! Complete tasks and earn rewards.",
    "news_channel": "",
    "support_username": "",
    "normal_rate": "0.30",
    "two_fa_rate": "0.50",
    "ref_bonus": "0.10",
    "min_withdrawal": "5.00",
}


def _get_table_columns(conn, table_name: str) -> set[str]:
    """Return lowercase column names for *table_name*."""
    try:
        rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall() or []
        return {str(r[1]).lower() for r in rows if len(r) > 1 and r[1]}
    except Exception:
        return set()


def _ensure_columns(conn, table_name: str, columns: dict[str, str]) -> None:
    """Idempotently add missing columns to an existing SQLite/Turso table."""
    existing = _get_table_columns(conn, table_name)
    for col_name, col_def in columns.items():
        if col_name.lower() in existing:
            continue
        try:
            conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}")
        except Exception as exc:
            # Ignore duplicate column errors if PRAGMA returned empty on a remote driver
            if "DUPLICATE COLUMN" not in str(exc).upper():
                raise


_gmail_schema_ready = False


def ensure_gmail_schema(gmail, force: bool = False) -> None:
    """Ensure all gmail_db tables and migrated columns exist (cached once verified)."""
    global _gmail_schema_ready
    if _gmail_schema_ready and not force:
        return

    for stmt in GMAIL_SCHEMA.strip().split(";"):
        stmt = stmt.strip()
        if stmt:
            gmail.execute(stmt)

    _ensure_columns(gmail, "submissions", {
        "recovery_email": "TEXT",
        "exported": "INTEGER DEFAULT 0",
    })
    _ensure_columns(gmail, "recovery_emails", {
        "is_active": "INTEGER DEFAULT 1",
        "usage_count": "INTEGER DEFAULT 0",
        "last_used_at": "TEXT",
        "created_at": "TEXT",
    })
    # Ensure NULL is_active / usage_count rows from older schemas default cleanly
    try:
        gmail.execute("UPDATE recovery_emails SET is_active = 1 WHERE is_active IS NULL")
        gmail.execute("UPDATE recovery_emails SET usage_count = 0 WHERE usage_count IS NULL")
    except Exception:
        pass

    # One-time backfill: if recovery_emails is empty but legacy gmail_pool has recovery emails,
    # preserve them persistently in recovery_emails so admins do not have to re-enter them.
    try:
        rec_count_row = gmail.execute("SELECT COUNT(*) FROM recovery_emails").fetchone()
        rec_count = int(rec_count_row[0] or 0) if rec_count_row else 0
        if rec_count == 0:
            legacy_rows = gmail.execute(
                "SELECT DISTINCT recovery_email FROM gmail_pool "
                "WHERE recovery_email IS NOT NULL AND TRIM(recovery_email) != ''"
            ).fetchall() or []
            for row in legacy_rows:
                email_val = str(row[0]).strip().lower()
                if "@" in email_val:
                    gmail.execute(
                        "INSERT OR IGNORE INTO recovery_emails (email, is_active, usage_count) VALUES (?, 1, 0)",
                        [email_val],
                    )
    except Exception:
        pass

    gmail.commit()
    _gmail_schema_ready = True


def init_databases():
    """Create tables, run safe migrations, and seed missing defaults. Call once at startup."""
    core = _get_core_db()
    for stmt in CORE_SCHEMA.strip().split(";"):
        stmt = stmt.strip()
        if stmt:
            core.execute(stmt)

    # Always seed any missing default settings without overwriting existing values
    for k, v in DEFAULT_SETTINGS.items():
        core.execute(
            "INSERT OR IGNORE INTO bot_settings (key_name, key_value) VALUES (?, ?)",
            (k, v),
        )
    core.commit()
    core.close()

    gmail = _get_gmail_db()
    ensure_gmail_schema(gmail, force=True)
    gmail.close()

    print("[DB] Both databases initialised successfully.")
