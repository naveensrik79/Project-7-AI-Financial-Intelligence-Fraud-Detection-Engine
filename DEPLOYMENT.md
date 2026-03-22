# FinShield AI — Deployment Guide

## Prerequisites

| Tool | Version | Purpose |
|---|---|---|
| Python | 3.12+ | Backend runtime |
| Node.js | 18+ | Frontend build |
| Docker + Docker Compose | Latest | Local dev / container build |
| Azure CLI | Latest | Azure deployment |
| Terraform | 1.6+ | Infrastructure provisioning |
| Git | Latest | Source control |

---

## 1. Local Development (Quick Start)

### 1.1 Clone & Configure Environment

```bash
git clone <repo-url>
cd FraudDetection
```

**Backend `.env`** — copy and fill in:
```bash
cp backend/.env.example backend/.env
```

Required variables:
```env
DATABASE_URL=postgresql+asyncpg://<user>:<pass>@<host>:5432/postgres
JWT_SECRET=<32-char-random-secret>
JWT_ACCESS_TOKEN_EXPIRE_MINUTES=15
JWT_REFRESH_TOKEN_EXPIRE_DAYS=7
SMTP_HOST=localhost
SMTP_PORT=1025
APP_ENV=development
LOG_LEVEL=DEBUG
CORS_ORIGINS=http://localhost:3001
```

**Frontend `.env.local`**:
```bash
cp frontend/.env.local.example frontend/.env.local
```
```env
NEXT_PUBLIC_API_URL=http://localhost:8000
```

### 1.2 Backend Setup

**macOS / Linux (bash):**
```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m alembic upgrade head
python seed.py
python topup_seed.py
uvicorn app.main:app --reload --port 8000
```

**Windows (PowerShell):**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m alembic upgrade head
python seed.py
python topup_seed.py
uvicorn app.main:app --reload --port 8000
```

API available at: http://localhost:8000
Swagger UI: http://localhost:8000/docs

### 1.3 Frontend Setup

**macOS / Linux / Windows:**
```powershell
cd frontend
npm install
npm run dev
```

Frontend: http://localhost:3001

### 1.4 Default Login Credentials

| Role | Email | Password |
|---|---|---|
| Admin | admin@finshield.local | Admin123!@# |

---

## 2. Docker Compose (Full Stack)

```bash
# From project root
docker compose up --build

# Services:
#   frontend   → http://localhost:3001
#   backend    → http://localhost:8000
#   docs       → http://localhost:8000/docs
```

To run in background:
```bash
docker compose up -d --build
docker compose logs -f   # follow logs
docker compose down      # stop
```

---

## 3. Azure Deployment (Production)

### 3.1 One-Time Azure Setup

```bash
# Login to Azure
az login
az account set --subscription <SUBSCRIPTION_ID>

# Run one-time setup script
chmod +x infrastructure/scripts/setup-azure.sh
./infrastructure/scripts/setup-azure.sh
```

### 3.2 Terraform Infrastructure Provisioning

```bash
cd infrastructure/terraform

# Initialize backend (Azure Storage for state)
chmod +x ../scripts/init-terraform.sh
../scripts/init-terraform.sh

# Plan deployment
terraform plan -var-file=environments/prod.tfvars

# Apply (creates all Azure resources)
terraform apply -var-file=environments/prod.tfvars
```

**Resources provisioned:**
- Azure Container Apps Environment (backend + frontend containers)
- Azure Database for PostgreSQL Flexible Server
- Azure Cache for Redis
- Azure Event Hubs (Kafka-compatible, for real-time streaming)
- Azure Container Registry (ACR)
- Azure Key Vault (secrets management)
- Azure Machine Learning Workspace
- Azure Blob Storage (ML model artifacts, report files)
- Azure Front Door + WAF (CDN + DDoS protection)
- Azure Log Analytics + Application Insights
- Virtual Network with private endpoints

### 3.3 Container Build & Push

```bash
# Authenticate to ACR
az acr login --name <ACR_NAME>

# Build and push backend
docker build -t <ACR_NAME>.azurecr.io/finshield-backend:latest backend/
docker push <ACR_NAME>.azurecr.io/finshield-backend:latest

