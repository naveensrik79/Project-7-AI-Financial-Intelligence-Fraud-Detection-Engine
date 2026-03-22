import httpx
import os
import time
import uuid
from datetime import datetime, timezone


def main() -> None:
    base = "http://127.0.0.1:8000"
    api = f"{base}/api/v1"

    client = httpx.Client(timeout=30)

    login = client.post(
        f"{api}/auth/login",
        json={"email": "admin@finshield.local", "password": "Admin123!@#"},
    )
    login.raise_for_status()
    access = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {access}"}

    # Enable feature flags so runtime integrations (webhooks/email/sms outbox) are exercised.
    try:
        client.put(
            f"{api}/settings",
            headers=headers,
            json={"feature_flags": {"ml_enabled": False, "rules_enabled": False, "integrations_enabled": True}},
        ).raise_for_status()
        print("[demo] enabled integrations_enabled=true in /settings")
    except Exception as e:
        print(f"[demo] WARN: failed to update /settings feature_flags: {e}")

    # Get current notification preferences + set a minimal gating policy for demo.
    try:
        pref = client.get(f"{api}/notifications/preferences", headers=headers).json()
        print(f"[demo] current notification preferences inherited={pref.get('inherited')}")

        # Ensure we only gate on the event we expect the ingest pipeline to emit.
        client.put(
            f"{api}/notifications/preferences",
            headers=headers,
            json={
                "enabled_events": ["new_alert"],
                # Ensure high severity can route to in_app + email (if configured).
                "severity_channels": {"high": {"in_app": True, "email": True, "sms": False}},
            },
        ).raise_for_status()
        print("[demo] set /notifications/preferences for event=new_alert")
    except Exception as e:
        print(f"[demo] WARN: notifications preferences not updated: {e}")

    ent = client.get(f"{api}/entities?page=1&page_size=10", headers=headers).json()

    chosen_ext_id = None
    chosen_conn = None
    for item in ent.get("items", []):
        candidate_ext_id = item.get("external_id")
        if not candidate_ext_id:
            continue
        c = client.get(f"{api}/network/entity/{candidate_ext_id}/connections", headers=headers).json()
        edges = len(c.get("edges", []))
        if edges > 0:
            chosen_ext_id = candidate_ext_id
            chosen_conn = c
            break

    if not chosen_ext_id:
        chosen_ext_id = ent["items"][0]["external_id"]
        chosen_conn = client.get(f"{api}/network/entity/{chosen_ext_id}/connections", headers=headers).json()

    print(f"[demo] picked entity.external_id={chosen_ext_id}")
    print(f"[demo] connections nodes={len(chosen_conn.get('nodes', []))} edges={len(chosen_conn.get('edges', []))}")

    # Capture outbox sizes before ingest.
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    email_outbox = os.path.join(repo_root, "email_outbox")
    sms_outbox = os.path.join(repo_root, "sms_outbox")
    os.makedirs(email_outbox, exist_ok=True)
    os.makedirs(sms_outbox, exist_ok=True)
    before_email = len([f for f in os.listdir(email_outbox) if f.endswith(".eml")])
    before_sms = len([f for f in os.listdir(sms_outbox) if f.endswith(".txt")])

    txs = client.get(f"{api}/transactions?page=1&page_size=50", headers=headers).json()
    chosen_tx_id = txs["items"][0]["id"]
    chosen_sim = None
    for item in txs.get("items", []):
        candidate_tx_id = item.get("id")
        if not candidate_tx_id:
            continue
        sim = client.get(f"{api}/transactions/{candidate_tx_id}/similar", headers=headers).json()
        if sim.get("total", 0) > 0:
            chosen_tx_id = candidate_tx_id
            chosen_sim = sim
            break
    if not chosen_sim:
        chosen_sim = client.get(f"{api}/transactions/{chosen_tx_id}/similar", headers=headers).json()

    print(f"[demo] picked transaction.id={chosen_tx_id}")
    print(f"[demo] similar total={chosen_sim.get('total')} items={len(chosen_sim.get('items', []))}")

    # Trigger an ingest with explicit fraud_score/status so we generate at least one alert.
    # This is best-effort for demo environments; if no alerts are produced, we still validate endpoints.
    try:
        entities = ent.get("items", [])
        if entities:
            src_id = entities[0].get("id")
            payload = {
                "external_id": f"demo-tx-{uuid.uuid4()}",
                "source_entity_id": src_id,
                "destination_entity_id": None,
                "amount": 12_000.00,
                "currency": "USD",
                "transaction_type": "payment",
                "channel": "wire",
                "status": "flagged",
                "processed_at": datetime.now(timezone.utc).isoformat(),
                    "fraud_score": 1.0,
                "risk_level": "critical",
            }
            ingest_resp = client.post(f"{api}/transactions", headers=headers, json=payload)
            ingest_resp.raise_for_status()
            print(f"[demo] ingest transaction => {ingest_resp.json()}")
    except Exception as e:
        print(f"[demo] WARN: ingest failed: {e}")

    # Notifications unread badge + mark-as-read validation.
    try:
        unread_before = client.get(f"{api}/notifications/unread-count", headers=headers).json()
        print(f"[demo] unread_count(before)={unread_before.get('unread_count')}")

        client.put(f"{api}/notifications/read-all", headers=headers).raise_for_status()
        unread_after = client.get(f"{api}/notifications/unread-count", headers=headers).json()
        print(f"[demo] unread_count(after)={unread_after.get('unread_count')}")
    except Exception as e:
        print(f"[demo] WARN: notification unread/read-all not validated: {e}")

    # Webhooks: best-effort check that runtime dispatch attempts were recorded.
    try:
        webhooks_before = client.get(f"{api}/webhooks", headers=headers).json()
        if webhooks_before.get("items"):
            # Attempt a deterministic test delivery to validate HMAC contract + retry handling.
            wid = webhooks_before["items"][0]["id"]
            test_res = client.post(f"{api}/webhooks/{wid}/test", headers=headers, json={"event": "test"})
            print(f"[demo] webhook test response: {test_res.json()}")

        # Poll briefly for last_triggered_at updates after ingest.
        time.sleep(1.0)
        webhooks_after = client.get(f"{api}/webhooks", headers=headers).json()
        if webhooks_after.get("items"):
            first = webhooks_after["items"][0]
            print(f"[demo] webhook first last_triggered_at={first.get('last_triggered_at')}")
    except Exception as e:
        print(f"[demo] WARN: webhook runtime not validated: {e}")

    # Outbox sizes after ingest (F13.2/F13.3 dev fallback).
    after_email = len([f for f in os.listdir(email_outbox) if f.endswith(".eml")])
    after_sms = len([f for f in os.listdir(sms_outbox) if f.endswith(".txt")])
    print(f"[demo] email outbox delta={after_email-before_email} sms outbox delta={after_sms-before_sms}")

    aud_csv = client.get(f"{api}/audit/export?format=csv&max_records=5", headers=headers)
    aud_json = client.get(f"{api}/audit/export?format=json&max_records=5", headers=headers)
    print(f"[demo] audit csv status={aud_csv.status_code} filename={aud_csv.json().get('filename')}")
    print(f"[demo] audit json status={aud_json.status_code} filename={aud_json.json().get('filename')}")

    overview = client.get(f"{api}/analytics/overview", headers=headers).json()
    trends = client.get(f"{api}/analytics/fraud-trends?period=daily", headers=headers).json()
    volume = client.get(f"{api}/analytics/transaction-volume", headers=headers).json()
    geo = client.get(f"{api}/analytics/geographic", headers=headers).json()
    model_perf = client.get(f"{api}/analytics/model-performance", headers=headers).json()
    rule_eff = client.get(f"{api}/analytics/rule-effectiveness", headers=headers).json()
    print(f"[demo] analytics.overview keys={sorted(list(overview.keys()))[:8]}...")
    print(
        f"[demo] analytics points: trends={len(trends)} volume_keys={list(volume.keys())} geo={len(geo)} model_perf={len(model_perf)} rule_eff={len(rule_eff)}"
    )

    rep_csv = client.post(
        f"{api}/analytics/reports/generate",
        headers=headers,
        json={
            "metrics": ["transactions"],
            "start_date": "2026-03-01",
            "end_date": "2026-03-15",
            "format": "csv",
            "report_types": ["dashboard_summary"],
        },
    )
    rep_pdf = client.post(
        f"{api}/analytics/reports/generate",
        headers=headers,
        json={
            "metrics": ["transactions"],
            "start_date": "2026-03-01",
            "end_date": "2026-03-15",
            "format": "pdf",
            "report_types": ["dashboard_summary"],
        },
    )
    rep_csv.raise_for_status()
    rep_pdf.raise_for_status()

    rep_csv_json = rep_csv.json()
    rep_pdf_json = rep_pdf.json()
    print(
        "[demo] report csv",
        rep_csv_json.get("filename"),
        "base64_len=",
        len(rep_csv_json.get("base64_content") or ""),
    )
    print(
        "[demo] report pdf",
        rep_pdf_json.get("filename"),
        "base64_len=",
        len(rep_pdf_json.get("base64_content") or ""),
    )


if __name__ == "__main__":
    main()

