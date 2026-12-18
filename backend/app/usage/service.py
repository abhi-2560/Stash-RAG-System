"""The usage ledger: what each tenant's use of the model cost. Rows are only ever added, so
it stays right after documents are deleted. Callers commit."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import UsageEvent
from app.usage.metering import MeteredLLM

Kind = Literal["question", "document"]

MILLION = Decimal(1_000_000)


def cost_of(model: str, tokens_in: int, tokens_out: int) -> Decimal | None:
    """In US dollars at list price; None for a model without a price in the settings."""
    price = get_settings().model_prices.get(model)
    if price is None:
        return None
    spent_in, spent_out = (Decimal(str(amount)) for amount in price)
    return (tokens_in * spent_in + tokens_out * spent_out) / MILLION


def record(session: Session, meter: MeteredLLM, *, tenant_id: UUID, kind: Kind) -> Decimal | None:
    """Save what the meter counted since last time. Returns the total cost, or None if
    nothing was counted or a model has no price."""
    total: dict[str, list[int]] = {}
    estimated: set[str] = set()
    for call in meter.drain():
        tokens = total.setdefault(call.model, [0, 0])
        tokens[0] += call.tokens_in
        tokens[1] += call.tokens_out
        if call.estimated:
            estimated.add(call.model)
    costs = []
    for model, (tokens_in, tokens_out) in total.items():
        cost = cost_of(model, tokens_in, tokens_out)
        costs.append(cost)
        session.add(
            UsageEvent(
                tenant_id=tenant_id,
                kind=kind,
                model=model,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                estimated=model in estimated,
                cost_usd=cost,
            )
        )
    return sum(costs, Decimal()) if costs and None not in costs else None


def by_tenant(session: Session, *, start: datetime, stop: datetime) -> list[dict[str, Any]]:
    """Every tenant, with its totals today and its use between start and stop. Counts only:
    the database function reads across tenants, which the app's role otherwise can't."""
    rows = session.execute(
        text("SELECT * FROM usage_by_tenant(:start, :stop)"), {"start": start, "stop": stop}
    )
    return [dict(row) for row in rows.mappings()]
