# Frontend Runbook (Port 3001)

## Start services

- Backend:
  - `cd backend`
  - `poetry run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000`
- Frontend:
  - `cd frontend`
  - `npm run dev`
  - App URL: `http://127.0.0.1:3001`

## Login

- Default seeded admin:
  - Email: `admin@finshield.local`
  - Password: `Admin123!@#`

## Module URLs

- `/dashboard`
- `/transactions`
- `/fraud-alerts`
- `/cases`
- `/analytics`
- `/reports`
- `/risk-scoring`
- `/rules-engine`
- `/entities`
- `/watchlists`
- `/network-graph`
- `/settings`
- `/admin` (visible for admin role)

## Smoke check

- Run route smoke:
  - `python frontend/scripts/smoke_routes.py`
- Expected: all routes return `200`.

## Notes

- Frontend API calls are proxied via `frontend/app/api/v1/[...path]/route.ts`.
- **Demo data:** Run `cd backend && python seed.py` after migrations. This loads users, rules, watchlists, ML models (when DB enums match), **rule performance daily** (for analytics / rule effectiveness), and a large entity+transaction set. Transactions include **destination** entities so **Network Graph** has edges.
- **Dashboard / Analytics KPIs** use backend fields `alert_count` and `alert_count_by_status` (not `open_alerts`).
- **Settings** save requires **admin** RBAC.

## Module URLs (continued)

- `/ml-registry` — model metrics, artifact path, promote/retire
- **ML Registry empty?** Run `alembic upgrade head` (includes `0019` aligning `ml_models.model_type` to `mlmodeltype`). Then either **click “Install demo models”** (admin) or `python seed.py`. ORM enum names must match Postgres (`mlmodeltype`, `ml_model_status_enum`).


## Demo Checklist (Full Functional Walkthrough)

1. Login
   - Open `http://127.0.0.1:3001/login`.
   - Use `admin@finshield.local` / `Admin123!@#`.
2. Dashboard quality check
   - Verify KPI cards are populated.
   - Verify fraud trend chart, transaction volume chart, risk pie chart, model performance chart.
   - Verify geographic and top patterns panels render.
3. Transactions workflow
   - Open `/transactions`.
   - Click a transaction row and verify detail panel includes linked alerts/risk/similar sections.
4. Fraud alert workflow
   - Open `/fraud-alerts`.
   - For one open alert run actions in order: `Set Investigating` -> `Assign` -> `Escalate` -> `Resolve FP`.
5. Case workflow
   - Open `/cases`.
   - Create a case.
   - Use `Assign` then `Close`.
6. Reports workflow
   - Open `/reports`.
   - Generate CSV and PDF and verify downloads.
   - Click `Schedule Weekly` and verify scheduled list updates.
   - Click `Email Now` and verify success/no errors.
7. Remaining modules visibility
   - Verify pages open and render without 500 errors:
     - `/analytics`
     - `/risk-scoring`
     - `/rules-engine`
     - `/entities`
     - `/watchlists`
     - `/network-graph`
     - `/settings`
     - `/admin`

