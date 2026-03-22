# FinShield AI — AI Financial Intelligence & Fraud Detection Engine

> Production-grade, real-time fraud detection platform combining ML models, a visual rules engine, and behavioral analytics to deliver sub-second fraud scoring on every transaction.

---

## Screenshots

| Login | Dashboard | Transactions |
|---|---|---|
| ![Login](docs/screenshots/01_login.png) | ![Dashboard](docs/screenshots/02_dashboard.png) | ![Transactions](docs/screenshots/03_transactions.png) |

| Fraud Alerts | Cases | Risk Scoring |
|---|---|---|
| ![Alerts](docs/screenshots/04_fraud_alerts.png) | ![Cases](docs/screenshots/05_cases.png) | ![Risk](docs/screenshots/06_risk_scoring.png) |

| Analytics | Rules Engine | ML Registry |
|---|---|---|
| ![Analytics](docs/screenshots/07_analytics.png) | ![Rules](docs/screenshots/09_rules_engine.png) | ![ML](docs/screenshots/10_ml_registry.png) |

> Screenshots captured at 1440×900, dark mode. Run `make screenshots` to regenerate.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    Azure Front Door (CDN + WAF)                  │
└────────────────────────────┬────────────────────────────────────┘
                             │
          ┌──────────────────┴──────────────────┐
          │                                     │
┌─────────▼──────────┐               ┌──────────▼──────────┐
│  Next.js 14 (3001) │               │  FastAPI (8000)      │
│  React 18          │◄──REST/WS────►│  Python 3.13         │
│  Tailwind CSS      │               │  SQLAlchemy 2 async  │
│  TanStack Query    │               │  Pydantic v2         │
│  Recharts + D3     │               │  JWT + RBAC          │
└────────────────────┘               └──────────┬──────────┘
                                                │
                    ┌───────────────────────────┼───────────────────────────┐
                    │                           │                           │
          ┌─────────▼──────┐        ┌───────────▼──────┐       ┌──────────▼──────┐
          │  PostgreSQL 17  │        │  Redis 7          │       │  Azure ML       │
          │  (Supabase)     │        │  Cache + Broker   │       │  ONNX Runtime   │
          └────────────────┘        └──────────────────┘       └────────────────┘
```

---

## Feature Highlights

| Feature | Description |
|---|---|
| Real-Time Monitoring | Live transaction feed via WebSocket; <200ms P95 fraud scoring |
| ML Fraud Detection | XGBoost + Neural Network ensemble, Isolation Forest anomaly detection |
| Rules Engine | Visual condition builder (AND/OR), 6 condition types, dry-run testing |
| Risk Scoring | Composite 0–1 score: ML + rules + velocity + behavioral + network |
| Case Management | Alert → Case workflow with timeline, assignment, and findings |
| Network Graph | Force-directed D3 graph; fraud rings highlighted, click-to-expand |
| Analytics | Recharts dashboards — trends, geo heatmap, model performance, patterns |
| Watchlists | OFAC/UN/EU sanctions + internal blacklist, fuzzy name matching |
| RBAC Auth | Admin / Analyst / Investigator / Viewer roles + MFA + API keys |
| Audit Trail | Tamper-proof append-only log for all user and system actions |
| Webhooks | HMAC-signed outbound webhooks to Slack, PagerDuty, SIEM |
| Scheduled Reports | Daily/weekly/monthly auto-generated CSV/PDF via email |

---

## Quick Start

### Prerequisites

- Python 3.11+ and pip
- Node.js 20+ and npm
- (Optional) Docker + Docker Compose

### 1. Install dependencies

```bash
make install
```

### 2. Configure environment

```bash
cp backend/.env.example backend/.env
# Edit DATABASE_URL, SECRET_KEY, and optionally SMTP settings
```

For Supabase (production):
```
DATABASE_URL=postgresql+asyncpg://postgres:<password>@db.<project>.supabase.co:5432/postgres
```

For local SQLite (development):
```
DATABASE_URL=sqlite+aiosqlite:///./finshield.db
```

### 3. Run migrations and seed data

```bash
make migrate          # Run Alembic migrations
make seed             # Seed ~10k transactions + users + entities
make seed-bulk        # Inject 50k+ transactions into Supabase (optional)
```

### 4. Start the development server

```bash
make dev
# Backend:  http://localhost:8000
# Frontend: http://localhost:3001
# API Docs: http://localhost:8000/docs
```

**Default login credentials:**
| Email | Password | Role |
|---|---|---|
| `admin@finshield.ai` | `Admin123!@#` | Admin |
| `analyst@finshield.ai` | `Analyst123!` | Analyst |
| `viewer@finshield.ai` | `Viewer123!` | Viewer |

