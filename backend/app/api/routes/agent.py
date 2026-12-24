"""AI assistant route — demo-local or live n8n.

No live guard: schema validation first, then non-live callers get
the deterministic demo assistant, live callers go to n8n (async,
it waits on the network) behind the assistant_enabled settings
gate. Demo answers never claim external actions and are audited
like live ones (fix #21); live failures answer 503/504/502.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse

from app.api.deps import (
    body_or_empty,
    get_audit,
    get_demo_assistant,
    get_integrations,
    get_store,
)
from app.core.config import Settings, get_settings
from app.core.constants import SINGLE_OWNER_ID, DataMode
from app.core.security import is_live_request
from app.domain.models import OwnerId
from app.repositories.file_store import FileStore
from app.schemas.agent import parse_agent
from app.services.audit import AuditLog, AuditStatus
from app.services.demo_assistant import DemoAssistant
from app.services.integrations import IntegrationsService, N8nAgentError

router = APIRouter(tags=["agent"])


@router.post("/agent")
async def agent_message(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[FileStore, Depends(get_store)],
    integrations: Annotated[IntegrationsService, Depends(get_integrations)],
    demo_assistant: Annotated[DemoAssistant, Depends(get_demo_assistant)],
    audit: Annotated[AuditLog, Depends(get_audit)],
    payload: Annotated[Any, Body()] = None,
) -> JSONResponse:
    """Demo answer locally; live answer via n8n with audit (Node)."""
    parsed = parse_agent(body_or_empty(request, payload))
    if not is_live_request(request, settings):
        try:
            result = demo_assistant.answer(
                parsed.session_id, parsed.message, parsed.demo_snapshot
            )
        except Exception:
            audit.record(
                "agent_message",
                "ai_assistant",
                parsed.session_id,
                AuditStatus.ERROR,
                DataMode.DEMO,
                "Demo assistant failed on a malformed snapshot",
            )
            return JSONResponse(
                status_code=500,
                content={"ok": False, "error": "Internal server error."},
            )
        audit.record(
            "agent_message",
            "ai_assistant",
            parsed.session_id,
            AuditStatus.SUCCESS,
            DataMode.DEMO,
            "Demo assistant answered locally from the sample workspace",
        )
        return JSONResponse(content=result)
    portal = store.settings.get(OwnerId(SINGLE_OWNER_ID))
    if not portal.ai.assistant_enabled:
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "AI Assistant is currently disabled in Portal Settings.",
            },
        )
    try:
        result = await integrations.call_agent(
            settings, parsed.session_id, parsed.message
        )
    except N8nAgentError as err:
        audit.record(
            "agent_message",
            "ai_assistant",
            parsed.session_id,
            AuditStatus.ERROR,
            DataMode.LIVE,
            str(err),
        )
        return JSONResponse(
            status_code=err.http_status,
            content={
                "ok": False,
                "session_id": parsed.session_id,
                "error": str(err),
            },
        )
    audit.record(
        "agent_message",
        "ai_assistant",
        str(result["session_id"]),
        AuditStatus.SUCCESS,
        DataMode.LIVE,
        f"n8n AI Agent responded in {result['latency_ms']}ms",
    )
    return JSONResponse(content=result)
