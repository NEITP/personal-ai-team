# ADR-0001: Zero-Dependency Core, Loopback Dashboard & SHA-256 Sealing

- **Status:** Accepted
- **Date:** 2026-12-26
- **Standards:** ISO/IEC/IEEE 32675:2022, NIST SP 800-218 (SSDF v1.1), OWASP ASVS v5.0.0

## Context

`personal-ai-team` orchestrates user-configured local AI CLIs across Windows, Linux, and macOS (Python 3.10–3.12). Adding heavy web frameworks or cloud dependencies would increase supply-chain attack surface and installation friction.

## Decision

1. Keep runtime dependencies strictly to `PyYAML` and `jsonschema`; implement the read-only Web Dashboard on Python stdlib `ThreadingHTTPServer`.
2. Enforce loopback-only binding (`127.0.0.1`, `localhost`, `::1`), `GET`/`HEAD`-only HTTP verbs, strict CSP (`script-src 'self'`), and zero `.innerHTML` DOM sinks.
3. Seal completed workflows with a canonical 3-layer SHA-256 manifest (`state_manifest`, `agent_results`, `final_report`) to detect post-run tampering.
4. Expose Prometheus-compatible telemetry on `GET /metrics` without adding third-party instrumentation libraries.

## Consequences

- **Positive:** Cross-platform portability, tiny container image, minimal CVE surface, clear auditability.
- **Trade-off:** CPython `ThreadingHTTPServer` handles ~132 req/s under 20 VUs (`k6`); deployments requiring high external concurrency should place a reverse proxy or migrate to ASGI behind Zero Trust controls.
