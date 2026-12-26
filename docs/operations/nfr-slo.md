# NFR, SLI/SLO & Error Budget Specification

**References:** Google SRE Book & Workbook, AWS Well-Architected Reliability Pillar.

## 1. Non-Functional Requirements (NFR)

| Category | Target | Measurement |
| :--- | :--- | :--- |
| Supported Platforms | Windows, Linux, macOS (Python 3.10–3.12) | 9-cell GitHub Actions matrix |
| Dashboard Availability | 99.9% (local/staging service window) | `/api/health` + Prometheus `up` |
| Dashboard Latency (p95) | <= 300 ms at 20 concurrent VUs | `benchmarks/k6/dashboard-load.js` |
| Crash Recovery | Reuse 100% of valid schema-matched agent results | `tests/test_process_crash_recovery.py` |
| Integrity Verification | 100% detection of post-seal edits (exit code `1`) | `orchestrator/integrity.py` |
| RPO / RTO (local state) | RPO: per atomic workflow step / RTO: < 5 min via `resume` | Advisory locks + atomic replace |

## 2. SLI / SLO / Error Budget

| SLI | SLO (30-day rolling) | Error Budget |
| :--- | :--- | :--- |
| Non-5xx HTTP ratio on Dashboard (`/api/*`) | 99.9% | 0.1% (~43.2 min / 30d) |
| Integrity check pass ratio on sealed workflows | 100.0% (any `TAMPERED` triggers SEV2) | 0% |

## 3. Error Budget Policy

- Budget remaining > 25%: proceed with normal feature delivery.
- Budget remaining <= 25%: prioritize reliability/performance fixes before new features.
- Budget exhausted: freeze non-security feature merges until root cause and regression tests land.
