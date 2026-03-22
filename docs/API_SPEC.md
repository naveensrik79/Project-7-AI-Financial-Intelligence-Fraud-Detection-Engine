# FinShield AI — API Specification

**Base URL:** `/api/v1`  
**Auth:** JWT (Bearer) or API key; optional Azure AD SSO.  

This document summarizes the FastAPI backend API. For full detail see OpenAPI/Swagger at `/docs`. Mobile and web clients use the same API; document mobile-specific needs (e.g. push, app version header) here or in DEPLOYMENT.

---

## Authentication

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/auth/login` | Login with email/password → `{access_token, refresh_token}` or `{mfa_required: true, mfa_token}` when MFA is enabled |
| POST | `/auth/login/mfa` | Complete login with `mfa_token` + TOTP `code` → access + refresh |
| POST | `/auth/register` | Register new user (admin only) |
| POST | `/auth/refresh` | Refresh access token |
| POST | `/auth/logout` | Revoke refresh token |
| POST | `/auth/logout-all` | Revoke **all** refresh tokens for the current user (JWT only) |
| POST | `/auth/forgot-password` | Send password reset email |
| POST | `/auth/reset-password` | Reset password with token |
| POST | `/auth/azure` | Exchange Azure AD **ID token** for FinShield access + refresh (requires server config) |
| GET | `/auth/me` | Current user profile (JWT only) |
| PUT | `/auth/me/password` | Change password (JWT only; policy + history enforced) |
| POST | `/auth/mfa/enable` | Enable MFA |
| POST | `/auth/mfa/verify` | Verify MFA token |

**Headers**

- `Authorization: Bearer <access_token>` — interactive users.
- `X-API-Key: fsk.<uuid>.<secret>` — system integrations; scopes are enforced per route (see below).

**API keys (admin)**

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api-keys` | Create key (returns plaintext **once**); body: `name`, `scopes[]`, optional `user_id` (owner) |
| GET | `/api-keys` | List keys (optional `?user_id=`); never returns secret |
| DELETE | `/api-keys/{key_id}` | Revoke key |

**Users (admin)**

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/users/{user_id}/sessions/revoke` | Revoke all refresh sessions for a user |

**Password policy:** minimum 12 characters; upper, lower, digit, and symbol required. Last N hashes stored in `password_history` (cannot reuse recent passwords).

**Account lockout:** after configurable failed attempts (default 5), account locked for configurable minutes (default 30); login returns generic 401.

### RBAC matrix (summary)

| Role | Typical access |
|------|----------------|
| **admin** | Users, API keys, settings write, ML promote/retire/retrain, watchlist external sync |
| **analyst** | Full read; create/update rules, watchlists, alerts, cases, transactions ingest |
| **investigator** | Broad read; mutate alerts/cases only when **assigned** (or unassigned pickup for assign) |
| **viewer** | Read-only analytics, transactions, entities, alerts, cases, rules, etc.; no mutating writes |

**API key scopes (examples):** `transactions:read`, `transactions:write`, `alerts:read`, `alerts:write`, `cases:read`, `cases:write`, `rules:read`, `rules:write`, `entities:read`, `entities:write`, `watchlists:read`, `watchlists:write`, `analytics:read`, `analytics:write`, `risk:read`, `risk:write`, `network:read`, `network:write`, `models:read`, `notifications:read`, `webhooks:read`, `webhooks:write`, `audit:read`, or `*` for all **scoped** data operations. API keys **cannot** use admin-only JWT routes (`/api-keys`, `/users/.../sessions/revoke`, `/settings` PUT, `/models/.../promote|retire`, `/models/retrain`, `/watchlists/sync-external`).

---

## Transactions

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/transactions` | List transactions (paginated, filtered, sorted) |
| GET | `/transactions/{id}` | Transaction detail with fraud analysis |
| POST | `/transactions` | Ingest transaction (triggers fraud pipeline) |
| POST | `/transactions/batch` | Batch ingest |
| GET | `/transactions/{id}/risk-scores` | Risk score history |
| GET | `/transactions/{id}/alerts` | Alerts linked to transaction |
| GET | `/transactions/{id}/similar` | Similar transactions (ML) |
| POST | `/transactions/search` | Advanced search |
| GET | `/transactions/export` | Export (CSV/JSON) |

**GET `/transactions` query params:** `page`, `page_size`, `sort_by`, `sort_order`, `status`, `risk_level`, `min_amount`, `max_amount`, `date_from`, `date_to`, `entity_id`, `channel`, `country_code`.

---

## Fraud Alerts

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/fraud-alerts` | List alerts (paginated, filtered) |
| GET | `/fraud-alerts/{id}` | Alert detail with evidence |
| PUT | `/fraud-alerts/{id}/status` | Update status |
| PUT | `/fraud-alerts/{id}/assign` | Assign to analyst |
| POST | `/fraud-alerts/{id}/escalate` | Escalate |
| POST | `/fraud-alerts/{id}/resolve` | Resolve with notes |
| GET | `/fraud-alerts/statistics` | Counts by status, severity |
| POST | `/fraud-alerts/{id}/create-case` | Create case from alert |

---

## Risk Scoring

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/risk-scoring/entity/{entity_id}` | Entity risk profile |
| GET | `/risk-scoring/entity/{entity_id}/history` | Risk score history |
| POST | `/risk-scoring/calculate` | On-demand risk calculation |
| GET | `/risk-scoring/distribution` | Risk distribution |
| GET | `/risk-scoring/top-risk` | Top N highest risk entities |

---

