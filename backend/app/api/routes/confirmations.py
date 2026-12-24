"""Confirmation token endpoint — thin route (Node parity).

Live-guarded. Payload is validated per action at issue (fix #11);
the dead Node ``agent_action`` is rejected. Sync endpoint: it does
work and waits on nothing (doc §2).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse

from app.api.deps import body_or_empty, get_confirmations
from app.core.security import require_live_access
from app.domain.models import OwnerId
from app.schemas.confirmations import parse_confirmation
from app.services.confirmations import ConfirmationAction, ConfirmationService

router = APIRouter(tags=["confirmations"])


@router.post("/confirmations", status_code=201)
def issue_confirmation(
    request: Request,
    _owner_id: Annotated[OwnerId, Depends(require_live_access)],
    confirmations: Annotated[ConfirmationService, Depends(get_confirmations)],
    payload: Annotated[Any, Body()] = None,
) -> JSONResponse:
    """Issue a 5-minute single-use token bound to the payload."""
    parsed = parse_confirmation(body_or_empty(request, payload))
    issued = confirmations.issue(ConfirmationAction(parsed.action), parsed.payload)
    body: dict[str, Any] = {
        "ok": True,
        "confirmation_token": issued.confirmation_token,
    }
    if issued.verification_code is not None:
        body["verification_code"] = issued.verification_code
    body["expires_at"] = issued.expires_at
    body["action"] = issued.action.value
    body["bound_summary"] = issued.bound_summary
    return JSONResponse(status_code=201, content=body)
