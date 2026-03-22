from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.core.access_control import ensure_network_read, ensure_network_write
from app.db.database import get_db
from app.models.entity import Entity
from app.models.transaction import Transaction, RiskLevel as TxRiskLevel
from app.services.network_analysis_service import analyze_clusters

router = APIRouter()


def _to_entity_node(e: Entity) -> Dict[str, Any]:
    return {
        "id": e.external_id or str(e.id),
        "name": e.name,
        "risk_score": float(e.risk_score) if e.risk_score is not None else 0.0,
        "risk_level": getattr(e.risk_level, "value", e.risk_level),
        "entity_type": getattr(e.entity_type, "value", e.entity_type),
    }


def _parse_iso_dt(v: Optional[str]) -> Optional[datetime]:
    if not v:
        return None
    dt = datetime.fromisoformat(v)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _tx_filters(
    *,
    date_from: Optional[str],
    date_to: Optional[str],
    min_amount: Optional[float],
    max_amount: Optional[float],
    risk_level: Optional[str],
) -> list[Any]:
    filters: list[Any] = [Transaction.destination_entity_id.isnot(None)]
    if date_from:
        dt = _parse_iso_dt(date_from)
        if dt is not None:
            filters.append(Transaction.processed_at >= dt)
    if date_to:
        dt = _parse_iso_dt(date_to)
        if dt is not None:
            if len(date_to) == 10:
                filters.append(Transaction.processed_at < (dt + timedelta(days=1)))
            else:
                filters.append(Transaction.processed_at <= dt)
    if min_amount is not None:
        filters.append(Transaction.amount >= min_amount)
    if max_amount is not None:
        filters.append(Transaction.amount <= max_amount)
    if risk_level:
        try:
            filters.append(Transaction.risk_level == TxRiskLevel(risk_level))
        except Exception:
            pass
    return filters