## Rules Engine

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/rules` | List rules |
| POST | `/rules` | Create rule |
| GET | `/rules/{id}` | Rule detail |
| PUT | `/rules/{id}` | Update rule |
| DELETE | `/rules/{id}` | Delete (soft) |
| PUT | `/rules/{id}/toggle` | Enable/disable |
| POST | `/rules/{id}/test` | Test against sample transaction |
| GET | `/rules/templates` | Pre-built templates |
| GET | `/rules/{id}/performance` | Hit rate, false positive stats |

---

## Case Management

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/cases` | List cases |
| POST | `/cases` | Create case |
| GET | `/cases/{id}` | Case detail |
| PUT | `/cases/{id}` | Update case |
| PUT | `/cases/{id}/assign` | Assign case |
| POST | `/cases/{id}/timeline` | Add timeline event |
| PUT | `/cases/{id}/close` | Close with findings |
| GET | `/cases/statistics` | Case statistics |

---

## Analytics & Reporting

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/analytics/overview` | Dashboard overview |
| GET | `/analytics/fraud-trends` | Fraud trend time series |
| GET | `/analytics/transaction-volume` | Volume over time |
| GET | `/analytics/risk-distribution` | Risk distribution |
| GET | `/analytics/top-fraud-patterns` | Top patterns |
| GET | `/analytics/model-performance` | ML model metrics |
| GET | `/analytics/geographic` | Geographic distribution |
| POST | `/analytics/reports/generate` | Generate report |
| GET | `/analytics/reports/{id}/download` | Download report |

---

## Entities

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/entities` | List entities |
| GET | `/entities/{id}` | Entity 360 |
| GET | `/entities/{id}/transactions` | Entity transactions |
| GET | `/entities/{id}/alerts` | Entity alerts |
| GET | `/entities/{id}/risk-profile` | Risk profile |
| GET | `/entities/{id}/network` | Relationship network |
| PUT | `/entities/{id}/watchlist` | Add/remove watchlist |

---

## ML Models

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/models` | List models |
| GET | `/models/{id}` | Model detail + metrics |
| POST | `/models/{id}/promote` | Promote to active |
| POST | `/models/{id}/retire` | Retire model |
| GET | `/models/compare` | Compare performance |
| POST | `/models/retrain` | Trigger retraining |

---

## Watchlists

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/watchlists` | List entries |
| POST | `/watchlists` | Add entry |
| DELETE | `/watchlists/{id}` | Remove entry |
| POST | `/watchlists/screen` | Screen entity against lists |
| POST | `/watchlists/import` | Bulk import (CSV) |

---

## Network Analysis

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/network/graph` | Network graph data |
| GET | `/network/entity/{entity_id}/connections` | Entity connections |
| POST | `/network/analyze` | Network-based fraud analysis |

---

## Audit

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/audit` | List audit logs (paginated) |
| GET | `/audit/export` | Export audit logs |

### Audit Log Filters

The following query parameters are supported by both `GET /audit` and `GET /audit/export`:

| Parameter | Type | Description |
|-----------|------|-------------|
| `user_id` | `uuid` | Filter by the audited user (nullable for system events) |
| `action` | `string` | Filter by action verb (e.g. `system.model_prediction`, `auth.login`) |
| `resource_type` | `string` | Filter by resource type (e.g. `transaction`, `fraud_alert`, `settings`) |
| `resource_id` | `uuid` | Filter by specific resource id |
| `date_from` | `datetime` | ISO-8601 lower bound on `created_at` |
| `date_to` | `datetime` | ISO-8601 upper bound on `created_at` |

---

## System

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/health` | Health check |
| GET | `/health/detailed` | Detailed (DB, Redis, Event Hub) |
| GET | `/settings` | System settings |
| PUT | `/settings` | Update settings |
| GET | `/users` | List users (admin) |
| POST | `/users` | Create user (admin) |
| PUT | `/users/{id}` | Update user (admin) |
| DELETE | `/users/{id}` | Deactivate user (admin) |

---

## Notifications

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/notifications` | List notifications (paginated) |
| PUT | `/notifications/{id}/read` | Mark a single notification as read (principal-scoped) |
| GET | `/notifications/unread-count` | Unread notification count for the authenticated principal |
| PUT | `/notifications/read-all` | Mark all notifications for the authenticated principal as read |
| GET | `/notifications/preferences` | Get authenticated user's notification preferences (defaults if unset) |
| PUT | `/notifications/preferences` | Update authenticated user's notification preferences |

---

## Webhooks

**Runtime delivery contract (outbound):**
- Outbound webhook request body is JSON: `{ "event": "<event>", "data": { ... } }`
- Webhook requests include `X-FinShield-Signature` header computed as `HMAC-SHA256(secret, body_bytes)` over the exact JSON body bytes.
  - JSON serialization uses sorted keys with compact separators for deterministic signatures.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/webhooks` | List webhooks |
| POST | `/webhooks` | Create webhook |
| PUT | `/webhooks/{id}` | Update webhook |
| DELETE | `/webhooks/{id}` | Delete webhook |
| POST | `/webhooks/{id}/test` | Test delivery |

---

## WebSocket Events (Socket.IO)

**Namespaces:** `/alerts`, `/transactions`, `/dashboard`

| Event | Namespace | Payload |
|-------|-----------|---------|
| `new_alert` | /alerts | Alert object |
| `alert_updated` | /alerts | Updated alert |
| `new_transaction` | /transactions | Transaction with fraud score |
| `transaction_flagged` | /transactions | Flagged transaction |
| `metrics_update` | /dashboard | Dashboard metrics |
| `model_status` | /dashboard | Model training/deployment status |

---

*For request/response schemas and error formats see the OpenAPI spec at `/docs`.*
