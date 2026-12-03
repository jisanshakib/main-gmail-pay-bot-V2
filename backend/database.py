"""
Supabase PostgreSQL Database Layer (primary persistent store for Render deployment).
Uses DATABASE_URL (supports postgres:// and postgresql:// with automatic SSL for Supabase).
All tables (users, admins, bot_settings, withdrawals, recovery_emails, submissions, gmail_pool)
live persistently in Supabase PostgreSQL — zero reliance on Render's ephemeral filesystem.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

try:
    import psycopg2
    import psycopg2.pool
except ImportError:  # pragma: no cover
    psycopg2 = None

logger = logging.getLogger(__name__)

_pool_lock = threading.Lock()
_pg_pool = None
_schema_ready = False
# Track last-used monotonic timestamp per pooled PG connection so recently active connections
# skip the redundant remote `SELECT 1` ping (saves 40-100ms per Supabase request).
_conn_last_used: dict[int, float] = {}
_PG_PING_IDLE_SECONDS = float(os.getenv("PG_PING_IDLE_SECONDS", "25"))


# ---------------------------------------------------------------------------
# Connection string normalization (Supabase / Render compatible)
# ---------------------------------------------------------------------------

def get_database_url() -> str:
    """Resolve DATABASE_URL (with fallbacks) from environment variables."""
    raw = (
        os.getenv("DATABASE_URL")
        or os.getenv("SUPABASE_DATABASE_URL")
        or os.getenv("SUPABASE_DB_URL")
        or ""
    ).strip()
    if not raw:
        raise RuntimeError(
            "DATABASE_URL environment variable is required. "
            "Set DATABASE_URL to your Supabase PostgreSQL connection string."
        )
    return raw


def _normalize_postgres_url(url: str) -> str:
    """Normalize postgres:// → postgresql://, strip unsupported Prisma params, ensure SSL for Supabase."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]

    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    is_local = host in ("localhost", "127.0.0.1", "::1")

    # Strip ORM-only query params (like ?pgbouncer=true from Supabase dashboard snippets)
    # that psycopg2 rejects, while preserving standard libpq parameters.
    unsupported_params = {"pgbouncer", "connection_limit", "pool_timeout", "schema"}
    query_pairs = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in unsupported_params
    ]
    query_keys = {k.lower() for k, _ in query_pairs}

    # Supabase requires SSL on remote connections
    if not is_local and "sslmode" not in query_keys:
        query_pairs.append(("sslmode", "require"))

    # Add TCP keepalives & fast connect timeout so idle/dead connections recover rapidly on Render/Supabase
    if "connect_timeout" not in query_keys:
        query_pairs.append(("connect_timeout", "5"))
    if "keepalives" not in query_keys:
        query_pairs.append(("keepalives", "1"))
    if "keepalives_idle" not in query_keys:
        query_pairs.append(("keepalives_idle", "30"))
    if "keepalives_interval" not in query_keys:
        query_pairs.append(("keepalives_interval", "10"))
    if "keepalives_count" not in query_keys:
        query_pairs.append(("keepalives_count", "5"))

    new_query = urlencode(query_pairs)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, parts.fragment))


