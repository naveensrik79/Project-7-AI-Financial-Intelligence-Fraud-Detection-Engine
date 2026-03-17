# Implementation Plan: F7 Analytics & Reporting

The workspace currently only contains documentation, project rules, and architecture specs—there is no existing source code (`frontend/` or `backend/`). To implement **F7 Analytics & Reporting** "end to end", we must first scaffold the foundational application structure, and then build the Analytics Module.

## Goal
Scaffold the base project structure as defined in `docs/ARCHITECTURE.md` (Next.js 14 frontend, FastAPI backend) and fully build out the Analytics and Reporting module (F7.1 to F7.8) with mock or real data processing structures. 

## Proposed Changes

### 1. Project Scaffolding
- Initialize the backend using FastAPI.
  - Setup core app structure: `main.py`, router, dummy database/model layout (`app/models/`, `app/schemas/`).
  - Introduce SQLAlchemy logic for querying transactions/alerts.
- Initialize the frontend using Next.js 14 App Router, React 18, Tailwind, and Recharts.
  - Setup UI components (dashboard layout, sidebars, charts).

### 2. Backend (FastAPI API for Analytics)
We will implement the following API endpoints under `app/api/v1/analytics.py` (matching `docs/API_SPEC.md`):
- `GET /analytics/overview` - Dashboard summary (F7.1)
- `GET /analytics/fraud-trends` - Time series logic (F7.2)
- `GET /analytics/transaction-volume` - Volume by status/channel (F7.3)
- `GET /analytics/geographic` - Geographic heatmap data (F7.4)
- `GET /analytics/model-performance` - Model metrics (F7.5)
- `GET /analytics/reports` - Rule effectiveness & Custom reports (F7.6, F7.7)
- `POST /analytics/reports/email` - SMTP Email Service Delivery (New Feature)
  - Uses `smtplib` and `email` modules to securely construct Multipart emails containing base64 decoded attachments and deliver them via external SMTP relays to given domains.

### 3. Frontend (Next.js Dashboard for Analytics)
We will create the React pages and visual charts using Tailwind and Recharts.
- `src/app/(dashboard)/analytics/page.tsx`: Combined metrics, alert counts, top entities (F7.1)
- `src/components/charts/fraud-trend-chart.tsx`: (F7.2)
- `src/components/charts/geo-heatmap.tsx`: (F7.4)
- `src/components/charts/model-performance-chart.tsx`: (F7.5)
- `src/app/(dashboard)/analytics/reports/page.tsx`: Custom report builder & exports to CSV (F7.7, F7.8)

## Verification Plan

### Automated Tests
- Unit Tests (Backend): Verify API endpoints in FastAPI return valid JSON structures for analytics using `pytest`.
- Unit Tests (Frontend): Utilize `vitest` to verify chart rendering mechanisms and data mappings.

### Manual Verification
- We will boot up both the FastAPI backend and Next.js frontend locally using `npm run dev` and `uvicorn main:app --reload`.
- We will seed dummy database records (transactions and fraud alerts).
- We will use the browser subagent to verify that all charts render correctly in the browser, custom reports generate CSVs, and dashboard filters function successfully.

### Test Results
**Backend Unit Tests (+ve and -ve validation):**
- `/overview`, `/fraud-trends`, `/transaction-volume`, `/geographic`, `/model-performance`, `/rule-effectiveness`, `/reports/schedule`, `/reports/generate`: **ALL 10 Endpoints PASSED.** 
- 8 Positive Tests validate schema composition, payload execution, and database fallback. 
- 2 Negative Tests validate Pydantic 422 Unprocessable Entity boundaries on missing API arguments.
- Output: `================ 10 passed in 0.44s ================`. 

**Frontend Report Generation (CSV & PDF Tests):**
- **CSV Data Validation**: `finshield_test_report.csv` parses successfully revealing dynamic rows containing daily counts of Transactions, Fraudulence, Fraud Rate, Active Alerts, and the Top Triggered Rule for that day.
- **PDF Formatting Validation**: `finshield_test_report.pdf` generates successfully as a multi-page document featuring custom styling, report header statistics, rule mapping lines, and formatted table outputs built via `jsPDF`. UI provides robust fallback links with explicit `download=""` filenames to bypass WebView auto-trigger restrictions. Validated visually and analytically.

**Cloud-Native Email & Scheduler Integration Tests:**
- Automatically dispatching native email attachments arrayed by recipient:
![Custom Report Success](./test_results/custom_report_generated_1773716205188.png)

- Injecting Cloud scheduled Background Tasks:
![Weekly Schedule Added](./test_results/weekly_schedule_added_1773716263333.png)

- Final verification displaying multiple parallel automated jobs:
![Final UI State](./test_results/final_test_results_1773716220508.png)

**Phase 2: Live Database (SQLite) E2E Validation:**
- **Data Initialization**: Successfully configured SQLAlchemy to map Entity, Transaction, Fraud Alert, and Scheduled Report tables against a locally persistent SQLite database (`finshield.db`).
- **Data Ingestion**: Wrote an async pipeline `seed.py` that generated and cleanly inserted 500 synthetic entities, 10,000+ realistic risk transactions, and generated over 300 actionable fraud alerts across the previous 30 days.
- **Service Integration**: Rewrote the FastAPI `analytics_service.py` to convert generic endpoints into `async` database clients executing live `SQLAlchemy select/group_by` aggregate aggregations natively over the seeded datasets.
- **Reporting Success**: Ran a 7-stage headless browser integration suite across the Next.js reporting frontend to confirm seamless physical UI alignment with the live SQL engine. Captured explicit proofs across all export formatting (CSVs and PDFs) and scheduling architectures.
