"""Market-rate research route — live-guarded, Node parity.

Async because it waits on the n8n/Tavily workflow (decision #5).
Failure answers Node's 503/504/502 shape and never fabricates a
range, adjustment, or source; the suggested adjustment is a
suggestion for a human to apply, never auto-applied.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse

from app.api.deps import (
    body_or_empty,
    get_audit,
    get_integrations,
    get_plan_gate,
    get_store,
)
from app.core.config import Settings, get_settings
from app.core.constants import DataMode
from app.core.exceptions import NotFoundError, ValidationFailed
from app.core.security import require_live_access
from app.domain.models import OwnerId
from app.repositories.base import WorkspaceStore
from app.schemas.research import parse_research
from app.services.audit import AuditLog, AuditStatus
from app.services.integrations import IntegrationsService, N8nAgentError
from app.services.plan_gate import PlanGate
from app.services.research import ResearchService

router = APIRouter(tags=["research"])


@router.post("/research/market-rate")
async def market_rate(
    request: Request,
    owner: Annotated[OwnerId, Depends(require_live_access)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[WorkspaceStore, Depends(get_store)],
    integrations: Annotated[IntegrationsService, Depends(get_integrations)],
    audit: Annotated[AuditLog, Depends(get_audit)],
    gate: Annotated[PlanGate | None, Depends(get_plan_gate)],
    payload: Annotated[Any, Body()] = None,
) -> JSONResponse:
    """Guard, validate, look up, research, audit both ways (Node)."""
    if gate is not None:
        gate.check_enabled("market_research")
    parsed = parse_research(body_or_empty(request, payload))
    service = next(
        (
            row
            for row in store.services.list(owner)
            if row.service_id.lower() == parsed.service_id.lower()
        ),
        None,
    )
    if service is None:
        raise NotFoundError(
            f'Service "{parsed.service_id}" not found.', include_code=False
        )
    if not service.active:
        raise ValidationFailed(
            f'Service "{service.service_id}" is inactive and cannot be researched.',
            status_code=422,
            include_code=False,
        )
    try:
        result = await ResearchService(integrations).run(
            settings, service, parsed.region_context, parsed.notes
        )
    except N8nAgentError as err:
        audit.record(
            "research_market_rate",
            "service",
            service.service_id,
            AuditStatus.ERROR,
            DataMode.LIVE,
            str(err),
        )
        return JSONResponse(
            status_code=err.http_status,
            content={
                "ok": False,
                "error": (
                    "Live Tavily market research via n8n failed: "
                    f"{str(err).rstrip('.')}. "
                    "QuoteFlow will not fabricate market rates or sources."
                ),
            },
        )
    audit.record(
        "research_market_rate",
        "service",
        service.service_id,
        AuditStatus.SUCCESS,
        DataMode.LIVE,
        f"Tavily market research completed via n8n for {service.service_name}",
    )
    return JSONResponse(content=result)
