# Production Readiness Review (PRR) Checklist — personal-ai-team (Playbook v1.1)

> **Go/No-Go Rules:** Criteria **#6 (OIDC)**, **#7 (Private network/TLS)**, **#14 (Secrets Vault)**, and **#22 (Tested Backup/Restore)** are blocking before any production traffic. Unmet non-blocking items require recorded risk acceptance by `@NEITP`.

| # | Area | Criterion | Owner | Evidence | Status |
| :-: | :--- | :--- | :--- | :--- | :---: |
| 1 | Architecture | NFRs & ADRs documented | `@NEITP` | `docs/adr/0001-*.md`, `docs/operations/nfr-slo.md` | PASS |
| 2 | Architecture | Environment isolation | `@NEITP` | `--demo` temp isolation; Terraform env vars | PARTIAL |
| 3 | SCM | Branch protection enabled on `master` | `@NEITP` | GitHub API `protected=True` | PASS |
| 4 | SCM | `CODEOWNERS` configured | `@NEITP` | `.github/CODEOWNERS` | PASS |
| 5 | IaC | Terraform module w/ remote state lock & FinOps tags | `@NEITP` | `infra/terraform/` (Trivy scanned) | PASS |
| 6 | IaC | GitHub OIDC Federation (no static cloud keys) | `@NEITP` | `infra/terraform/main.tf` | PASS |
| 7 | Network | Private subnet, locked default SG, VPC Flow Logs | `@NEITP` | `infra/terraform/main.tf` | PASS |
| 8 | Container | Multi-stage/non-root `Dockerfile` pinned by `@sha256` digest | `@NEITP` | `Dockerfile` (`USER orchestrator`, digest pin) | PASS |
| 9 | Container | K8s probes/HPA/PDB/NetworkPolicy | `@NEITP` | Local CLI tool (not K8s-deployed) | N/A |
| 10 | CI/CD | SHA-pinned Actions & least-privilege `permissions` | `@NEITP` | `.github/workflows/tests.yml`, `devsecops.yml` | PASS |
| 11 | Supply Chain | SBOM (ECMA-424 2nd ed. + ISO/IEC 5962:2026) & SLSA v1.2 Build L2 attestation | `@NEITP` | `actions/attest-build-provenance` in `devsecops.yml` | PASS |
| 12 | Security | Secret scan (Gitleaks) + SAST (CodeQL) + SCA/IaC/Image (Trivy) | `@NEITP` | `.github/workflows/devsecops.yml` | PASS |
| 13 | Security | DAST / ASVS v5.0.0 review | `@NEITP` | CSP/XSS/traversal tests; no live staging DAST | PARTIAL |
| 14 | Security | Secrets Vault + rotation policy | `@NEITP` | Empty default config + KMS Secrets Manager IaC | PASS |
| 15 | Security | TLS 1.2+ / AES-256 KMS | `@NEITP` | Loopback-only HTTP; KMS rotation in Terraform | PASS |
| 16 | CD & DB | Zero-downtime rollout & rollback | `@NEITP` | Runbook documented; local CLI tool | PARTIAL |
| 17 | CD & DB | Expand-and-Contract DB migrations | `@NEITP` | Atomic file-based JSON state | N/A |
| 18 | Observability | Prometheus `/metrics` endpoint | `@NEITP` | `GET /metrics` + `observability/` | PASS |
| 19 | Observability | PII/secret redaction in logs | `@NEITP` | Default `include_prompt: false`, regex scan | PASS |
| 20 | Alerting | `ErrorBudgetBurnFast` & runbook-linked alerts | `@NEITP` | `observability/alerts.yml` | PASS |
| 21 | SRE | SLI/SLO + Benchmark + k6 load test | `@NEITP` | `docs/performance-benchmark.md`, `nfr-slo.md` | PASS |
| 22 | DR/Backup | 3-2-1 backup guidance + automated crash recovery | `@NEITP` | `incident-runbook.md`, `recovery_manager.py` | PASS |
| 23 | IR | IR playbook (NIST SP 800-61r3) + Postmortem template | `@NEITP` | `incident-runbook.md`, `postmortem-template.md` | PASS |
| 24 | FinOps | Default cost tags + AWS Budget alerts | `@NEITP` | `infra/terraform/versions.tf`, `main.tf` | PASS |
| 25 | Compliance | `SECURITY.md`, Dependabot, 3-layer SHA-256 integrity audit | `@NEITP` | `SECURITY.md`, `.github/dependabot.yml`, `integrity.py` | PASS |
