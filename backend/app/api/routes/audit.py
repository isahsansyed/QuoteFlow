"""Audit-logs endpoint — live-guarded.

Fix #17: ?limit= is honoured (1..200, default 50); an invalid
value answers a field-named 400 instead of being silently
ignored. Sync endpoint: it does work and waits on nothing.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from app.api.deps import get_audit
from app.core.exceptions import ValidationFailed
from app.core.security import require_live_access
from app.domain.models import OwnerId
from app.services.audit import DEFAULT_LIMIT, MAX_ENTRIES, AuditLog

router = APIRouter(tags=["audit"])


@router.get("/audit-logs")
def get_audit_logs(
    request: Request,
    _owner_id: Annotated[OwnerId, Depends(require_live_access)],
    audit: Annotated[AuditLog, Depends(get_audit)],
) -> dict[str, Any]:
    """Newest audit entries (live only), ?limit= bounded 1..200."""
    raw = request.query_params.get("limit")
    if raw is None:
        limit = DEFAULT_LIMIT
    else:
        try:
            limit = int(raw)
        except ValueError:
            limit = 0
        if not 1 <= limit <= MAX_ENTRIES:
            raise ValidationFailed(
                f'Invalid limit "{raw}": expected an integer '
                f"between 1 and {MAX_ENTRIES}.",
                status_code=400,
                include_code=False,
            )
    return {"ok": True, "logs": audit.logs(limit)}
