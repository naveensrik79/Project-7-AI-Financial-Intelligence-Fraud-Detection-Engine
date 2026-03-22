from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies import get_current_principal
from app.api.router import api_router
from app.services.analytics_service import AnalyticsService

_scheduled_reports_store: list[dict] = []


async def mock_get_dashboard_overview(_session) -> dict:
    return {
        "transactions_today": 1000,
        "transactions_week": 7000,
        "transactions_month": 30000,
        "fraud_rate": 0.02,
        "alert_count": 12,
        "avg_fraud_score": 0.41,
        "top_risk_entities": [{"id": "ent-1", "name": "Acme", "risk_score": 0.93}],
    }


async def mock_get_fraud_trends(_session, period: str) -> list[dict]:
    return [{"timestamp": "2026-03-01", "fraud_count": 5, "legitimate_count": 95}]


async def mock_get_transaction_volume(_session) -> dict:
    return {"by_channel": {"wire": 1200}, "by_status": {"completed": 1180, "flagged": 20}}


async def mock_get_geographic_heatmap(_session) -> list[dict]:
    return [{"country_code": "US", "transaction_count": 100, "fraud_count": 2}]


async def mock_get_model_performance(_session) -> list[dict]:
    return [
        {
            "model_name": "fraud_classifier_xgb",
            "accuracy": 0.9,
            "precision": 0.85,
            "recall": 0.8,
            "f1_score": 0.82,
        }
    ]


async def mock_get_rule_effectiveness(_session) -> list[dict]:
    return [{"rule_name": "High Velocity Transfer", "hit_count": 120, "false_positive_rate": 0.05}]


async def mock_generate_report(_session, _request) -> dict:
    return {
        "status": "success",
        "message": "ok",
        "download_url": "mock-download-url",
        "filename": "FinShield_Report_mock.csv",
        "content_type": "text/csv",
        "base64_content": "",
    }


async def mock_schedule_report(_session, task) -> dict:
    report_id = "task-1"
    _scheduled_reports_store.append(
        {
            "id": report_id,
            "frequency": task.frequency,
            "email_recipients": task.email_recipients,
            "status": "active",
        }
    )
    return {"status": "scheduled", "task_id": report_id, "message": "scheduled"}


async def mock_get_scheduled_reports(_session) -> list[dict]:
    return [
        {
            "id": r["id"],
            "frequency": r["frequency"],
            "email_recipients": r["email_recipients"],
            "status": r["status"],
            "created_at": "2026-03-17T00:00:00Z",
        }
        for r in _scheduled_reports_store
    ]


# Patch AnalyticsService methods so unit tests do not depend on a live database.
AnalyticsService.get_dashboard_overview = staticmethod(mock_get_dashboard_overview)
AnalyticsService.get_fraud_trends = staticmethod(mock_get_fraud_trends)
AnalyticsService.get_transaction_volume = staticmethod(mock_get_transaction_volume)
AnalyticsService.get_geographic_heatmap = staticmethod(mock_get_geographic_heatmap)
AnalyticsService.get_model_performance = staticmethod(mock_get_model_performance)
AnalyticsService.get_rule_effectiveness = staticmethod(mock_get_rule_effectiveness)
AnalyticsService.generate_report = staticmethod(mock_generate_report)
AnalyticsService.schedule_report = staticmethod(mock_schedule_report)
AnalyticsService.get_scheduled_reports = staticmethod(mock_get_scheduled_reports)


# Create a clean app instance for testing
app = FastAPI()
app.include_router(api_router, prefix="/api/v1")


async def _test_principal() -> dict:
    return {
        "auth": "jwt",
        "id": "00000000-0000-0000-0000-000000000099",
        "email": "analyst@test.local",
        "role": "analyst",
        "scopes": [],
        "api_key_id": None,
    }


app.dependency_overrides[get_current_principal] = _test_principal
client = TestClient(app)

def test_get_dashboard_overview():
    response = client.get("/api/v1/analytics/overview")
    assert response.status_code == 200
    data = response.json()
    assert "transactions_today" in data
    assert "fraud_rate" in data
    assert "top_risk_entities" in data
    assert len(data["top_risk_entities"]) > 0

def test_get_fraud_trends():
    for period in ["daily", "weekly", "monthly", "hourly"]:
        response = client.get(f"/api/v1/analytics/fraud-trends?period={period}")
        assert response.status_code == 200
        data = response.json()
        assert len(data) > 0
        assert "fraud_count" in data[0]

def test_get_transaction_volume():
    response = client.get("/api/v1/analytics/transaction-volume")
    assert response.status_code == 200
    data = response.json()
    assert "by_channel" in data
    assert "by_status" in data

def test_get_geographic_heatmap():
    response = client.get("/api/v1/analytics/geographic")
    assert response.status_code == 200
    data = response.json()
    assert len(data) > 0
    assert "country_code" in data[0]

def test_get_model_performance():
    response = client.get("/api/v1/analytics/model-performance")
    assert response.status_code == 200
    data = response.json()
    assert len(data) > 0
    assert "f1_score" in data[0]

def test_get_rule_effectiveness():
    response = client.get("/api/v1/analytics/rule-effectiveness")
    assert response.status_code == 200
    data = response.json()
    assert len(data) > 0
    assert "hit_count" in data[0]

def test_generate_report():
    payload = {
        "metrics": ["transactions"],
        "start_date": "2026-03-01",
        "end_date": "2026-03-15",
        "format": "csv"
    }
    response = client.post("/api/v1/analytics/reports/generate", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert "download_url" in data

def test_schedule_report():
    _scheduled_reports_store.clear()
    
    payload = {
        "frequency": "daily",
        "email_recipients": ["test@example.com"],
        "report_config": {
            "metrics": ["transactions"],
            "start_date": "auto",
            "end_date": "auto",
            "format": "csv"
        }
    }
    
    # Test POST
    post_response = client.post("/api/v1/analytics/reports/schedule", json=payload)
    assert post_response.status_code == 200
    post_data = post_response.json()
    assert post_data["status"] == "scheduled"
    
    # Test GET
    get_response = client.get("/api/v1/analytics/reports/schedule")
    assert get_response.status_code == 200
    get_data = get_response.json()
    
    assert get_data[0]["frequency"] == "daily"
    assert get_data[0]["status"] == "active"

def test_generate_report_negative():
    # Missing required fields
    response = client.post("/api/v1/analytics/reports/generate", json={})
    assert response.status_code == 422

def test_schedule_report_negative():
    # Missing email_recipients and report_config
    response = client.post("/api/v1/analytics/reports/schedule", json={
        "frequency": "daily"
    })
    assert response.status_code == 422
