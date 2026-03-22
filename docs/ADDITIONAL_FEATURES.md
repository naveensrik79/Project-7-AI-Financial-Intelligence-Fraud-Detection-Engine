# Additional Features Backlog

This file records the requested feature scope to be implemented/completed at final project hardening.

## Implementation Notes

- Use Supabase PostgreSQL as the only database target.
- Keep frontend and backend fully synchronized on API contracts.
- Apply DB migrations when schema changes are required.
- Prefer production-grade behavior over placeholders.

## Feature Checklist (F1-F14)

## F1 - Real-Time Transaction Monitoring

- [ ] Ingest transactions via REST and Event Hubs (Kafka protocol).
- [ ] Ensure fraud pipeline processing meets latency targets.
- [ ] Live transaction feed with WebSocket auto-refresh.
- [ ] Batch ingestion support up to high-volume payloads.
- [ ] Advanced search filters (text, date, amount, entity, status, risk, channel, geography).
- [ ] Transaction detail view with fraud/risk evidence, links, and context.
- [ ] Export transactions to CSV and JSON with current filters.

## F2 - ML-Powered Fraud Detection

- [ ] Fraud classifier integration (ensemble output in 0-1 range).
- [ ] Anomaly detector integration.
- [ ] Behavioral profiling with baseline deviation detection.
- [ ] Network-analysis based fraud signals.
- [ ] Feature engineering with full feature categories.
- [ ] SHAP explainability for predictions and top features on alert details.
- [ ] Model registry lifecycle (track, compare, promote, retire).
- [ ] Automated retraining trigger flow with feedback loop.
- [ ] ONNX Runtime production inference and artifact management.
- [ ] Manual "Recompute SHAP" action on alert detail with backend endpoint.

## F3 - Rules Engine

- [ ] Visual/hybrid builder with AND/OR condition grouping and drag reordering.
- [ ] Full condition DSL coverage (amount, velocity, geo, time, entity, device/IP, pattern, custom field).
- [ ] Action support (block, flag, adjust risk, alert, notify, webhook).
- [ ] Historical dry-run testing with hit-rate/false-positive estimation.
- [ ] Expanded fraud-rule template catalog.
- [ ] Priority/order management and execution ordering.
- [ ] Rule performance dashboard (hit count, FP rate, trend over time).
- [ ] Server-side schema validation for create/update/reorder/toggle/test payloads.

## F4 - Fraud Alert Management

- [ ] Alert list filters and detail evidence panel.
- [ ] Assignment, escalation, resolve/dismiss workflows.
- [ ] Bulk operations.
- [ ] Case creation from one/many alerts.
- [ ] Real-time alert notifications.
- [ ] Persisted notification settings in DB (`system_settings`) with severity-to-channel mapping.
- [ ] Configurable per-severity routing for channels (`in_app`, `email`, `sms`).
- [ ] Alert dispatcher for `new_alert` and `escalated` events.
- [ ] Email/SMS outbox fallback for deterministic local delivery (`backend/email_outbox`, `backend/sms_outbox`).
- [ ] Settings API wiring for notification config read/write (`GET/PUT /settings`).

## F5 - Risk Scoring

- [ ] Composite score aggregation from ML + rules + behavior + network + watchlists.
- [ ] Configurable risk tier thresholds.
- [ ] Component breakdown visibility.
- [ ] Risk history/trend tracking.
- [ ] Distribution and top-risk leaderboards.

## F6 - Case Management

- [ ] Case creation, linking, assignment, and status workflow.
- [ ] Timeline/event history.
- [ ] Findings and closure flows.
- [ ] Case statistics and resolution metrics.

## F7 - Analytics and Reporting

- [ ] Overview metrics and trend charts.
- [ ] Rule effectiveness and model performance analytics.
- [ ] Report export in CSV and PDF with report name/details.
- [ ] Combined report mode merging selected reports under section headings.
- [ ] Report scheduling support (daily/weekly/monthly).

## F8 - Entity 360

- [ ] Entity listing and filtering.
- [ ] Full entity profile (risk, transactions, alerts, cases, behavior).
- [ ] Entity risk trend and contributing factors.
- [ ] Pattern visualizations and network neighborhood.

## F9 - Watchlist and Sanctions Screening

- [ ] Internal watchlist management.
- [ ] External sanctions integrations.
- [ ] Fuzzy matching and threshold controls.
- [ ] Bulk screening and automatic screening hooks.
- [ ] Import/export and watchlist hit alerts.

## F10 - Network Graph

- [ ] Interactive graph with filters and risk encoding.
- [ ] Expandable node neighborhoods and suspicious cluster highlighting.
- [ ] Navigation controls (zoom/pan/minimap).

## F11 - Authentication and Authorization

- [ ] JWT auth with refresh lifecycle.
- [ ] Azure AD SSO option.
- [ ] MFA flows.
- [ ] RBAC enforcement across admin/analyst/investigator/viewer.
- [ ] API key auth for system integrations.

## F12 - Audit Trail

- [ ] User/system action logging coverage.
- [ ] Append-only/tamper-resistant audit storage model.
- [ ] Audit viewer filters and export.

## F13 - Notifications and Webhooks

- [x] In-app notifications center.
- [x] Email/SMS severity-based delivery.
- [x] Webhooks with signed payloads and retries.
- [x] User notification preferences.
- [x] Role-targeted recipient policy for operational alerting (admin/investigator defaults).

## F14 - Settings and Configuration

- [x] Risk threshold management.
- [x] Auto-block and assignment rules.
- [x] Notification and integration settings.
- [x] Data retention and rate-limit configuration.
- [x] Feature flags for ML/rules/integrations.

## Cross-Cutting Completion Criteria

- [ ] Frontend pages and detail views wired end-to-end (no placeholders).
- [x] Backend APIs fully implemented and validated.
- [ ] Required DB indexes/migrations applied.
- [x] Unit and integration tests for critical paths.
- [ ] WebSocket flows validated with live demo.
- [x] End-to-end demo script documented and runnable.

