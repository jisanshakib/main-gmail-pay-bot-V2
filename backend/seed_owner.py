"""
Seed script — creates the initial owner account in Supabase PostgreSQL.
Run manually if you did not set INITIAL_OWNER_USERNAME / INITIAL_OWNER_PASSWORD on Render:
    python -m backend.seed_owner
"""

import sys

from dotenv import load_dotenv
load_dotenv()

from backend.auth import hash_password
from backend.database import _get_core_db, init_databases


def main():
    print("=== Gmail Bot System — Owner Account Setup (Supabase PostgreSQL) ===\n")

    username = input("Owner username: ").strip()
    if not username:
        print("Username cannot be empty.")
        sys.exit(1)

    password = input("Owner password: ").strip()
    if len(password) < 6:
        print("Password must be at least 6 characters.")
        sys.exit(1)

    print("\nInitializing Supabase PostgreSQL tables...")
    init_databases()

    db = _get_core_db()
    try:
        existing = db.execute("SELECT id FROM admins WHERE username = ?", [username]).fetchone()
        if existing:
            print(f"Admin '{username}' already exists.")
            sys.exit(1)

        hashed = hash_password(password)
        db.execute(
            "INSERT INTO admins (username, password_hash, role) VALUES (?, ?, 'owner')",
            [username, hashed],
        )
        db.commit()
    finally:
        db.close()

    print(f"\n✅ Owner account '{username}' created successfully in Supabase!")
    print("You can now log in from the Desktop Admin Panel.")


if __name__ == "__main__":
    main()
