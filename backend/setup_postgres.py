"""Script to connect to PostgreSQL, create the 'one_radar' database if missing,
and initialize all required tables and indexes.
"""

import os
import sys
from pathlib import Path
import psycopg
from psycopg import sql
from dotenv import load_dotenv

# Automatically load .env file from the project root if available
_env_path = Path(__file__).resolve().parent.parent / ".env"
if _env_path.exists():
    load_dotenv(_env_path)
else:
    load_dotenv()

HOST = os.getenv("POSTGRES_HOST", os.getenv("PGHOST", "localhost"))
PORT = int(os.getenv("POSTGRES_PORT", os.getenv("PGPORT", "5432")))
USER = os.getenv("POSTGRES_USER", os.getenv("PGUSER", "postgres"))
PASSWORD = os.getenv("POSTGRES_PASSWORD", os.getenv("PGPASSWORD", ""))
TARGET_DB = os.getenv("POSTGRES_DB", os.getenv("PGDATABASE", "one_radar"))


def _build_connection_string(dbname: str) -> str:
    auth = f"{USER}:{PASSWORD}@" if PASSWORD else f"{USER}@"
    return f"postgresql://{auth}{HOST}:{PORT}/{dbname}"


def ensure_database_and_schema():
    print(f"Connecting to PostgreSQL server at {HOST}:{PORT} as user '{USER}'...")
    try:
        # Connect to default 'postgres' database to check/create TARGET_DB
        with psycopg.connect(
            _build_connection_string("postgres"),
            autocommit=True
        ) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (TARGET_DB,))
                exists = cur.fetchone()
                if not exists:
                    print(f"Database '{TARGET_DB}' does not exist. Creating database '{TARGET_DB}'...")
                    cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TARGET_DB)))
                    print(f"Database '{TARGET_DB}' created successfully.")
                else:
                    print(f"Database '{TARGET_DB}' already exists.")
    except Exception as e:
        print(f"Error connecting to postgres server: {e}")
        return False

    # Now connect to TARGET_DB and run initialize_database
    try:
        import config
        from core import db
        print(f"Connecting to '{TARGET_DB}' to initialize schema...")
        db.initialize_database()
        print("Schema successfully initialized in PostgreSQL!")

        with db.connect() as conn:
            tables = conn.execute(
                """SELECT table_name FROM information_schema.tables 
                   WHERE table_schema = 'public' ORDER BY table_name"""
            ).fetchall()
            print("Existing tables in 'one_radar':", [t["table_name"] for t in tables])
        return True
    except Exception as e:
        print(f"Error initializing schema in '{TARGET_DB}': {e}")
        return False


if __name__ == "__main__":
    success = ensure_database_and_schema()
    sys.exit(0 if success else 1)
