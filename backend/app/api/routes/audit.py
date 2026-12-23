"""Audit-logs endpoint — live-guarded exactly as Node.

Node ignores query parameters (limit is fixed at 50 in the route);
replicated. Sync endpoint: it does work and waits on nothing.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.api.deps import get_audit
from app.core.security import require_live_access
from app.domain.models import OwnerId
from app.services.audit import AuditLog

router = APIRouter(tags=["audit"])


@router.get("/audit-logs")
def get_audit_logs(
    _owner_id: Annotated[OwnerId, Depends(require_live_access)],
    audit: Annotated[AuditLog, Depends(get_audit)],
) -> dict[str, Any]:
    """Newest 50 audit entries (live only)."""
    return {"ok": True, "logs": audit.logs(50)}
