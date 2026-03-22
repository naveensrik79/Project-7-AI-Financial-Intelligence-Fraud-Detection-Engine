from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any


@dataclass
class ClusterResult:
    cluster_id: str
    node_ids: list[str]
    edge_count: int
    total_amount: float
    average_risk: float
    risky_ratio: float
    ring_edge_count: int
    cluster_score: float
    is_suspicious: bool


def build_adjacency(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> dict[str, set[str]]:
    adj: dict[str, set[str]] = {str(n["id"]): set() for n in nodes if n.get("id") is not None}
    for e in edges:
        s = str(e.get("source") or "")
        t = str(e.get("target") or "")
        if not s or not t:
            continue
        if s not in adj:
            adj[s] = set()
        if t not in adj:
            adj[t] = set()
        adj[s].add(t)
        adj[t].add(s)
    return adj


def connected_components(adj: dict[str, set[str]]) -> list[list[str]]:
    seen: set[str] = set()
    out: list[list[str]] = []
    for start in adj.keys():
        if start in seen:
            continue
        queue: deque[str] = deque([start])
        seen.add(start)
        comp: list[str] = []
        while queue:
            cur = queue.popleft()
            comp.append(cur)
            for nxt in adj.get(cur, set()):
                if nxt in seen:
                    continue
                seen.add(nxt)
                queue.append(nxt)
        out.append(comp)
    return out


def analyze_clusters(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    node_map = {str(n["id"]): n for n in nodes if n.get("id") is not None}
    adj = build_adjacency(nodes, edges)
    comps = connected_components(adj)

    directed = {(str(e.get("source") or ""), str(e.get("target") or "")) for e in edges}
    edge_bucket: dict[tuple[str, str], dict[str, Any]] = {}
    for e in edges:
        s = str(e.get("source") or "")
        t = str(e.get("target") or "")
        if not s or not t:
            continue
        a, b = (s, t) if s <= t else (t, s)
        prev = edge_bucket.get((a, b))
        amt = float(e.get("amount_sum") or 0.0)
        w = int(e.get("weight") or 0)
        if prev is None:
            edge_bucket[(a, b)] = {"weight": w, "amount_sum": amt}
        else:
            prev["weight"] += w
            prev["amount_sum"] += amt

    clusters: list[dict[str, Any]] = []
    for idx, comp in enumerate(comps):
        comp_set = set(comp)
        comp_edges = []
        total_amount = 0.0
        ring_edge_count = 0
        for (a, b), agg in edge_bucket.items():
            if a in comp_set and b in comp_set:
                comp_edges.append((a, b, agg))
                total_amount += float(agg["amount_sum"])
                # ring indicator: reciprocal directed edges exist
                if (a, b) in directed and (b, a) in directed:
                    ring_edge_count += 1

        risks = [float(node_map.get(n, {}).get("risk_score") or 0.0) for n in comp]
        avg_risk = sum(risks) / len(risks) if risks else 0.0
        risky_ratio = (sum(1 for r in risks if r >= 0.6) / len(risks)) if risks else 0.0
        density = 0.0
        n = len(comp)
        if n > 1:
            density = (2 * len(comp_edges)) / (n * (n - 1))

        cluster_score = min(
            1.0,
            0.35 * avg_risk
            + 0.25 * risky_ratio
            + 0.20 * min(1.0, density)
            + 0.20 * min(1.0, ring_edge_count / max(1, len(comp_edges))),
        )
        is_suspicious = bool(
            (n >= 3 and (avg_risk >= 0.65 or risky_ratio >= 0.5))
            or (ring_edge_count >= 2 and len(comp_edges) >= 3)
            or (total_amount >= 100000 and avg_risk >= 0.5)
        )
        clusters.append(
            {
                "cluster_id": f"cluster_{idx+1}",
                "node_ids": comp,
                "node_count": len(comp),
                "edge_count": len(comp_edges),
                "total_amount": round(total_amount, 2),
                "average_risk": round(avg_risk, 4),
                "risky_ratio": round(risky_ratio, 4),
                "ring_edge_count": ring_edge_count,
                "density": round(density, 4),
                "cluster_score": round(cluster_score, 4),
                "is_suspicious": is_suspicious,
            }
        )

    return sorted(clusters, key=lambda c: (not c["is_suspicious"], -c["cluster_score"], -c["node_count"]))