def _translate_qmarks_to_pg(sql: str, has_params: bool) -> str:
    """Convert SQLite-style '?' placeholders (outside single-quoted strings) to psycopg2 '%s'."""
    out: list[str] = []
    in_single = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
        elif ch == "?" and not in_single:
            out.append("%s")
        elif ch == "%" and has_params:
            out.append("%%")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class DBConnection:
    """Unified connection wrapper over psycopg2 (Supabase PostgreSQL) or local sqlite3."""

    def __init__(self, raw_conn, is_postgres: bool, pool=None):
        self._conn = raw_conn
        self.is_postgres = is_postgres
        self._pool = pool
        self._cursors: list = []

    def execute(self, sql: str, params=None):
        if self.is_postgres:
            has_params = params is not None and len(params) > 0
            pg_sql = _translate_qmarks_to_pg(sql, has_params=has_params)
            cur = self._conn.cursor()
            self._cursors.append(cur)
            if has_params:
                cur.execute(pg_sql, tuple(params))
            else:
                cur.execute(pg_sql)
            return cur
        else:
            if params is not None and len(params) > 0:
                return self._conn.execute(sql, params)
            return self._conn.execute(sql)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        try:
            self._conn.rollback()
        except Exception:
            pass

    def close(self):
        for cur in self._cursors:
            try:
                cur.close()
            except Exception:
                pass
        self._cursors.clear()

        if self._pool is not None:
            conn_id = id(self._conn)
            try:
                if getattr(self._conn, "closed", 0):
                    _conn_last_used.pop(conn_id, None)
                    self._pool.putconn(self._conn, close=True)
                else:
                    # Only send ROLLBACK over network if the PG connection is NOT already idle (status != 0)
                    try:
                        tx_status = getattr(getattr(self._conn, "info", None), "transaction_status", None)
                        if tx_status != 0:
                            self._conn.rollback()
                    except Exception:
                        _conn_last_used.pop(conn_id, None)
                        self._pool.putconn(self._conn, close=True)
                        return
                    _conn_last_used[conn_id] = time.monotonic()
                    self._pool.putconn(self._conn)
            except Exception:
                _conn_last_used.pop(conn_id, None)
                try:
                    self._conn.close()
                except Exception:
                    pass
        else:
            try:
                self._conn.close()
            except Exception:
                pass


def _get_pg_pool():
    global _pg_pool
    if _pg_pool is not None:
        return _pg_pool
    with _pool_lock:
        if _pg_pool is not None:
            return _pg_pool
        if psycopg2 is None:
            raise RuntimeError("psycopg2-binary is required for PostgreSQL connections.")
        dsn = _normalize_postgres_url(get_database_url())
        min_conn = int(os.getenv("DB_POOL_MIN", "2"))
        max_conn = int(os.getenv("DB_POOL_MAX", "20"))
        _pg_pool = psycopg2.pool.ThreadedConnectionPool(min_conn, max_conn, dsn=dsn)
        return _pg_pool


def _open_connection() -> DBConnection:
    url = get_database_url()
    if url.startswith("sqlite:///"):
        path = url[len("sqlite:///"):]
        return DBConnection(sqlite3.connect(path, check_same_thread=False), is_postgres=False)

    pool = _get_pg_pool()
    raw_conn = pool.getconn()
    conn_id = id(raw_conn)
    now = time.monotonic()
    last_used = _conn_last_used.get(conn_id)
    needs_ping = bool(getattr(raw_conn, "closed", 0)) or (
        last_used is not None and (now - last_used) >= _PG_PING_IDLE_SECONDS
    )

    # Only run remote SELECT 1 liveness check when closed or idle longer than _PG_PING_IDLE_SECONDS
    if needs_ping:
        try:
            if raw_conn.closed:
                raise psycopg2.OperationalError("Closed connection")
            with raw_conn.cursor() as cur:
                cur.execute("SELECT 1")
            raw_conn.rollback()
        except Exception:
            _conn_last_used.pop(conn_id, None)
            try:
                pool.putconn(raw_conn, close=True)
            except Exception:
                pass
            raw_conn = pool.getconn()
            conn_id = id(raw_conn)
    _conn_last_used[conn_id] = now
    return DBConnection(raw_conn, is_postgres=True, pool=pool)


def _get_core_db() -> DBConnection:
    return _open_connection()


def _get_gmail_db() -> DBConnection:
    return _open_connection()


# ---------------------------------------------------------------------------
# FastAPI Dependencies
# ---------------------------------------------------------------------------

def get_db():
    db = _open_connection()
    try:
        yield db
    finally:
        db.close()


def get_core_db():
    db = _open_connection()
    try:
        yield db
    finally:
        db.close()


def get_gmail_db():
    db = _open_connection()
    try:
        yield db
    finally:
        db.close()


def close_pool():
    """Close PostgreSQL pool cleanly on app shutdown."""
    global _pg_pool
    with _pool_lock:
        if _pg_pool is not None:
            try:
                _pg_pool.closeall()
            except Exception:
                pass
            _pg_pool = None


