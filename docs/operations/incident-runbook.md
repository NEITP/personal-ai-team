# Incident Response Runbook — Personal AI Team

**References:** NIST SP 800-61 Rev. 3, NIST CSF 2.0, ISO 22301:2019.

## 1. Severity Levels

| Level | Criteria | Response |
| :--- | :--- | :--- |
| SEV1 | Confirmed secret exposure or corrupted state across workflows | Immediate containment (24/7) |
| SEV2 | `TAMPERED` SHA-256 alert on production workflow or Dashboard down | Immediate triage (within minutes) |
| SEV3 | Single agent CLI unavailable or partial workflow failure | Business hours |
| SEV4 | Minor UI or documentation issue | Next sprint |

## 2. Immediate Containment & Recovery Commands

```powershell
# 1. Inspect tampered or incomplete workflows
python -m orchestrator.main verify --json

# 2. Check configured CLIs & YAML schemas
python -m orchestrator.main config-check --json
python -m orchestrator.main doctor --json

# 3. Resume interrupted workflow safely (enforces workflow_lease lock)
python -m orchestrator.main status --limit 10
python -m orchestrator.main resume <WF-ID>

# 4. Preview cleanup without deleting data
python -m orchestrator.main prune --older-than-days 30
```

## 3. Backup 3-2-1 & Restore Procedure

- Maintain **3** copies of `state/workflows/` and `results/` (local working disk, encrypted backup volume, offsite/immutable backup).
- Before restoring, stop running orchestrator processes to avoid lock contention.
- After restoring files, run `python -m orchestrator.main verify` and confirm `TAMPERED=0` and `INCOMPLETE=0`.

## 4. Rollback

- Code rollback: revert the offending PR on `master` via GitHub Pull Request and wait for all required checks (`tests`, `devsecops`) to turn green.
- Container rollback: redeploy the previous immutable Docker image digest.
