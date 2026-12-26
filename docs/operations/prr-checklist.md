# Production Readiness Review (PRR) Checklist — personal-ai-team

Honest status against the 25-criteria DevOps Production Playbook.

| # | Area | Criterion | Status | Evidence |
| :-: | :--- | :--- | :---: | :--- |
| 1 | Architecture | NFRs & ADRs documented | PASS | `docs/adr/0001-*.md`, `docs/operations/nfr-slo.md` |
| 2 | Architecture | Environment isolation | PARTIAL | Local temp isolation via `--demo`; cloud envs templated in Terraform |
| 3 | SCM | Branch protection enabled on `master` | PASS | Applied post-merge (PR required, force-push/delete blocked) |
| 4 | SCM | `CODEOWNERS` configured | PASS | `.github/CODEOWNERS` |
| 5 | IaC | Terraform module w/ remote state lock & tags | PASS | `infra/terraform/` (Trivy scanned) |
| 6 | IaC | GitHub OIDC Federation (no static cloud keys) | PASS | `infra/terraform/main.tf` |
| 7 | Network | Private subnet, locked default SG, VPC Flow Logs | PASS | `infra/terraform/main.tf` |
| 8 | Container | Non-root Dockerfile & healthcheck | PASS | `Dockerfile` (`USER orchestrator`, `HEALTHCHECK`) |
| 9 | Container | K8s probes/HPA/PDB/NetworkPolicy | N/A | CLI/local tool (not deployed on K8s) |
| 10 | CI/CD | SHA-pinned Actions & least-privilege `permissions` | PASS | `.github/workflows/tests.yml`, `devsecops.yml` |
| 11 | Supply Chain | SBOM (CycloneDX + SPDX) generated on CI | PASS | `anchore/sbom-action` artifacts in `devsecops.yml` |
| 12 | Security | Secret scan (Gitleaks) + SAST (CodeQL) + SCA (Trivy) | PASS | `.github/workflows/devsecops.yml` |
| 13 | Security | DAST / ASVS review | PARTIAL | Manual CSP/XSS/traversal tests; no live staging DAST |
| 14 | Security | Secrets Vault + rotation policy | PASS | Default empty config + KMS Secrets Manager IaC |
| 15 | Security | TLS 1.2+ / AES-256 KMS | PASS | Loopback-only local HTTP; KMS rotation in Terraform |
| 16 | CD & DB | Zero-downtime rollout & rollback | PARTIAL | Documented in runbook; local CLI tool |
| 17 | CD & DB | Expand-and-Contract DB migrations | N/A | File-based JSON workflow state (atomic temp replace) |
| 18 | Observability | Prometheus `/metrics` endpoint | PASS | `GET /metrics` + `observability/` compose stack |
| 19 | Observability | PII/secret redaction in logs | PASS | Default `include_prompt: false`, expanded regex scan |
| 20 | Alerting | Alert rules linked to runbook | PASS | `observability/alerts.yml` |
| 21 | SRE | SLI/SLO + Benchmark + k6 load test | PASS | `docs/performance-benchmark.md`, `docs/operations/nfr-slo.md` |
| 22 | DR/Backup | 3-2-1 backup & restore guidance + crash recovery | PASS | `docs/operations/incident-runbook.md`, `recovery_manager.py` |
| 23 | IR | IR playbook + Blameless Postmortem template | PASS | `docs/operations/incident-runbook.md`, `postmortem-template.md` |
| 24 | FinOps | Default cost tags + AWS Budget alerts | PASS | `infra/terraform/versions.tf`, `main.tf` |
| 25 | Compliance | `SECURITY.md`, Dependabot, 3-layer SHA-256 audit | PASS | `SECURITY.md`, `.github/dependabot.yml`, `integrity.py` |