# Build and push frontend
docker build -t <ACR_NAME>.azurecr.io/finshield-frontend:latest frontend/
docker push <ACR_NAME>.azurecr.io/finshield-frontend:latest
```

### 3.4 Database Migration on Azure

```bash
# Port-forward to Azure PostgreSQL (or use Azure CLI bastion)
export DATABASE_URL="postgresql+asyncpg://<prod-connection-string>"
cd backend
python -m alembic upgrade head
python seed.py   # first-time seed only
```

### 3.5 Environment Variables in Azure Key Vault

Store all secrets in Key Vault; Container Apps reads them automatically:
```bash
az keyvault secret set --vault-name <KV_NAME> --name "DATABASE-URL" --value "<conn-string>"
az keyvault secret set --vault-name <KV_NAME> --name "JWT-SECRET" --value "<secret>"
az keyvault secret set --vault-name <KV_NAME> --name "SMTP-PASSWORD" --value "<password>"
```

---

## 4. CI/CD Pipeline (GitHub Actions)

All pipelines are in `.github/workflows/`.

| Workflow | Trigger | Action |
|---|---|---|
| `ci.yml` | Every PR | Lint + run 71 unit tests |
| `cd-staging.yml` | Merge to `main` | Auto-deploy to staging Container Apps |
| `cd-production.yml` | Manual trigger + approval | Deploy to production |
| `infrastructure.yml` | Changes to `infrastructure/` | `terraform plan` on PR, `apply` on merge |
| `ml-pipeline.yml` | Manual / scheduled | Train + register ML models |
| `security-scan.yml` | Weekly | Dependency + container vulnerability scan |

### Required GitHub Secrets

```
AZURE_CREDENTIALS          # az ad sp create-for-rbac output
ACR_LOGIN_SERVER           # <name>.azurecr.io
ACR_USERNAME               # Service principal client ID
ACR_PASSWORD               # Service principal client secret
DATABASE_URL_STAGING
DATABASE_URL_PROD
JWT_SECRET
```

---

## 5. Running Tests

> **Windows PowerShell note:** Use `;` instead of `&&` to chain commands, or run each command on its own line.

### Backend Unit Tests (71 tests)
```powershell
cd backend
python -m pytest tests/unit/ -v
# Expected: 71 passed
```

### Backend — All Tests
```powershell
cd backend
python -m pytest tests/ -v
```

### Frontend Build Check
```powershell
cd frontend
npm run build
# Expected: ✓ Compiled successfully
```

### Frontend Lint
```powershell
cd frontend
npm run lint
```

### Load Testing (Locust)
```bash
cd backend
locust -f tests/load/locustfile.py --host=http://localhost:8000
# Open http://localhost:8089 for Locust UI
```

---

## 6. Database Management

### Run Migrations
```bash
cd backend
python -m alembic upgrade head
```

### Create New Migration
```bash
python -m alembic revision --autogenerate -m "description"
```

### Rollback One Step
```bash
python -m alembic downgrade -1
```

### Seed Data
```bash
# Initial seed (creates admin user, ML models, rules, sample data)
python seed.py

# Add supplemental data (rules, cases, watchlists, webhooks, risk scores)
python topup_seed.py
```

---

## 7. Health Checks

```bash
# Basic health
curl http://localhost:8000/health
# → {"status":"ok"}

# Detailed health (DB + ML models)
curl http://localhost:8000/api/v1/health/detailed
# → {"status":"ok","version":"1.0.0","components":{"database":{"status":"ok"},"ml_models":{"status":"ok","active_count":2}}}
```

---

## 8. Production Checklist

Before going live, verify:

- [ ] `DATABASE_URL` points to Azure PostgreSQL (not local/SQLite)
- [ ] `JWT_SECRET` is a cryptographically random 32+ char string
- [ ] `APP_ENV=production`
- [ ] `CORS_ORIGINS` set to the actual frontend domain (not `*`)
- [ ] SMTP credentials configured for alert email delivery
- [ ] Azure Key Vault storing all secrets (not `.env` in prod)
- [ ] Alembic migrations applied: `python -m alembic upgrade head`
- [ ] Admin user password changed from default
- [ ] MFA enabled on admin account
- [ ] SSL/TLS configured on Azure Front Door
- [ ] WAF rules active on Azure Front Door
- [ ] Application Insights connected and receiving telemetry
- [ ] Data retention policies configured in system settings
- [ ] Rate limiting configured (`system_settings` table)
- [ ] Backups enabled on Azure PostgreSQL (automated, 7-day retention)
- [ ] ML models seeded (check `/api/v1/health/detailed`)

---

## 9. Architecture Overview

```
Internet → Azure Front Door (WAF, CDN, TLS termination)
             ├── frontend.azurecontainerapps.io  (Next.js)
             └── backend.azurecontainerapps.io   (FastAPI)
                        ├── Azure PostgreSQL (primary DB)
                        ├── Azure Redis (rate limiting, sessions)
                        ├── Azure Event Hubs (Kafka, streaming ingest)
                        ├── Azure Blob Storage (ML model .onnx files, reports)
                        ├── Azure ML Workspace (model training)
                        └── Azure Key Vault (secrets)
```

**Key ports:**
- Frontend: 3000 (container), 3001 (local dev)
- Backend: 8000
- PostgreSQL: 5432
- Redis: 6379

---

## 10. Troubleshooting

| Issue | Fix |
|---|---|
| `DATABASE_URL must be set` error | Set `DATABASE_URL` in `backend/.env` |
| `71 tests passing` but `test_audit` failing | Check that `FakeSession` has `begin_nested()` method |
| Frontend build fails with Recharts type error | Remove explicit `number` type from `formatter` callbacks |
| ML models show 0 active | Run `python seed.py` to seed ML model registry |
| Alembic `enum already exists` error | Migrations 0015-0019 handle this; run `python -m alembic upgrade head` |
| CORS error on API calls | Set `CORS_ORIGINS` to match frontend URL |
| Login 401 | Check JWT_SECRET matches between token issuance and validation |
| Rate limit 429 | Adjust `rate_limiting` in system settings via `PUT /api/v1/settings` |
