"""Auto-migrate on startup (foundation slice 2).

Render free has no shell for the operator, so when DATABASE_URL is
configured the app runs ``alembic upgrade head`` itself at boot.
Idempotent: an up-to-date database is a no-op. Failure is logged
and reported to the caller, which disables auth (honest 503)
instead of crashing the public demo.
"""

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config

from app.db.base import normalize_database_url

logger = logging.getLogger(__name__)
_BACKEND_DIR = Path(__file__).resolve().parents[2]


def run_migrations(database_url: str) -> bool:
    """Upgrade to head; True on success, False (logged) on failure."""
    config = Config(str(_BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(_BACKEND_DIR / "migrations"))
    config.attributes["database_url"] = normalize_database_url(database_url)
    try:
        command.upgrade(config, "head")
    except Exception:
        logger.exception("Database auto-migration failed; auth disabled")
        return False
    logger.info("Database migrations up to date")
    return True
