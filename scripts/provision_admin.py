"""Provision an administrator role for an existing verified Supabase user.

This script never creates a default password and never accepts a role from a
public request. Run it only from a trusted operator environment after the
authentication migration has been reviewed/applied.
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import close_database_pools, open_database


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", required=True, help="Existing Supabase Auth UUID")
    args = parser.parse_args()
    try:
        user_id = str(uuid.UUID(args.user_id))
    except ValueError:
        parser.error("--user-id must be a valid UUID")
    if not os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip():
        raise SystemExit("SUPABASE_SERVICE_ROLE_KEY is required in the trusted operator environment.")
    try:
        from supabase import create_client
        auth_client = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"])
        auth_user = auth_client.auth.admin.get_user_by_id(user_id)
        if not getattr(auth_user, "user", None):
            raise SystemExit("The requested Auth UUID does not exist.")
    except KeyError as exc:
        raise SystemExit("SUPABASE_URL is required in the trusted operator environment.") from exc
    except Exception as exc:
        raise SystemExit(f"Could not verify the Supabase Auth user: {type(exc).__name__}") from exc

    db = open_database()
    try:
        column = db.execute("SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='app_user_roles' AND column_name='user_id'").fetchone()
        if not column:
            raise SystemExit("Authentication migration 0003 is not applied; no role was changed.")
        db.execute(
            "INSERT INTO app_user_roles(user_id, role, granted_by) VALUES (?, 'admin', ?) ON CONFLICT (user_id, role) DO NOTHING",
            (user_id, user_id),
        )
        db.commit()
        print("Administrator role provisioned for the requested verified Auth UUID.")
    finally:
        db.close()
        close_database_pools()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
