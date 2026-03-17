# Task Plan: F7 Analytics & Reporting

## 1. Project Scaffolding
- [x] Initialize Next.js 14 project for frontend (`frontend/`)
- [x] Initialize FastAPI project for backend (`backend/`)
- [x] Setup PostgreSQL database connection and basic schema (users, transactions, fraud_alerts)

## 2. API Development (FastAPI)
- [x] Setup `/api/v1/analytics/overview` endpoint
- [x] Setup `/api/v1/analytics/fraud-trends` endpoint
- [x] Setup `/api/v1/analytics/transaction-volume` endpoint
- [x] Setup `/api/v1/analytics/risk-distribution` endpoint
- [x] Setup `/api/v1/analytics/geographic` endpoint
- [x] Setup `/api/v1/analytics/model-performance` endpoint
- [x] Setup `/api/v1/analytics/reports/generate` endpoint

## 3. Frontend Development (Next.js)
- [x] Setup base layout (sidebar, topbar)
- [x] F7.1 Dashboard: Overview metrics
- [x] F7.2 Fraud trend chart
- [x] F7.3 Transaction volume by channel/status
- [x] F7.4 Geographic heatmap
- [x] F7.5 Pattern analysis & model performance
- [x] F7.6 Rule effectiveness report
- [x] F7.7 Custom report builder
- [x] F7.8 Scheduled reports configuration UI

## 4. Testing & Verification
- [x] Write API tests for analytics endpoints (+ve and -ve validation)
- [x] Write component tests for analytics dashboard
- [x] Manual end-to-end testing of the reporting flow
- [x] Reverted to Native Browser Downloads (Chrome Blob compatibility verified)

## 5. Report Delivery Integration
- [x] Implement robust `smtplib` and `email` multipart service for the backend to handle Base64 attachments
- [x] Implement `POST /analytics/reports/email` endpoint to process dynamic Next.js frontend `.csv` and `.pdf` attachments and fire them to recipient addresses via SMTP.
- [x] Scaffold `.env` keys for SMTP_HOST, SMTP_PORT, SMTP_USER, and SMTP_PASSWORD.
