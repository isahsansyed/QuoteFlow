"""Post-parity fix #4: rejected quote leaves no inline client."""

from decimal import Decimal
from pathlib import Path

import pytest

from app.core.constants import SINGLE_OWNER_ID
from app.core.exceptions import ValidationFailed
from app.domain.models import Client, ClientStatus, OwnerId
from app.repositories.file_store import FileStore
from app.services.quotes import CreateQuoteInput, QuoteService

OWNER = OwnerId(SINGLE_OWNER_ID)


def test_guardrail_rejection_does_not_persist_inline_client(
    tmp_path: Path,
) -> None:
    """Over-cap adjustment: no orphan client, no ID burned."""
    store = FileStore(tmp_path / "store.json")
    service = QuoteService(
        store.quotes, store.clients, store.services, store.bookings, store.settings
    )
    new_client = Client(
        client_id="",
        full_name="Orphan Risk",
        company="Acme",
        email="orphan@acme.example",
        phone="",
        timezone="UTC",
        preferred_currency="USD",
        status=ClientStatus.LEAD,
        notes="",
        created_at="",
    )
    with pytest.raises(ValidationFailed):
        service.create_quote(
            OWNER,
            CreateQuoteInput(
                client_id=None,
                new_client=new_client,
                service_id="SRV-02",
                units=Decimal(1),
                discount_pct=Decimal(0),
                market_adj_usd=Decimal(99999),
                valid_until="2027-01-31",
                notes="",
                market_notes=None,
                dispatch_to_n8n=False,
            ),
            sheets_configured=False,
        )
    assert len(store.clients.list(OWNER)) == 5
    # Next successful inline create still gets CLI-006 (no ID burn).
    created = service.create_quote(
        OWNER,
        CreateQuoteInput(
            client_id=None,
            new_client=new_client,
            service_id="SRV-02",
            units=Decimal(1),
            discount_pct=Decimal(0),
            market_adj_usd=Decimal(0),
            valid_until="2027-01-31",
            notes="",
            market_notes=None,
            dispatch_to_n8n=False,
        ),
        sheets_configured=False,
    )
    assert created.quote["client_id"] == "CLI-006"
