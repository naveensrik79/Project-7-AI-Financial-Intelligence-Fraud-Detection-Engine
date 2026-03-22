from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx


ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = ROOT / "test_results"
API_BASE = "http://127.0.0.1:8000/api/v1"
WEB_BASE = "http://127.0.0.1:3001"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ok(result: dict[str, Any], name: str, detail: str, extra: dict[str, Any] | None = None) -> None:
    row = {"name": name, "status": "pass", "detail": detail, "timestamp": now_iso()}
    if extra:
        row["extra"] = extra
    result["checks"].append(row)


def fail(result: dict[str, Any], name: str, detail: str, extra: dict[str, Any] | None = None) -> None:
    row = {"name": name, "status": "fail", "detail": detail, "timestamp": now_iso()}
    if extra:
        row["extra"] = extra
    result["checks"].append(row)


def assert_status(resp: httpx.Response, expected: int, message: str) -> None:
    if resp.status_code != expected:
        raise RuntimeError(f"{message}: expected {expected}, got {resp.status_code}, body={resp.text[:200]}")


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out_json = RESULTS_DIR / "deep_e2e_results.json"
    out_md = RESULTS_DIR / "deep_e2e_results.md"

    result: dict[str, Any] = {
        "started_at": now_iso(),
        "api_base": API_BASE,
        "web_base": WEB_BASE,
        "checks": [],
    }

    try:
        with httpx.Client(timeout=45.0) as web:
            for route in [
                "/",
                "/login",
                "/dashboard",
                "/transactions",
                "/fraud-alerts",
                "/cases",
                "/analytics",
                "/reports",
                "/ml-registry",
                "/watchlists",
                "/network-graph",
                "/settings",
            ]:
                resp = web.get(f"{WEB_BASE}{route}", follow_redirects=True)
                if resp.status_code == 200 and "Internal Server Error" not in resp.text:
                    ok(result, f"frontend:{route}", "reachable")
                else:
                    fail(result, f"frontend:{route}", f"status={resp.status_code}")
    except Exception as exc:
        fail(result, "frontend:routes", f"exception: {exc}")

    try:
        with httpx.Client(timeout=60.0) as client:
            login = client.post(
                f"{API_BASE}/auth/login",
                json={"email": "admin@finshield.local", "password": "Admin123!@#"},
            )
            assert_status(login, 200, "login failed")
            token = login.json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}
            ok(result, "backend:auth/login", "login successful")

            ent = client.get(f"{API_BASE}/entities?page=1&page_size=80", headers=headers)
            assert_status(ent, 200, "entities list failed")
            entities = ent.json().get("items", [])
            if len(entities) < 3:
                raise RuntimeError("not enough entities for deep test")
            ok(result, "backend:entities/list", f"loaded {len(entities)} entities")

            csv = "list_name,list_type,entity_name,source\nImported,custom,Deep CSV A,import\nImported,custom,Deep CSV B,import"
            w_import = client.post(f"{API_BASE}/watchlists/import", headers=headers, json={"csv_text": csv})
            assert_status(w_import, 200, "watchlist csv import failed")
            ok(result, "backend:watchlists/import", "csv imported", {"created": w_import.json().get("created")})

            screen = client.post(
                f"{API_BASE}/watchlists/screen",
                headers=headers,
                json={"name": "Deep CSV A", "match_threshold": 0.7},
            )
            assert_status(screen, 200, "watchlist screen failed")
            ok(result, "backend:watchlists/screen", "screen endpoint working")

            bulk = client.post(f"{API_BASE}/watchlists/bulk-screen", headers=headers, json={"match_threshold": 0.75, "limit": 300})
            assert_status(bulk, 200, "watchlist bulk screen failed")
            ok(result, "backend:watchlists/bulk-screen", "bulk screen endpoint working")

            src = entities[0]["id"]
            dst = entities[1]["id"]
            for i in range(18):
                tx_payload = {
                    "external_id": f"deep-online-{uuid.uuid4()}",
                    "source_entity_id": src,
                    "destination_entity_id": dst,
                    "amount": 100 + i,
                    "currency": "USD",
                    "transaction_type": "payment",
                    "channel": "online",
                    "status": "completed",
                    "processed_at": now_iso(),
                    "fraud_score": 0.82,
                    "risk_level": "high",
                }
                r = client.post(f"{API_BASE}/transactions", headers=headers, json=tx_payload)
                assert_status(r, 200, "online transaction ingest failed")
            for i in range(6):
                tx_payload = {
                    "external_id": f"deep-batch-{uuid.uuid4()}",
                    "source_entity_id": src,
                    "destination_entity_id": dst,
                    "amount": 250 + i,
                    "currency": "USD",
                    "transaction_type": "transfer",
                    "channel": "ach",
                    "status": "completed",
                    "processed_at": now_iso(),
                    "fraud_score": 0.5,
                    "risk_level": "medium",
                }
                r = client.post(f"{API_BASE}/transactions", headers=headers, json=tx_payload)
                assert_status(r, 200, "batch transaction ingest failed")
            ok(result, "backend:transactions/ingest", "inserted streaming and batch traffic")

            time.sleep(1.0)
            volume = client.get(f"{API_BASE}/analytics/transaction-volume", headers=headers)
            assert_status(volume, 200, "transaction-volume failed")
            by_channel = volume.json().get("by_channel", {})
            online_total = sum(float(by_channel.get(k, 0)) for k in ["online", "mobile", "pos", "atm"])
            batch_total = sum(float(by_channel.get(k, 0)) for k in ["wire", "ach"])
            mode = "online" if online_total >= batch_total else "batch"
            ok(
                result,
                "backend:dashboard/mode-signal",
                f"mode computable from channel volume: {mode}",
                {"online_total": online_total, "batch_total": batch_total},
            )

            graph_m = client.get(f"{API_BASE}/network/graph?risk_level=medium", headers=headers)
            graph_h = client.get(f"{API_BASE}/network/graph?risk_level=high", headers=headers)
            assert_status(graph_m, 200, "network graph medium failed")
            assert_status(graph_h, 200, "network graph high failed")
            m_edges = len(graph_m.json().get("edges", []))
            h_edges = len(graph_h.json().get("edges", []))
            if m_edges > 0 and h_edges > 0:
                ok(result, "backend:network-graph", "medium/high graph populated", {"medium_edges": m_edges, "high_edges": h_edges})
            else:
                fail(result, "backend:network-graph", "graph returned empty edges", {"medium_edges": m_edges, "high_edges": h_edges})

            for ep in [
                "/analytics/overview",
                "/analytics/fraud-trends?period=daily",
                "/analytics/model-performance",
                "/analytics/rule-effectiveness",
                "/fraud-alerts?page=1&page_size=50",
                "/cases?page=1&page_size=50",
                "/models?page=1&page_size=50",
                "/settings",
            ]:
                r = client.get(f"{API_BASE}{ep}", headers=headers)
                if r.status_code == 200:
                    ok(result, f"backend:{ep}", "ok")
                else:
                    fail(result, f"backend:{ep}", f"status={r.status_code}", {"body": r.text[:160]})

    except Exception as exc:
        fail(result, "backend:test-suite", f"exception: {exc}")

    passed = sum(1 for c in result["checks"] if c["status"] == "pass")
    failed = sum(1 for c in result["checks"] if c["status"] == "fail")
    result["finished_at"] = now_iso()
    result["summary"] = {"passed": passed, "failed": failed, "total": passed + failed}

    out_json.write_text(json.dumps(result, indent=2), encoding="utf-8")

    lines = [
        "# Deep E2E Validation Results",
        "",
        f"- Started: {result['started_at']}",
        f"- Finished: {result['finished_at']}",
        f"- Passed: {passed}",
        f"- Failed: {failed}",
        "",
        "## Checks",
    ]
    for c in result["checks"]:
        emoji = "PASS" if c["status"] == "pass" else "FAIL"
        lines.append(f"- [{emoji}] {c['name']} -> {c['detail']}")
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(json.dumps(result["summary"]))


if __name__ == "__main__":
    main()
