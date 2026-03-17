import pytest
from fastapi.testclient import TestClient
from app.api.router import api_router
from fastapi import FastAPI
from app.services.analytics_service import AnalyticsService

# Create a clean app instance for testing
app = FastAPI()
app.include_router(api_router, prefix="/api/v1")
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
    # Clear the in-memory array for clean test
    AnalyticsService._scheduled_reports = []
    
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
