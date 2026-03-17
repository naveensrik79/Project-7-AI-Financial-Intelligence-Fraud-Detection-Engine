# FinShield AI - Analytics & Reporting Module (Task 7)

## 1. Overview
The **FinShield AI Analytics & Reporting** module provides dynamic, real-time data visualization and deep reporting capabilities for the overall FinShield fraud detection engine. It is designed to effortlessly process millions of backend fraud metric data streams and convert them into actionable, human-readable intelligence.

Key capabilities include native rendering of complex `Recharts` graphs, dynamic payload construction for `.csv` and `.pdf` exports, and a resilient, zero-configuration background scheduling system that seamlessly routes email attachments through native SMTP relays.

---

## 2. High-Level Architecture
The module leverages a highly decoupled, horizontally scalable Client/Server architecture built for multi-environment cloud deployments.

```mermaid
graph TD
    %% Users and Interfaces
    User([Security Analyst / Admin]) -->|Interacts via HTTPS| UI[Next.js 14 Dashboard]
    
    %% Frontend execution
    subgraph "Frontend Layer (React 18 / Tailwind)"
        UI -->|Client Hydration| Charts[Recharts Visualizations]
        UI -->|Blob Generation| Exporters[jsPDF / PapaParse Export Engine]
    end
    
    %% API Traffic
    UI -->|RESTful API Requests| API[FastAPI Gateway]
    
    %% Backend orchestration
    subgraph "Backend Layer (Python 3.11+)"
        API -->|Async Routing| Services[Analytics Business Logic]
        Services -->|Manages Queues| Scheduler[APScheduler Background Worker]
        Services -->|Triggers Delivery| Mailer[Email Dispatch Service]
        Scheduler -->|Executes Cron Jobs| Mailer
    end
    
    %% Storage and External integration
    subgraph "Data & External Infrastructure"
        Services -->|SQLAlchemy Async ORM| DB[(SQLite / PostgreSQL Cluster)]
        Scheduler -->|Aggregates Offline Data| DB
        Mailer -->|SMTP Over TLS| ExSMTP[External SMTP Relay e.g. SendGrid]
    end
    
    %% Output
    ExSMTP -->|Delivers Attached Reports| Email([Recipient Inboxes])

    classDef database fill:#f9f,stroke:#333,stroke-width:2px;
    class DB database;
```

---

## 3. Core Functionalities
1. **Real-Time Data Visualization**: An interactive, dark-mode native dashboard mapping transaction volumes, fraud rates, geographic incident heatmaps, and active alerts dynamically.
2. **Dynamic Report Generation**: A custom report builder allowing users to isolate precise date constraints and metric criteria to export styled `.csv` spreadsheet data or paginated `.pdf` documents directly from the browser memory.
3. **Automated Report Scheduling**: A robust chronal task interface storing job requests (Daily, Weekly, Monthly) and securely triggering automated internal database scrapes without blocking the main UI thread.
4. **Resilient Email Delivery**: A native SMTP integration relying on `dnspython` and `smtplib` to robustly bundle Base64 decoded payloads into multipart emails, falling back seamlessly to local mock ports (`1025`) during development.
5. **Live SQL Aggregation**: Powered by SQLAlchemy asynchronous engines performing sophisticated aggregate grouping (`GROUP BY`, `SUM`, `COUNT`) directly against the live database layers.

---

## 4. Tech Stack & Environment
* **Frontend:** Next.js 14 (App Router), React 18, TypeScript, Tailwind CSS, Lucide React (Icons), React Hook Form, PapaParse, jsPDF.
* **Backend:** Python 3.11+, FastAPI, Uvicorn, APScheduler, dnspython, pydantic.
* **Database & ORM:** SQLAlchemy (Async), SQLite (Local via `aiosqlite`), PostgreSQL (Production via `asyncpg`).

---

## 5. Database Schema & Tables
The system abstracts raw SQL using Python classes, allowing instant swapping between `SQLite` for development and `PostgreSQL` for production.

* **`entities`**: Records relating to merchants, users, or nodes. Includes tracking for `external_id`, `risk_score`, `country_code`, and `entity_type`.
* **`transactions`**: The central ledger representing financial transfers. Key vectors include `amount`, `channel`, `status`, and `fraud_score`. Tied safely to `entities` via foreign keys.
* **`fraud_alerts`**: Tracks systemic security flags mapping `alert_type`, `severity`, and `status`. Linked distinctly to the offending `transactions`.
* **`scheduled_report_tasks`**: Manages cron jobs configurations holding frequency payloads, `JSON` lists of email recipients, and dynamic timestamps.

---

## 6. Project Structure
```text
FraudDetection/
├── config/                   # Centralized .env profiles (dev, qa, uat, production, dr)
├── backend/                  
│   ├── app/                  
│   │   ├── api/v1/           # API Routers (analytics.py)
│   │   ├── schemas/          # Pydantic strong typing models
│   │   ├── models/           # SQLAlchemy ORM schemas
│   │   ├── services/         # Core business logic (analytics_service.py)
│   │   └── main.py           # FastAPI entrypoint & APScheduler hook
│   ├── local_smtp.py         # Credential-free debugging email catcher
│   ├── seed.py               # 10k+ Record Synthetic Data Generator
│   └── requirements.txt      # Python dependencies
└── frontend/                 
    ├── src/app/              
    │   ├── (dashboard)/      # Protected UI routes
    │   └── globals.css       # Tailwind configuration
    ├── src/components/       # Reusable Recharts widgets and Modals
    └── package.json          # Node dependencies
```

---

## 7. Quick Start & Environment Configuration

### Multi-Environment Configuration
This project securely isolates configurations across 5 independent stages securely stored in the `/config` directory: `.env.dev`, `.env.qa`, `.env.uat`, `.env.production`, and `.env.dr`. When deploying using Docker, bind the desired environment dynamically via CLI parameters.

### Local Development Quick Start
**1. Generate the SQLite Database & Seed Data (Terminal 1)**
```powershell
cd backend
.\venv\Scripts\Activate
python seed.py
```
**2. Start the Local Email Debugger (Terminal 2)**
```powershell
cd backend
.\venv\Scripts\Activate
python local_smtp.py
```
**3. Boot the FastAPI Backend (Terminal 3)**
```powershell
cd backend
.\venv\Scripts\Activate
uvicorn main:app --reload --port 8000
```
**4. Boot the Next.js Frontend UI (Terminal 4)**
```powershell
cd frontend
npm run dev
```

---

## 8. API Reference Documentation
A fully interactive OpenAPI (Swagger) interface is automatically provisioned and available at `http://localhost:8000/docs` while the backend runs locally.

### Key Endpoints
* `GET /api/v1/analytics/overview`: Aggregates the standard dashboard key performance indicators.
* `GET /api/v1/analytics/rule-effectiveness`: Fetches tracking logs profiling false positive rates across deployed ML security models.
* `POST /api/v1/analytics/reports/schedule`: Injects a background chron job array into the active `APScheduler`.
* `POST /api/v1/analytics/reports/email`: Accepts client-side generated Base64 data chunks and physically routes them to the configured SMTP/MX networks.

---

## 9. Deployment Strategy
Refer to the `DEPLOYMENT_GUIDE.md` for exhaustive, step-by-step CI/CD infrastructure deployment details tailored for:
- **AWS**: Amazon ECS with Fargate
- **Azure**: Azure Container Apps (ACA)
- **GCP**: Google Cloud Run
- **Red Hat**: OpenShift Kubernetes Orchestration 