---

## Docker Compose (Local Full Stack)

```bash
# Start all services (backend, frontend, PostgreSQL 17, Redis 7, Mailpit, pgAdmin)
docker compose up --build -d

# View logs
make docker-logs

# Stop
make docker-down
```

Services exposed:
| Service | URL |
|---|---|
| Frontend | http://localhost:3001 |
| Backend API | http://localhost:8000 |
| API Docs | http://localhost:8000/docs |
| Mailpit (email dev UI) | http://localhost:8025 |
| pgAdmin | http://localhost:5050 |

---

## Make Targets

```
make help          Show all available commands
make install       Install backend + frontend dependencies
make dev           Start both servers concurrently
make dev-backend   Start FastAPI only (port 8000)
make dev-frontend  Start Next.js only (port 3001)
make migrate       Run Alembic DB migrations
make seed          Seed initial data (~10k transactions)
make seed-bulk     Bulk-inject 50k+ records into Supabase
make test          Run backend unit tests
make test-all      Run all backend tests (unit + integration)
make lint          Run ESLint on frontend
make build         Build Next.js for production
make screenshots   Capture all 16 dashboard screenshots via Playwright
make health        Check API health endpoints
make docker-up     Build and start Docker Compose stack
make docker-down   Stop Docker Compose stack
make clean         Remove build artifacts and caches
```

---

## API Reference

Base URL: `http://localhost:8000/api/v1`

Interactive Swagger UI: `http://localhost:8000/docs`
ReDoc: `http://localhost:8000/redoc`

### Key endpoint groups

| Group | Prefix | Highlights |
|---|---|---|
| Auth | `/auth` | Login, register, refresh, MFA, password reset |
| Transactions | `/transactions` | Ingest, search, export, risk score history |
| Fraud Alerts | `/fraud-alerts` | CRUD, assign, escalate, resolve, bulk actions |
| Risk Scoring | `/risk-scoring` | Entity profile, history, distribution, top-risk |
| Rules | `/rules` | CRUD, toggle, dry-run test, templates, performance |
| Cases | `/cases` | Create, timeline, close, statistics |
| Analytics | `/analytics` | Overview, fraud trends, volume, patterns, reports |
| Entities | `/entities` | 360 view, transactions, alerts, network graph |
| ML Models | `/models` | Registry, promote, retire, compare, retrain |
| Watchlists | `/watchlists` | CRUD, screen, bulk import |
| Network | `/network` | Graph data, entity connections, fraud ring analysis |
| Audit | `/audit` | Paginated log, export |
| Webhooks | `/webhooks` | CRUD, test delivery |
| Settings | `/settings` | Risk thresholds, rate limits, feature flags |
| Users | `/users` | User management (admin) |
| Health | `/health` | Liveness + detailed readiness |

### WebSocket events (Socket.IO)

| Event | Namespace | Payload |
|---|---|---|
| `new_alert` | `/alerts` | Alert object |
| `alert_updated` | `/alerts` | Updated alert |
| `new_transaction` | `/transactions` | Transaction + fraud score |
| `metrics_update` | `/dashboard` | KPI snapshot |

---

## Project Structure