def _build_cluster_lookup(nodes: list[dict[str, Any]], clusters: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    for c in clusters:
        for nid in c.get("node_ids", []):
            lookup[str(nid)] = c
    for n in nodes:
        cid = str(n.get("id") or "")
        if cid and cid in lookup:
            c = lookup[cid]
            n["cluster_id"] = c["cluster_id"]
            n["is_suspicious_cluster"] = c["is_suspicious"]
            n["cluster_score"] = c["cluster_score"]
    return lookup


@router.get("/graph")
async def graph(
    limit: int = Query(500, ge=1, le=5000),
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    min_amount: Optional[float] = None,
    max_amount: Optional[float] = None,
    risk_level: Optional[str] = None,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> Dict[str, Any]:
    ensure_network_read(principal)
    # Build a lightweight graph from transactions.
    # Nodes: entities involved in the latest transactions.
    # Edges: aggregated counts between (source_entity_id -> destination_entity_id).

    filters = _tx_filters(
        date_from=date_from,
        date_to=date_to,
        min_amount=min_amount,
        max_amount=max_amount,
        risk_level=risk_level,
    )
    tx_pairs = await session.execute(
        select(
            Transaction.source_entity_id,
            Transaction.destination_entity_id,
            func.count(Transaction.id).label("tx_count"),
            func.coalesce(func.sum(Transaction.amount), 0).label("amount_sum"),
        )
        .where(and_(*filters))
        .group_by(Transaction.source_entity_id, Transaction.destination_entity_id)
        .order_by(func.count(Transaction.id).desc())
        .limit(limit)
    )

    pairs = tx_pairs.all()
    dest_ids = {str(d) for _, d, _, _ in pairs if d is not None}
    src_ids = {str(s) for s, _, _, _ in pairs if s is not None}
    all_ids = src_ids.union(dest_ids)
    if not all_ids:
        return {"nodes": [], "edges": []}

    # Load entities by id
    entities = (await session.execute(select(Entity).where(Entity.id.in_(list(all_ids))))).scalars().all()
    ent_map = {str(e.id): e for e in entities}

    nodes = [_to_entity_node(e) for e in entities]
    edges = []
    for s, d, cnt, amt in pairs:
        if s is None or d is None:
            continue
        se = ent_map.get(str(s))
        te = ent_map.get(str(d))
        if not se or not te:
            continue
        edges.append(
            {
                "source": se.external_id or str(se.id),
                "target": te.external_id or str(te.id),
                "weight": int(cnt or 0),
                "amount_sum": float(amt or 0.0),
            }
        )

    clusters = analyze_clusters(nodes, edges)
    _build_cluster_lookup(nodes, clusters)
    suspicious = [c for c in clusters if c.get("is_suspicious")]

    return {
        "nodes": nodes,
        "edges": edges,
        "clusters": clusters,
        "suspicious_clusters": suspicious,
        "summary": {
            "nodes": len(nodes),
            "edges": len(edges),
            "suspicious_clusters": len(suspicious),
        },
    }


@router.get("/entity/{entity_id}/connections")
async def connections(
    entity_id: str,
    depth: int = Query(1, ge=1, le=3),
    neighbor_limit: int = Query(30, ge=1, le=200),
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    min_amount: Optional[float] = None,
    max_amount: Optional[float] = None,
    risk_level: Optional[str] = None,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> Dict[str, Any]:
    ensure_network_read(principal)
    """
    Return neighborhood connections for a given entity.

    Contract used by the frontend network graph "click-to-expand" panel:
    - nodes: entity + neighbors
    - edges: weighted incident edges (source/target are external IDs)
    """
    # Resolve entity by external_id first; fall back to UUID parsing.
    entity = None
    try:
        entity = await session.scalar(select(Entity).where(Entity.external_id == entity_id))
    except Exception:
        entity = None

    if not entity:
        # external_id might actually be a UUID.
        try:
            import uuid as _uuid

            entity = await session.scalar(select(Entity).where(Entity.id == _uuid.UUID(entity_id)))
        except Exception:
            entity = None

    if not entity:
        return {"entity_id": entity_id, "nodes": [], "edges": []}

    base_filters = _tx_filters(
        date_from=date_from,
        date_to=date_to,
        min_amount=min_amount,
        max_amount=max_amount,
        risk_level=risk_level,
    )
    visited = {str(entity.id)}
    frontier = {entity.id}
    all_edges: list[dict[str, Any]] = []
    for _ in range(depth):
        if not frontier:
            break
        rows = (
            await session.execute(
                select(
                    Transaction.source_entity_id,
                    Transaction.destination_entity_id,
                    func.count(Transaction.id).label("tx_count"),
                    func.coalesce(func.sum(Transaction.amount), 0).label("amount_sum"),
                )
                .where(and_(*base_filters))
                .where(or_(Transaction.source_entity_id.in_(list(frontier)), Transaction.destination_entity_id.in_(list(frontier))))
                .group_by(Transaction.source_entity_id, Transaction.destination_entity_id)
                .order_by(func.count(Transaction.id).desc())
                .limit(neighbor_limit)
            )
        ).all()
        next_frontier: set[Any] = set()
        for s, d, w, amt in rows:
            if s is None or d is None:
                continue
            sid = str(s)
            did = str(d)
            all_edges.append({"source_id": sid, "target_id": did, "weight": int(w or 0), "amount_sum": float(amt or 0.0)})
            if sid not in visited:
                visited.add(sid)
                next_frontier.add(s)
            if did not in visited:
                visited.add(did)
                next_frontier.add(d)
        frontier = next_frontier

    entities = (await session.execute(select(Entity).where(Entity.id.in_(list(visited))))).scalars().all()
    emap = {str(e.id): e for e in entities}
    nodes = [_to_entity_node(e) for e in entities]

    edges: list[dict[str, Any]] = []
    for e in all_edges:
        se = emap.get(e["source_id"])
        te = emap.get(e["target_id"])
        if not se or not te:
            continue
        edges.append(
            {
                "source": se.external_id or str(se.id),
                "target": te.external_id or str(te.id),
                "weight": e["weight"],
                "amount_sum": e["amount_sum"],
            }
        )

    clusters = analyze_clusters(nodes, edges)
    _build_cluster_lookup(nodes, clusters)
    return {"entity_id": entity_id, "nodes": nodes, "edges": edges, "clusters": clusters, "depth": depth}


@router.post("/analyze")
async def analyze(payload: Dict[str, Any], session: AsyncSession = Depends(get_db), principal: dict[str, Any] = Depends(get_current_principal)) -> Dict[str, Any]:
    ensure_network_write(principal)
    filters = _tx_filters(
        date_from=payload.get("date_from"),
        date_to=payload.get("date_to"),
        min_amount=payload.get("min_amount"),
        max_amount=payload.get("max_amount"),
        risk_level=payload.get("risk_level"),
    )
    limit = int(payload.get("limit") or 1000)
    limit = max(1, min(5000, limit))
    rows = (
        await session.execute(
            select(
                Transaction.source_entity_id,
                Transaction.destination_entity_id,
                func.count(Transaction.id).label("tx_count"),
                func.coalesce(func.sum(Transaction.amount), 0).label("amount_sum"),
            )
            .where(and_(*filters))
            .group_by(Transaction.source_entity_id, Transaction.destination_entity_id)
            .order_by(func.count(Transaction.id).desc())
            .limit(limit)
        )
    ).all()
    ids = {str(s) for s, _, _, _ in rows if s is not None}.union({str(d) for _, d, _, _ in rows if d is not None})
    if not ids:
        return {"clusters": [], "suspicious_clusters": [], "summary": {"nodes": 0, "edges": 0, "suspicious_clusters": 0}}
    entities = (await session.execute(select(Entity).where(Entity.id.in_(list(ids))))).scalars().all()
    emap = {str(e.id): e for e in entities}
    nodes = [_to_entity_node(e) for e in entities]
    edges: list[dict[str, Any]] = []
    for s, d, w, amt in rows:
        if s is None or d is None:
            continue
        se = emap.get(str(s))
        te = emap.get(str(d))
        if not se or not te:
            continue
        edges.append(
            {
                "source": se.external_id or str(se.id),
                "target": te.external_id or str(te.id),
                "weight": int(w or 0),
                "amount_sum": float(amt or 0.0),
            }
        )
    clusters = analyze_clusters(nodes, edges)
    suspicious = [c for c in clusters if c.get("is_suspicious")]
    return {
        "clusters": clusters,
        "suspicious_clusters": suspicious,
        "summary": {"nodes": len(nodes), "edges": len(edges), "suspicious_clusters": len(suspicious)},
    }

