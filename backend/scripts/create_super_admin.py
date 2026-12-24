"""Operator bootstrap: create/promote the super admin account.

Reads DATABASE_URL, SUPER_ADMIN_EMAIL, SUPER_ADMIN_PASSWORD from the
environment — values never pass through chat or git. Run once:
    DATABASE_URL=... SUPER_ADMIN_EMAIL=... SUPER_ADMIN_PASSWORD=... \
        uv run python scripts/create_super_admin.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db.base import make_session_factory, session_scope  # noqa: E402
from app.services.auth import AuthService  # noqa: E402


def main() -> int:
    """Create or promote the admin named in the environment."""
    database_url = os.environ.get("DATABASE_URL", "").strip()
    email = os.environ.get("SUPER_ADMIN_EMAIL", "").strip()
    password = os.environ.get("SUPER_ADMIN_PASSWORD", "")
    if not database_url or not email or len(password) < 10:
        print("Set DATABASE_URL, SUPER_ADMIN_EMAIL, SUPER_ADMIN_PASSWORD (>=10).")
        return 1
    factory = make_session_factory(database_url)
    with session_scope(factory) as session:
        user = AuthService("bootstrap").create_super_admin(session, email, password)
        print(f"Super admin ready: {user.email} ({user.id})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