# ---------------------------------------------------------------------------
# Schema (PostgreSQL / Supabase primary, SQLite local fallback)
# ---------------------------------------------------------------------------

POSTGRES_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS users (
        telegram_id            BIGINT PRIMARY KEY,
        username               TEXT,
        full_name              TEXT,
        language               TEXT,
        main_balance           DOUBLE PRECISION DEFAULT 0.0,
        pending_balance        DOUBLE PRECISION DEFAULT 0.0,
        total_completed_gmails INTEGER DEFAULT 0,
        total_strikes          INTEGER DEFAULT 0,
        is_banned              INTEGER DEFAULT 0,
        block_until            TEXT,
        referred_by            BIGINT,
        referral_rewarded      INTEGER DEFAULT 0,
        referral_count         INTEGER DEFAULT 0,
        qualified_referrals    INTEGER DEFAULT 0,
        referral_earnings      DOUBLE PRECISION DEFAULT 0.0,
        created_at             TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS admins (
        id            SERIAL PRIMARY KEY,
        username      TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role          TEXT NOT NULL CHECK (role IN ('owner', 'admin'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS bot_settings (
        key_name  TEXT PRIMARY KEY,
        key_value TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS withdrawals (
        id               SERIAL PRIMARY KEY,
        telegram_id      BIGINT NOT NULL,
        method           TEXT NOT NULL,
        wallet_or_number TEXT NOT NULL,
        amount           DOUBLE PRECISION NOT NULL,
        status           TEXT DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
        requested_at     TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recovery_emails (
        id           SERIAL PRIMARY KEY,
        email        TEXT UNIQUE NOT NULL,
        app_password TEXT,
        is_active    INTEGER DEFAULT 1,
        usage_count  INTEGER DEFAULT 0,
        last_used_at TEXT,
        created_at   TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS gmail_pool (
        id             SERIAL PRIMARY KEY,
        email          TEXT UNIQUE NOT NULL,
        password       TEXT NOT NULL,
        recovery_email TEXT,
        is_assigned    INTEGER DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS submissions (
        id                      SERIAL PRIMARY KEY,
        telegram_id             BIGINT NOT NULL,
        submission_type         TEXT NOT NULL CHECK (submission_type IN ('normal', '2fa')),
        email                   TEXT UNIQUE NOT NULL,
        password                TEXT NOT NULL,
        recovery_email          TEXT,
        secret_key_2fa          TEXT,
        status                  TEXT DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
        exported                INTEGER DEFAULT 0,
        recovery_verified       INTEGER DEFAULT 0,
        recovery_verified_at    TEXT,
        verification_message_id TEXT,
        verification_status     TEXT DEFAULT 'unverified',
        submitted_at            TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS verified_recovery_messages (
        message_id      TEXT PRIMARY KEY,
        recovery_email  TEXT NOT NULL,
        submitted_email TEXT NOT NULL,
        telegram_id     BIGINT NOT NULL,
        verified_at     TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recovery_verification_sessions (
        id              SERIAL PRIMARY KEY,
        telegram_id     BIGINT NOT NULL,
        email           TEXT NOT NULL,
        recovery_email  TEXT NOT NULL,
        attempt_count   INTEGER DEFAULT 0,
        status          TEXT NOT NULL,
        message_id      TEXT,
        updated_at      TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS password_vault (
        id               SERIAL PRIMARY KEY,
        submission_id    INTEGER,
        submission_type  TEXT DEFAULT 'normal',
        telegram_id      BIGINT,
        username         TEXT,
        email            TEXT NOT NULL,
        old_password     TEXT,
        new_password     TEXT NOT NULL,
        recovery_email   TEXT,
        secret_key_2fa   TEXT,
        status           TEXT DEFAULT 'password_changed',
        notes            TEXT,
        changed_by       TEXT,
        created_at       TEXT,
        updated_at       TEXT
    )
    """,
]

# Indexes are ALWAYS created AFTER table creation AND `_ensure_columns` migrations
# so existing production PostgreSQL databases never fail with UndefinedColumn.
SCHEMA_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_submissions_status_type ON submissions (status, submission_type)",
    "CREATE INDEX IF NOT EXISTS idx_submissions_tg_status ON submissions (telegram_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_submissions_tg_submitted_at ON submissions (telegram_id, submitted_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_submissions_lower_email ON submissions (LOWER(email))",
    "CREATE INDEX IF NOT EXISTS idx_withdrawals_status ON withdrawals (status)",
    "CREATE INDEX IF NOT EXISTS idx_recovery_active_usage ON recovery_emails (is_active, usage_count)",
    "CREATE INDEX IF NOT EXISTS idx_users_referred_by ON users (referred_by)",
    "CREATE INDEX IF NOT EXISTS idx_vrm_recovery_email ON verified_recovery_messages (LOWER(recovery_email))",
    "CREATE INDEX IF NOT EXISTS idx_password_vault_email ON password_vault (LOWER(email))",
    "CREATE INDEX IF NOT EXISTS idx_password_vault_submission ON password_vault (submission_id)",
    "CREATE INDEX IF NOT EXISTS idx_password_vault_updated ON password_vault (updated_at DESC)",
]

SQLITE_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS users (
        telegram_id            INTEGER PRIMARY KEY,
        username               TEXT,
        full_name              TEXT,
        language               TEXT,
        main_balance           REAL DEFAULT 0.0,
        pending_balance        REAL DEFAULT 0.0,
        total_completed_gmails INTEGER DEFAULT 0,
        total_strikes          INTEGER DEFAULT 0,
        is_banned              INTEGER DEFAULT 0,
        block_until            TEXT,
        referred_by            INTEGER,
        referral_rewarded      INTEGER DEFAULT 0,
        referral_count         INTEGER DEFAULT 0,
        qualified_referrals    INTEGER DEFAULT 0,
        referral_earnings      REAL DEFAULT 0.0,
        created_at             TEXT DEFAULT (datetime('now'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS admins (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        username      TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role          TEXT NOT NULL CHECK (role IN ('owner', 'admin'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS bot_settings (
        key_name  TEXT PRIMARY KEY,
        key_value TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS withdrawals (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id      INTEGER NOT NULL,
        method           TEXT NOT NULL,
        wallet_or_number TEXT NOT NULL,
        amount           REAL NOT NULL,
        status           TEXT DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
        requested_at     TEXT DEFAULT (datetime('now'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recovery_emails (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        email        TEXT UNIQUE NOT NULL,
        app_password TEXT,
        is_active    INTEGER DEFAULT 1,
        usage_count  INTEGER DEFAULT 0,
        last_used_at TEXT,
        created_at   TEXT DEFAULT (datetime('now'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS gmail_pool (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        email          TEXT UNIQUE NOT NULL,
        password       TEXT NOT NULL,
        recovery_email TEXT,
        is_assigned    INTEGER DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS submissions (
        id                      INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id             INTEGER NOT NULL,
        submission_type         TEXT NOT NULL CHECK (submission_type IN ('normal', '2fa')),
        email                   TEXT UNIQUE NOT NULL,
        password                TEXT NOT NULL,
        recovery_email          TEXT,
        secret_key_2fa          TEXT,
        status                  TEXT DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
        exported                INTEGER DEFAULT 0,
        recovery_verified       INTEGER DEFAULT 0,
        recovery_verified_at    TEXT,
        verification_message_id TEXT,
        verification_status     TEXT DEFAULT 'unverified',
        submitted_at            TEXT DEFAULT (datetime('now'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS verified_recovery_messages (
        message_id      TEXT PRIMARY KEY,
        recovery_email  TEXT NOT NULL,
        submitted_email TEXT NOT NULL,
        telegram_id     INTEGER NOT NULL,
        verified_at     TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recovery_verification_sessions (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id     INTEGER NOT NULL,
        email           TEXT NOT NULL,
        recovery_email  TEXT NOT NULL,
        attempt_count   INTEGER DEFAULT 0,
        status          TEXT NOT NULL,
        message_id      TEXT,
        updated_at      TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS password_vault (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        submission_id    INTEGER,
        submission_type  TEXT DEFAULT 'normal',
        telegram_id      INTEGER,
        username         TEXT,
        email            TEXT NOT NULL,
        old_password     TEXT,
        new_password     TEXT NOT NULL,
        recovery_email   TEXT,
        secret_key_2fa   TEXT,
        status           TEXT DEFAULT 'password_changed',
        notes            TEXT,
        changed_by       TEXT,
        created_at       TEXT DEFAULT (datetime('now')),
        updated_at       TEXT DEFAULT (datetime('now'))
    )
    """,
]

DEFAULT_SETTINGS = {
    "banner_image_url": "",
    "bot_description": "Welcome to Gmail Bot! Complete tasks and earn rewards.",
    "news_channel": "",
    "support_username": "",
    "normal_rate": "0.30",
    "two_fa_rate": "0.50",
    "ref_bonus": "0.10",
    "min_withdrawal": "5.00",
    "usd_to_bdt_rate": "125.00",
    "strike_limit": "5",
    "submission_rate_limit_minutes": "7",
    "bot_stopped": "false",
    "bot_stop_channel_link": "",
}


def _ensure_columns(db: DBConnection, table_name: str, columns: dict[str, str]) -> None:
    """Idempotently add any missing columns to an existing table."""
    if db.is_postgres:
        for col_name, col_def in columns.items():
            db.execute(f"ALTER TABLE IF EXISTS {table_name} ADD COLUMN IF NOT EXISTS {col_name} {col_def}")
        return

    rows = db.execute(f"PRAGMA table_info({table_name})").fetchall() or []
    existing = {str(r[1]).lower() for r in rows if len(r) > 1 and r[1]}
    for col_name, col_def in columns.items():
        if col_name.lower() not in existing:
            db.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}")


def ensure_gmail_schema(db: DBConnection, force: bool = False) -> None:
    """Ensure all tables, migrated columns, and indexes exist in safe order (cached after first verification).

    Ordering guarantee for existing production PostgreSQL & SQLite databases:
      1. CREATE TABLE IF NOT EXISTS ...
      2. ALTER TABLE IF EXISTS ... ADD COLUMN IF NOT EXISTS ... (all migrated columns)
      3. CREATE INDEX IF NOT EXISTS ... (only after every referenced column is guaranteed present)
    """
    global _schema_ready
    if _schema_ready and not force:
        return

    # Phase 1: Create any missing tables
    stmts = POSTGRES_SCHEMA if db.is_postgres else SQLITE_SCHEMA
    for stmt in stmts:
        db.execute(stmt)

    # Phase 2: Idempotently add any missing columns on pre-existing tables BEFORE creating indexes
    _ensure_columns(db, "users", {
        "username": "TEXT",
        "full_name": "TEXT",
        "language": "TEXT",
        "main_balance": "DOUBLE PRECISION DEFAULT 0.0" if db.is_postgres else "REAL DEFAULT 0.0",
        "pending_balance": "DOUBLE PRECISION DEFAULT 0.0" if db.is_postgres else "REAL DEFAULT 0.0",
        "total_completed_gmails": "INTEGER DEFAULT 0",
        "total_strikes": "INTEGER DEFAULT 0",
        "is_banned": "INTEGER DEFAULT 0",
        "block_until": "TEXT",
        "referred_by": "BIGINT" if db.is_postgres else "INTEGER",
        "referral_rewarded": "INTEGER DEFAULT 0",
        "referral_count": "INTEGER DEFAULT 0",
        "qualified_referrals": "INTEGER DEFAULT 0",
        "referral_earnings": "DOUBLE PRECISION DEFAULT 0.0" if db.is_postgres else "REAL DEFAULT 0.0",
        "created_at": "TEXT",
    })
    _ensure_columns(db, "submissions", {
        "recovery_email": "TEXT",
        "exported": "INTEGER DEFAULT 0",
        "recovery_verified": "INTEGER DEFAULT 0",
        "recovery_verified_at": "TEXT",
        "verification_message_id": "TEXT",
        "verification_status": "TEXT DEFAULT 'unverified'",
    })
    _ensure_columns(db, "recovery_emails", {
        "app_password": "TEXT",
        "is_active": "INTEGER DEFAULT 1",
        "usage_count": "INTEGER DEFAULT 0",
        "last_used_at": "TEXT",
        "created_at": "TEXT",
    })
    _ensure_columns(db, "password_vault", {
        "submission_id": "INTEGER",
        "submission_type": "TEXT DEFAULT 'normal'",
        "telegram_id": "BIGINT" if db.is_postgres else "INTEGER",
        "username": "TEXT",
        "old_password": "TEXT",
        "recovery_email": "TEXT",
        "secret_key_2fa": "TEXT",
        "status": "TEXT DEFAULT 'password_changed'",
        "notes": "TEXT",
        "changed_by": "TEXT",
        "created_at": "TEXT",
        "updated_at": "TEXT",
    })

    # Phase 3: Create all indexes only after tables and migrated columns exist
    for idx_stmt in SCHEMA_INDEXES:
        db.execute(idx_stmt)

    # Normalize any NULL flags on migrated rows
    db.execute("UPDATE recovery_emails SET is_active = 1 WHERE is_active IS NULL")
    db.execute("UPDATE recovery_emails SET usage_count = 0 WHERE usage_count IS NULL")

    # One-time backfill from legacy gmail_pool if recovery_emails is empty
    rec_count_row = db.execute("SELECT COUNT(*) FROM recovery_emails").fetchone()
    rec_count = int(rec_count_row[0] or 0) if rec_count_row else 0
    if rec_count == 0:
        legacy_rows = db.execute(
            "SELECT DISTINCT recovery_email FROM gmail_pool "
            "WHERE recovery_email IS NOT NULL AND TRIM(recovery_email) != ''"
        ).fetchall() or []
        now_iso = datetime.now(timezone.utc).isoformat()
        for row in legacy_rows:
            email_val = str(row[0]).strip().lower()
            if "@" in email_val:
                db.execute(
                    "INSERT INTO recovery_emails (email, is_active, usage_count, created_at) "
                    "VALUES (?, 1, 0, ?) ON CONFLICT (email) DO NOTHING",
                    [email_val, now_iso],
                )

    db.commit()
    _schema_ready = True


def _seed_initial_owner_if_configured(db: DBConnection) -> None:
    """Optional zero-shell owner seeding on Render via INITIAL_OWNER_USERNAME & INITIAL_OWNER_PASSWORD."""
    username = os.getenv("INITIAL_OWNER_USERNAME", "").strip()
    password = os.getenv("INITIAL_OWNER_PASSWORD", "").strip()
    if not username or not password:
        return

    from .auth import hash_password

    existing = db.execute("SELECT id FROM admins WHERE username = ?", [username]).fetchone()
    if existing:
        return

    db.execute(
        "INSERT INTO admins (username, password_hash, role) VALUES (?, ?, 'owner') "
        "ON CONFLICT (username) DO NOTHING",
        [username, hash_password(password)],
    )
    db.commit()
    logger.info("[DB] Seeded initial owner account '%s' from environment.", username)


def init_databases():
    """Initialize Supabase PostgreSQL tables, run safe migrations, and seed defaults."""
    db = _open_connection()
    try:
        ensure_gmail_schema(db, force=True)

        # Always seed any missing default settings without overwriting existing values
        for k, v in DEFAULT_SETTINGS.items():
            db.execute(
                "INSERT INTO bot_settings (key_name, key_value) VALUES (?, ?) "
                "ON CONFLICT (key_name) DO NOTHING",
                [k, v],
            )
        db.commit()

        _seed_initial_owner_if_configured(db)
        backend_label = "Supabase PostgreSQL" if db.is_postgres else "SQLite"
        logger.info("[DB] %s initialized successfully.", backend_label)
        print(f"[DB] {backend_label} initialized successfully.")
    finally:
        db.close()
