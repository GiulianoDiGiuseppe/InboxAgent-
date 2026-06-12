"""PostgreSQL initialization — creates all tables if they do not exist."""
import os

import psycopg2
import psycopg2.extras
from psycopg2.extensions import connection as PgConnection


def get_dsn() -> str:
    return os.getenv(
        "DATABASE_URL",
        "postgresql://agentmail:agentmail@postgres:5432/agentmail",
    )


def get_connection(db_path: str | None = None) -> PgConnection:
    return psycopg2.connect(db_path or get_dsn())


def init_db(db_path: str | None = None) -> None:
    conn = get_connection(db_path)
    with conn:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                email_message_id TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT,
                priority TEXT CHECK(priority IN ('high','medium','low')) DEFAULT 'medium',
                deadline TIMESTAMPTZ,
                reminder_at TIMESTAMPTZ,
                reminded BOOLEAN DEFAULT FALSE,
                status TEXT CHECK(status IN ('open','in_progress','done','cancelled')) DEFAULT 'open',
                created_at TIMESTAMPTZ DEFAULT NOW(),
                closed_at TIMESTAMPTZ
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS calendar_events (
                id TEXT PRIMARY KEY,
                email_message_id TEXT NOT NULL,
                title TEXT NOT NULL,
                event_datetime TEXT,
                participants TEXT DEFAULT '[]',
                location TEXT,
                status TEXT CHECK(status IN ('scheduled','cancelled')) DEFAULT 'scheduled',
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS audit_log (
                id BIGSERIAL PRIMARY KEY,
                event_type TEXT NOT NULL,
                message_id TEXT,
                thread_id TEXT,
                payload TEXT DEFAULT '{}',
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS contacts (
                email TEXT PRIMARY KEY,
                name TEXT,
                facts TEXT DEFAULT '[]',
                last_seen TIMESTAMPTZ,
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_tasks_reminder ON tasks(reminder_at, reminded, status)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_calendar_datetime ON calendar_events(event_datetime)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_calendar_status ON calendar_events(status)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_audit_message ON audit_log(message_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at)")
    conn.close()


def migrate_db(db_path: str | None = None) -> None:
    """Applies schema migrations for existing databases.

    Safe to run multiple times — each statement is idempotent or wrapped in
    a DO block that checks current column type before altering.
    """
    conn = get_connection(db_path)
    with conn:
        cur = conn.cursor()
        # Migrate tasks.reminded from INTEGER to BOOLEAN (preserves 0→false, 1→true)
        cur.execute("""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'tasks'
                      AND column_name = 'reminded'
                      AND data_type = 'integer'
                ) THEN
                    ALTER TABLE tasks
                        ALTER COLUMN reminded TYPE BOOLEAN
                        USING reminded::boolean;
                END IF;
            END$$
        """)
    conn.close()


if __name__ == "__main__":
    dsn = get_dsn()
    init_db(dsn)
    migrate_db(dsn)
    print("PostgreSQL initialized and migrated.")
