"""Truthful Sheets-sync reporting until the integrations component.

Unconfigured matches Node's skipped result exactly. Configured
cannot sync yet, so it reports failure honestly instead of claiming
a sync that never happened (flagged deviation, clients slice).
"""

from typing import Any

SHEETS_UNAVAILABLE_ERROR = (
    "Google Sheets sync is not available in the Python backend yet."
)


def sheets_sync_body(sheets_configured: bool) -> dict[str, Any]:
    """Node sheets_sync shape: skipped, or honest unavailable."""
    if not sheets_configured:
        return {"ok": True, "synced": False, "skipped": True}
    return {"ok": False, "synced": False, "error": SHEETS_UNAVAILABLE_ERROR}
