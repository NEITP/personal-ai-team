"""Zero-dependency loopback-only read-only Web Dashboard for Personal AI Team."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import threading
import time
from urllib.parse import parse_qs, unquote, urlparse

try:
    from . import analytics, configuration, demo_runner, integrity, state_manager
    from .openapi_spec import build_openapi_spec
except ImportError:
    import analytics
    import configuration
    import demo_runner
    import integrity
    import state_manager
    from openapi_spec import build_openapi_spec


ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
STATIC_DIR = Path(__file__).resolve().parent / "static"
CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "frame-ancestors 'none'"
)
_WORKFLOW_ROUTE_RE = re.compile(r"^/api/workflows/([^/]+)(?:/(verify|report))?$")
_MIME_OVERRIDES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
}


def validate_loopback_host(host):
    if host not in ALLOWED_LOOPBACK_HOSTS:
        raise ValueError(
            f"Dashboard host must be a loopback address ({', '.join(sorted(ALLOWED_LOOPBACK_HOSTS))}); got {host!r}."
        )
    return host


def sanitize_configuration(cfg, demo_mode=False):
    """Return non-sensitive config metadata suitable for UI display."""
    if demo_mode:
        agents = [
            {"id": role, "adapter": "command", "enabled": True, "source": "demo-mock"}
            for role in ("planner", "reviewer", "architect", "security", "synthesizer")
        ]
        routes = [
            {"name": "demo_sequential", "primary": "planner", "reviewer": "reviewer", "execution": "sequential"},
            {"name": "demo_parallel", "primary": "architect", "secondary": "security", "execution": "parallel"},
        ]
        return {
            "mode": "demo",
            "agents": agents,
            "routes": routes,
            "synthesis_agent": "synthesizer",
            "limits": {
                "max_agents": 4,
                "max_retries": 0,
                "allow_parallel_execution": True,
                "timeout_seconds": 30,
            },
            "security": {
                "restrict_workspace": True,
                "scan_secret_content": True,
                "include_prompt_in_logs": False,
                "include_raw_output_in_logs": False,
            },
        }

    agents = [
        {
            "id": agent_id,
            "adapter": entry.get("adapter", "command"),
            "enabled": bool(entry.get("enabled", True)),
            "source": "config/agents.yaml",
        }
        for agent_id, entry in sorted(cfg.get("agents", {}).items())
    ]
    routes = [
        {
            "name": name,
            "primary": route.get("primary"),
            "reviewer": route.get("reviewer"),
            "secondary": route.get("secondary"),
            "execution": route.get("execution", "sequential"),
        }
        for name, route in sorted(cfg.get("routes", {}).items())
    ]
    ctx = cfg.get("context", {})
    log_cfg = cfg.get("logging", {})
    return {
        "mode": "live",
        "agents": agents,
        "routes": routes,
        "synthesis_agent": cfg.get("synthesis_agent"),
        "limits": {
            "max_agents": cfg.get("max_agents", 1),
            "max_retries": cfg.get("max_retries", 0),
            "allow_parallel_execution": bool(cfg.get("allow_parallel_execution", False)),
            "timeout_seconds": cfg.get("timeout_seconds", 900),
        },
        "security": {
            "restrict_workspace": bool(ctx.get("restrict_workspace", True)),
            "scan_secret_content": bool(ctx.get("scan_secret_content", True)),
            "include_prompt_in_logs": bool(log_cfg.get("include_prompt", False)),
            "include_raw_output_in_logs": bool(log_cfg.get("include_raw_output", False)),
        },
    }


def _summarize_workflow(workflow, verification):
    agents = workflow.get("agents", {})
    total_agents = len(agents)
    succeeded = sum(1 for a in agents.values() if a.get("status") == "SUCCESS")
    return {
        "workflow_id": workflow.get("workflow_id"),
        "task": workflow.get("task", ""),
        "status": workflow.get("status", "UNKNOWN"),
        "execution_mode": workflow.get("execution_mode", "sequential"),
        "created_at": workflow.get("created_at"),
        "updated_at": workflow.get("updated_at"),
        "agent_count": total_agents,
        "succeeded_agents": succeeded,
        "duration_seconds": analytics.workflow_duration_seconds(workflow),
        "cost_usd": analytics.workflow_cost_usd(workflow),
        "integrity_status": verification["status"],
        "sealed": verification["sealed"],
        "has_report": bool(workflow.get("final_report")),
        "error": workflow.get("error"),
    }


def create_dashboard_server(
    host="127.0.0.1",
    port=8765,
    workflow_dir=None,
    project_root=None,
    result_dir=None,
    demo_mode=False,
):
    """Create a configured ThreadingHTTPServer bound strictly to loopback."""
    validate_loopback_host(host)
    wf_dir = Path(workflow_dir) if workflow_dir is not None else state_manager.WORKFLOW_DIR
    proj_root = Path(project_root) if project_root is not None else state_manager.PROJECT_ROOT
    res_dir = Path(result_dir) if result_dir is not None else (proj_root / "results")
    static_root = STATIC_DIR.resolve()
    openapi_doc = build_openapi_spec()
    started_at = time.monotonic()
    metrics_lock = threading.Lock()
    http_counters = {"requests": 0, "errors": 0}

    def _render_prometheus_metrics():
        stats = analytics.compute_analytics(
            workflow_dir=wf_dir,
            project_root=proj_root,
            result_dir=res_dir,
        )
        with metrics_lock:
            req_total = http_counters["requests"]
            err_total = http_counters["errors"]
        uptime_seconds = max(0.0, time.monotonic() - started_at)
        lines = [
            "# HELP pat_process_uptime_seconds Seconds since dashboard server started.",
            "# TYPE pat_process_uptime_seconds gauge",
            f"pat_process_uptime_seconds {uptime_seconds:.3f}",
            "# HELP pat_http_requests_total Total HTTP requests handled by dashboard.",
            "# TYPE pat_http_requests_total counter",
            f"pat_http_requests_total {req_total}",
            "# HELP pat_http_errors_total Total HTTP 4xx/5xx responses returned by dashboard.",
            "# TYPE pat_http_errors_total counter",
            f"pat_http_errors_total {err_total}",
            "# HELP pat_workflows_total Total stored workflows.",
            "# TYPE pat_workflows_total gauge",
            f"pat_workflows_total {stats['total_workflows']}",
            "# HELP pat_workflows_success_rate_pct Percentage of workflows with SUCCESS status.",
            "# TYPE pat_workflows_success_rate_pct gauge",
            f"pat_workflows_success_rate_pct {stats['success_rate_pct']:.2f}",
            "# HELP pat_workflows_by_integrity Count of workflows grouped by 3-layer SHA-256 status.",
            "# TYPE pat_workflows_by_integrity gauge",
        ]
        ig = stats.get("integrity", {})
        for label, key in (
            ("VERIFIED", "verified"),
            ("LEGACY_VALID", "legacy_valid"),
            ("TAMPERED", "tampered"),
            ("INCOMPLETE", "incomplete"),
        ):
            lines.append(f'pat_workflows_by_integrity{{status="{label}"}} {ig.get(key, 0)}')
        return "\n".join(lines) + "\n"

    class DashboardHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):  # noqa: A002
            return

        def _send_security_headers(self, is_api=False):
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", CSP_POLICY)
            if is_api:
                self.send_header("Cache-Control", "no-store")

        def _send_bytes(self, status_code, body, content_type, is_api=False, head_only=False):
            with metrics_lock:
                http_counters["requests"] += 1
                if status_code >= 400:
                    http_counters["errors"] += 1
            self.send_response(status_code)
            self._send_security_headers(is_api=is_api)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head_only:
                self.wfile.write(body)

        def _send_json(self, status_code, payload, head_only=False):
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status_code, raw, "application/json; charset=utf-8", is_api=True, head_only=head_only)

        def _send_error_json(self, status_code, message, head_only=False):
            self._send_json(status_code, {"error": message}, head_only=head_only)

        def _reject_write(self):
            body = json.dumps({"error": "Dashboard is read-only (GET/HEAD only)."}).encode("utf-8")
            self.send_response(405)
            self._send_security_headers(is_api=True)
            self.send_header("Allow", "GET, HEAD")
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):  # noqa: N802
            self._reject_write()

        def do_PUT(self):  # noqa: N802
            self._reject_write()

        def do_PATCH(self):  # noqa: N802
            self._reject_write()

        def do_DELETE(self):  # noqa: N802
            self._reject_write()

        def do_HEAD(self):  # noqa: N802
            self._handle_read(head_only=True)

        def do_GET(self):  # noqa: N802
            self._handle_read(head_only=False)

        def _serve_static(self, rel_name, head_only=False):
            if "\x00" in rel_name or "\\" in rel_name:
                self._send_error_json(400, "Invalid asset path.", head_only=head_only)
                return
            candidate = (static_root / rel_name).resolve()
            if not candidate.is_relative_to(static_root) or not candidate.is_file():
                self._send_error_json(404, "Asset not found.", head_only=head_only)
                return
            ext = candidate.suffix.lower()
            content_type = _MIME_OVERRIDES.get(ext) or mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
            self._send_bytes(200, candidate.read_bytes(), content_type, is_api=False, head_only=head_only)

        def _handle_read(self, head_only=False):
            parsed = urlparse(self.path)
            raw_path = unquote(parsed.path)
            query = parse_qs(parsed.query)

            if raw_path == "/favicon.ico":
                self.send_response(204)
                self._send_security_headers(is_api=False)
                self.end_headers()
                return

            if raw_path in {"/", "/index.html"}:
                return self._serve_static("index.html", head_only=head_only)
            if raw_path.startswith("/static/"):
                return self._serve_static(raw_path[len("/static/"):], head_only=head_only)

            if raw_path == "/metrics":
                payload = _render_prometheus_metrics().encode("utf-8")
                return self._send_bytes(
                    200,
                    payload,
                    "text/plain; version=0.0.4; charset=utf-8",
                    is_api=True,
                    head_only=head_only,
                )

            if raw_path == "/api/health":
                wf_count = len(integrity.list_workflow_files(wf_dir))
                return self._send_json(200, {
                    "status": "ok",
                    "service": "personal-ai-team-dashboard",
                    "workflow_count": wf_count,
                    "demo_mode": demo_mode,
                    "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
                }, head_only=head_only)

            if raw_path == "/api/openapi.json":
                return self._send_json(200, openapi_doc, head_only=head_only)

            if raw_path == "/api/config":
                try:
                    cfg = {} if demo_mode else configuration.load_configuration()
                except Exception as exc:
                    return self._send_error_json(500, f"Cannot load configuration: {exc}", head_only=head_only)
                return self._send_json(200, sanitize_configuration(cfg, demo_mode=demo_mode), head_only=head_only)

            if raw_path == "/api/stats":
                stats = analytics.compute_analytics(
                    workflow_dir=wf_dir,
                    project_root=proj_root,
                    result_dir=res_dir,
                )
                return self._send_json(200, stats, head_only=head_only)

            if raw_path == "/api/workflows":
                status_filter = (query.get("status", [""])[0] or "").strip().upper()
                mode_filter = (query.get("mode", [""])[0] or "").strip().lower()
                search_q = (query.get("q", [""])[0] or "").strip().lower()

                items = []
                for wf_path in integrity.list_workflow_files(wf_dir):
                    try:
                        wf = json.loads(wf_path.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        continue
                    wf_id = wf.get("workflow_id", wf_path.stem)
                    ver = integrity.verify_workflow(
                        wf_id,
                        workflow_dir=wf_dir,
                        project_root=proj_root,
                        result_dir=res_dir,
                    )
                    summary = _summarize_workflow(wf, ver)
                    if status_filter and status_filter != "ALL" and summary["status"].upper() != status_filter:
                        continue
                    if mode_filter and mode_filter != "all" and summary["execution_mode"].lower() != mode_filter:
                        continue
                    if search_q:
                        haystack = f"{summary['workflow_id']} {summary['task']} {summary['status']} {summary['integrity_status']}".lower()
                        if search_q not in haystack:
                            continue
                    items.append(summary)
                return self._send_json(200, {"total": len(items), "workflows": items}, head_only=head_only)

            match = _WORKFLOW_ROUTE_RE.fullmatch(raw_path)
            if match:
                wf_id, subresource = match.group(1), match.group(2)
                if not state_manager.WORKFLOW_ID_PATTERN.fullmatch(wf_id):
                    return self._send_error_json(400, "Invalid workflow ID.", head_only=head_only)
                try:
                    wf, _ = integrity._load_workflow_from_dir(wf_id, wf_dir)
                except FileNotFoundError:
                    return self._send_error_json(404, f"Workflow not found: {wf_id}", head_only=head_only)
                except (OSError, ValueError, json.JSONDecodeError) as exc:
                    return self._send_error_json(500, f"Cannot read workflow: {exc}", head_only=head_only)

                if subresource == "verify":
                    ver = integrity.verify_workflow(
                        wf_id,
                        workflow_dir=wf_dir,
                        project_root=proj_root,
                        result_dir=res_dir,
                    )
                    return self._send_json(200, ver, head_only=head_only)

                if subresource == "report":
                    report_ref = wf.get("final_report")
                    if not report_ref:
                        return self._send_error_json(404, "No final report for this workflow.", head_only=head_only)
                    report_path = integrity._resolve_artifact_path(report_ref, proj_root, res_dir)
                    if report_path is None or not report_path.is_file():
                        return self._send_error_json(404, "Final report file not found on disk.", head_only=head_only)
                    try:
                        content = report_path.read_text(encoding="utf-8")
                    except OSError as exc:
                        return self._send_error_json(500, f"Cannot read report: {exc}", head_only=head_only)
                    return self._send_json(200, {
                        "workflow_id": wf_id,
                        "filename": report_path.name,
                        "content": content,
                    }, head_only=head_only)

                ver = integrity.verify_workflow(
                    wf_id,
                    workflow_dir=wf_dir,
                    project_root=proj_root,
                    result_dir=res_dir,
                )
                agent_results = {}
                for agent_id, agent_state in wf.get("agents", {}).items():
                    ref = agent_state.get("result_file")
                    if not ref:
                        continue
                    a_path = integrity._resolve_artifact_path(ref, proj_root, res_dir)
                    if a_path and a_path.is_file():
                        try:
                            agent_results[agent_id] = json.loads(a_path.read_text(encoding="utf-8"))
                        except (OSError, json.JSONDecodeError):
                            agent_results[agent_id] = None

                return self._send_json(200, {
                    "workflow": wf,
                    "summary": _summarize_workflow(wf, ver),
                    "verification": ver,
                    "agent_results": agent_results,
                }, head_only=head_only)

            return self._send_error_json(404, "Not found.", head_only=head_only)

    class DashboardHTTPServer(ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True
        request_queue_size = 128

    return DashboardHTTPServer((host, int(port)), DashboardHandler)


def serve_dashboard(
    host="127.0.0.1",
    port=8765,
    state_dir=None,
    results_dir=None,
    demo=False,
    include_tamper_demo=True,
):
    """Start the local read-only dashboard server until interrupted."""
    validate_loopback_host(host)
    if demo:
        with TemporaryDirectory(prefix="pat-dashboard-demo-") as temp_dir:
            demo_info = demo_runner.run_demo_suite(temp_dir, include_tamper_demo=include_tamper_demo)
            server = create_dashboard_server(
                host=host,
                port=port,
                workflow_dir=demo_info["workflow_dir"],
                project_root=demo_info["base_dir"],
                result_dir=demo_info["result_dir"],
                demo_mode=True,
            )
            bound_host, bound_port = server.server_address[:2]
            print(f"[DASHBOARD] Demo mode ready at http://{bound_host}:{bound_port}", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("\n[DASHBOARD] Shutting down.")
            finally:
                server.server_close()
        return 0

    proj_root = state_manager.PROJECT_ROOT
    wf_dir = (Path(state_dir) / "workflows") if state_dir else state_manager.WORKFLOW_DIR
    res_dir = Path(results_dir) if results_dir else (proj_root / "results")
    server = create_dashboard_server(
        host=host,
        port=port,
        workflow_dir=wf_dir,
        project_root=proj_root,
        result_dir=res_dir,
        demo_mode=False,
    )
    bound_host, bound_port = server.server_address[:2]
    print(f"[DASHBOARD] Live read-only mode at http://{bound_host}:{bound_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[DASHBOARD] Shutting down.")
    finally:
        server.server_close()
    return 0
