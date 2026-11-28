"""
Seed script — creates the initial owner account.
Run once after deploying: python -m backend.seed_owner
"""

import os
import sys

from dotenv import load_dotenv
load_dotenv()

from backend.database import init_databases, _get_core_db
from backend.auth import hash_password


def main():
    print("=== Gmail Bot System — Owner Account Setup ===\n")

    username = input("Owner username: ").strip()
    if not username:
        print("Username cannot be empty."); sys.exit(1)

    password = input("Owner password: ").strip()
    if len(password) < 6:
        print("Password must be at least 6 characters."); sys.exit(1)

    print("\nInitializing databases...")
    init_databases()

    db = _get_core_db()
    existing = db.execute("SELECT id FROM admins WHERE username = ?", [username]).fetchone()
    if existing:
        print(f"Admin '{username}' already exists."); sys.exit(1)

    hashed = hash_password(password)
    db.execute(
        "INSERT INTO admins (username, password_hash, role) VALUES (?, ?, 'owner')",
        [username, hashed],
    )
    db.commit()
    db.close()

    print(f"\n✅ Owner account '{username}' created successfully!")
    print("You can now log in from the Desktop Admin Panel.")


if __name__ == "__main__":
    main()
