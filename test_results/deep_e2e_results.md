# Deep E2E Validation Results

- Started: 2026-03-21T15:08:54.648566+00:00
- Finished: 2026-03-21T15:09:43.282338+00:00
- Passed: 28
- Failed: 0

## Checks
- [PASS] frontend:/ -> reachable
- [PASS] frontend:/login -> reachable
- [PASS] frontend:/dashboard -> reachable
- [PASS] frontend:/transactions -> reachable
- [PASS] frontend:/fraud-alerts -> reachable
- [PASS] frontend:/cases -> reachable
- [PASS] frontend:/analytics -> reachable
- [PASS] frontend:/reports -> reachable
- [PASS] frontend:/ml-registry -> reachable
- [PASS] frontend:/watchlists -> reachable
- [PASS] frontend:/network-graph -> reachable
- [PASS] frontend:/settings -> reachable
- [PASS] backend:auth/login -> login successful
- [PASS] backend:entities/list -> loaded 80 entities
- [PASS] backend:watchlists/import -> csv imported
- [PASS] backend:watchlists/screen -> screen endpoint working
- [PASS] backend:watchlists/bulk-screen -> bulk screen endpoint working
- [PASS] backend:transactions/ingest -> inserted streaming and batch traffic
- [PASS] backend:dashboard/mode-signal -> mode computable from channel volume: online
- [PASS] backend:network-graph -> medium/high graph populated
- [PASS] backend:/analytics/overview -> ok
- [PASS] backend:/analytics/fraud-trends?period=daily -> ok
- [PASS] backend:/analytics/model-performance -> ok
- [PASS] backend:/analytics/rule-effectiveness -> ok
- [PASS] backend:/fraud-alerts?page=1&page_size=50 -> ok
- [PASS] backend:/cases?page=1&page_size=50 -> ok
- [PASS] backend:/models?page=1&page_size=50 -> ok
- [PASS] backend:/settings -> ok