```
FraudDetection/
├── backend/
│   ├── app/
│   │   ├── api/v1/          # Route handlers (auth, transactions, alerts, …)
│   │   ├── core/            # Security, RBAC, rate limiting, middleware
│   │   ├── models/          # SQLAlchemy ORM models (20+ tables)
│   │   ├── schemas/         # Pydantic request/response schemas
│   │   ├── services/        # Business logic layer (15+ services)
│   │   ├── ml/              # ML pipeline, feature engineering, ONNX serving
│   │   ├── rules/           # Rules engine (conditions, actions, templates)
│   │   ├── streaming/       # Event Hub consumer/producer, WebSocket manager
│   │   └── integrations/    # Azure ML, Blob, Key Vault, email, SMS, sanctions
│   ├── alembic/             # Database migrations
│   ├── scripts/             # seed_supabase_bulk.py, train_models.py
│   ├── tests/               # pytest unit + integration + load tests
│   ├── seed.py              # Initial seed (~10k records)
│   ├── requirements.txt
│   └── Dockerfile
│
├── frontend/
│   ├── src/
│   │   ├── app/             # Next.js App Router pages (42 pages)
│   │   │   ├── (auth)/      # Login, register, forgot-password
│   │   │   └── (dashboard)/ # All protected dashboard pages
│   │   ├── components/      # UI primitives, charts, layout, domain widgets
│   │   ├── hooks/           # React Query + Socket.IO hooks
│   │   ├── lib/             # API client, auth config, formatters
│   │   ├── stores/          # Zustand global state
│   │   └── types/           # TypeScript domain types
│   ├── tests/               # Vitest unit + Playwright E2E
│   └── Dockerfile
│
├── infrastructure/
│   └── terraform/           # Azure IaC (Container Apps, PostgreSQL, Redis, …)
│
├── .github/workflows/       # CI/CD (lint, test, build, deploy, security scan)
├── scripts/
│   └── capture_screenshots.mjs   # Playwright screenshot automation
├── docs/
│   ├── screenshots/         # Auto-generated dashboard screenshots
│   ├── API_SPEC.md
│   ├── DB_SCHEMA.md
│   └── DEPLOYMENT.md
├── docker-compose.yml
├── Makefile
└── README.md
```

---

## Database

**Production:** PostgreSQL 17 (Supabase / Azure Database for PostgreSQL Flexible Server)
**Development:** SQLite via aiosqlite (zero-config fallback)
**Migrations:** Alembic (`make migrate`)

Core tables: `users`, `transactions`, `entities`, `fraud_alerts`, `rules`, `cases`, `risk_scores`, `ml_models`, `watchlists`, `audit_logs`, `notifications`, `webhooks`, `api_keys`, `refresh_tokens`

Seed data sizes (after `make seed-bulk`):
- 2,000+ entities (individuals, businesses, merchants)
- 50,000+ transactions (90-day history, realistic hour-of-day distribution)
- 3,000+ fraud alerts across severity levels
- 500+ investigation cases
- 10,000+ risk score records

---

## Deployment

### Azure Container Apps (recommended)

```bash
cd infrastructure/terraform
terraform init
terraform apply -var-file=environments/prod.tfvars
```

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for full deployment guides covering:
- Azure Container Apps
- AWS ECS Fargate
- Google Cloud Run
- Docker Compose (self-hosted)

### CI/CD (GitHub Actions)

| Workflow | Trigger | Action |
|---|---|---|
| `ci.yml` | Every PR | Lint + unit tests |
| `cd-staging.yml` | Merge to `main` | Auto-deploy to staging |
| `cd-production.yml` | Manual + approval | Deploy to production |
| `infrastructure.yml` | IaC changes | Terraform plan/apply |
| `security-scan.yml` | Weekly | Dependency + container scan |

---

## Screenshots

To regenerate all documentation screenshots:

```bash
# 1. Ensure backend + frontend are running
make dev

# 2. Install Playwright browser (first time only)
cd frontend && npx playwright install chromium && cd ..

# 3. Capture all screenshots
make screenshots
```

Screenshots are saved to `docs/screenshots/` at 1440×900 (1.5× DPR, dark mode).

---

## Tech Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 14, React 18, TypeScript 5, Tailwind CSS |
| State | Zustand + TanStack Query v5 |
| Charts | Recharts + D3.js |
| Real-Time | Socket.IO |
| Backend | FastAPI, Python 3.13, Pydantic v2 |
| ORM | SQLAlchemy 2.0 async |
| Auth | JWT (python-jose) + OAuth2 + MFA |
| ML | XGBoost, scikit-learn, ONNX Runtime |
| Database | PostgreSQL 17 (prod) / SQLite (dev) |
| Cache | Redis 7 |
| Infrastructure | Azure Container Apps, Terraform |
| CI/CD | GitHub Actions |
| Containers | Docker multi-stage (Python 3.13-slim, Node 22-alpine) |

---

## License

MIT — see [LICENSE](LICENSE) for details.
