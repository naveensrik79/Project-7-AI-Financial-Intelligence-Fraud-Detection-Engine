from __future__ import annotations

import datetime
import difflib
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.sanctions_api import SanctionsApiClient
from app.models.entity import Entity
from app.models.fraud_alert import AlertSeverity, AlertStatus, AlertType, FraudAlert
from app.models.transaction import Transaction
from app.models.watchlist import Watchlist, WatchlistType
from app.models.watchlist_screening_hit import WatchlistScreeningHit
from app.services.risk_scoring_service import recompute_entity_risk


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, (a or "").lower().strip(), (b or "").lower().strip()).ratio()


def _severity_for_score(score: float) -> AlertSeverity:
    if score >= 0.95:
        return AlertSeverity.critical
    if score >= 0.9:
        return AlertSeverity.high
    return AlertSeverity.medium


def _confidence_for_score(score: float, threshold: float) -> float:
    # confidence is normalized relative to threshold and clipped
    if threshold <= 0:
        return min(1.0, score)
    v = score / threshold
    return max(0.0, min(1.0, v))


async def screen_name_against_watchlists(
    *,
    session: AsyncSession,
    source_name: str,
    threshold: float = 0.8,
    entity_id: uuid.UUID | None = None,
    transaction_id: uuid.UUID | None = None,
    create_alerts: bool = True,
) -> list[dict[str, Any]]:
    rows = (await session.execute(select(Watchlist).where(Watchlist.is_active == True))).scalars().all()  # noqa: E712
    matches: list[dict[str, Any]] = []
    for w in rows:
        score = _similarity(source_name, str(w.entity_name))
        if score < threshold:
            continue
        confidence = _confidence_for_score(score, threshold)
        hit = WatchlistScreeningHit(
            entity_id=entity_id,
            transaction_id=transaction_id,
            watchlist_id=w.id,
            source_name=str(source_name),
            matched_name=str(w.entity_name),
            match_score=score,
            threshold_used=threshold,
            confidence_score=confidence,
            details={
                "list_name": w.list_name,
                "list_type": (w.list_type.value if hasattr(w.list_type, "value") else w.list_type),
                "source": w.source,
            },
        )
        session.add(hit)
        match_item = {
            "watchlist_id": str(w.id),
            "list_name": w.list_name,
            "list_type": w.list_type.value if hasattr(w.list_type, "value") else w.list_type,
            "entity_name": w.entity_name,
            "match_score": score,
            "confidence_score": confidence,
        }
        matches.append(match_item)

        if create_alerts and entity_id is not None and transaction_id is not None:
            # Avoid noisy duplicate open alerts for the same transaction + watchlist.
            existing = await session.scalar(
                select(FraudAlert)
                .where(
                    FraudAlert.transaction_id == transaction_id,
                    FraudAlert.alert_type == AlertType.watchlist_match,
                    FraudAlert.status.in_([AlertStatus.open, AlertStatus.investigating, AlertStatus.escalated]),
                )
                .limit(1)
            )
            if existing is None:
                alert = FraudAlert(
                    transaction_id=transaction_id,
                    entity_id=entity_id,
                    alert_type=AlertType.watchlist_match,
                    severity=_severity_for_score(score),
                    status=AlertStatus.open,
                    title=f"Watchlist hit: {w.list_name}",
                    description=f"Entity name '{source_name}' matched watchlist '{w.entity_name}' from {w.list_name}.",
                    confidence_score=confidence,
                    evidence={
                        "watchlist_id": str(w.id),
                        "list_name": w.list_name,
                        "list_type": w.list_type.value if hasattr(w.list_type, "value") else w.list_type,
                        "source_name": source_name,
                        "matched_name": w.entity_name,
                        "match_score": score,
                        "confidence_score": confidence,
                    },
                )
                session.add(alert)

    matches.sort(key=lambda m: m["match_score"], reverse=True)
    return matches


async def screen_entity(
    *,
    session: AsyncSession,
    entity: Entity,
    threshold: float = 0.8,
    transaction_id: uuid.UUID | None = None,
    create_alerts: bool = True,
) -> list[dict[str, Any]]:
    matches = await screen_name_against_watchlists(
        session=session,
        source_name=entity.name or "",
        threshold=threshold,
        entity_id=entity.id,
        transaction_id=transaction_id,
        create_alerts=create_alerts,
    )
    if matches:
        entity.is_watchlisted = True
        await recompute_entity_risk(session=session, entity=entity, reason="watchlist_match", transaction_id=str(transaction_id) if transaction_id else None)
    return matches


async def bulk_screen_entities(
    *,
    session: AsyncSession,
    threshold: float = 0.8,
    limit: int = 500,
) -> dict[str, Any]:
    entities = (await session.execute(select(Entity).order_by(Entity.created_at.desc()).limit(limit))).scalars().all()
    screened = 0
    with_matches = 0
    top_hits: list[dict[str, Any]] = []
    for e in entities:
        screened += 1
        matches = await screen_entity(session=session, entity=e, threshold=threshold, create_alerts=False)
        if matches:
            with_matches += 1
            top_hits.append({"entity_id": str(e.id), "entity_name": e.name, "best_match": matches[0]})
    return {"screened": screened, "with_matches": with_matches, "top_hits": top_hits[:50]}


async def sync_external_sanctions(
    *,
    session: AsyncSession,
    source: str,
    replace_existing: bool = False,
) -> dict[str, Any]:
    entries = SanctionsApiClient.fetch(source)
    if not entries:
        return {"source": source, "created": 0, "skipped": 0}

    source_label = source.upper()
    if replace_existing:
        existing = (await session.execute(select(Watchlist).where(Watchlist.source.ilike(source_label)))).scalars().all()
        for e in existing:
            session.delete(e)

    created = 0
    skipped = 0
    for item in entries:
        exists = await session.scalar(
            select(Watchlist)
            .where(Watchlist.source.ilike(source_label))
            .where(Watchlist.entity_name == item["entity_name"])
            .limit(1)
        )
        if exists:
            skipped += 1
            continue
        row = Watchlist(
            list_name=item["list_name"],
            list_type=WatchlistType.sanctions,
            entity_name=item["entity_name"],
            entity_identifiers={"name": item["entity_name"], "provider": source_label},
            source=source_label,
            match_score=None,
            is_active=True,
            expires_at=None,
        )
        session.add(row)
        created += 1

    return {"source": source_label, "created": created, "skipped": skipped}

