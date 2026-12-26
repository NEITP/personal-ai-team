"""Command line interface for starting and inspecting workflows."""

import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


def build_cli_parser(configuration):
    parser = argparse.ArgumentParser(
        prog="personal-ai-team",
        description="Run and manage Personal AI Team workflows.",
    )
    commands = parser.add_subparsers(dest="command")

    doctor_parser = commands.add_parser("doctor", help="Check configured agent CLIs and versions")
    doctor_parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")

    config_check_parser = commands.add_parser(
        "config-check",
        help="Validate YAML configs and JSON schemas",
    )
    config_check_parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")

    stats_parser = commands.add_parser(
        "stats",
        help="Show workflow telemetry, latency percentiles, and costs",
    )
    stats_parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")

    verify_parser = commands.add_parser(
        "verify",
        help="Verify 3-layer SHA-256 integrity of workflows and artifacts",
    )
    verify_parser.add_argument("workflow_id", nargs="?")
    verify_parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")

    export_parser = commands.add_parser(
        "export",
        help="Export a workflow audit report in Markdown or JSON",
    )
    export_parser.add_argument("workflow_id")
    export_parser.add_argument("--format", dest="fmt", choices=("markdown", "json"), default="markdown")
    export_parser.add_argument("--output", help="Write exported report to a file path")

    demo_parser = commands.add_parser(
        "demo",
        help="Run an isolated zero-dependency demo workflow suite",
    )
    demo_parser.add_argument("--output-dir", help="Optional directory for demo state and artifacts")
    demo_parser.add_argument(
        "--include-tamper-demo",
        action="store_true",
        help="Include an intentionally tampered workflow to demonstrate SHA-256 detection",
    )
    demo_parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")

    dashboard_parser = commands.add_parser(
        "dashboard",
        help="Start the local read-only Web Dashboard",
    )
    dashboard_parser.add_argument("--host", default="127.0.0.1", help="Loopback host (127.0.0.1, localhost, ::1)")
    dashboard_parser.add_argument("--port", type=int, default=8765, help="Port number (0 for ephemeral)")
    dashboard_parser.add_argument("--demo", action="store_true", help="Populate isolated demo workflows automatically")
    dashboard_parser.add_argument("--state-dir", help="Optional state directory override")
    dashboard_parser.add_argument("--results-dir", help="Optional results directory override")

    run_parser = commands.add_parser("run", help="Run a task workflow")
    run_parser.add_argument("task", nargs="+", help="Task prompt")
    run_mode = run_parser.add_mutually_exclusive_group()
    route_options = {"choices": sorted(configuration["routes"])} if configuration["routes"] else {}
    run_mode.add_argument(
        "--route", **route_options,
        help="Choose a configured task route",
    )
    agent_choices = list(configuration["agents"])
    if len(agent_choices) > 1:
        agent_choices.append("all")
    agent_options = {"choices": agent_choices} if agent_choices else {}
    run_mode.add_argument(
        "--agent",
        **agent_options,
        help="Run one configured agent, or all configured agents",
    )
    parallel_mode = run_parser.add_mutually_exclusive_group()
    parallel_mode.add_argument(
        "--parallel",
        dest="parallel_execution",
        action="store_true",
        help="Run selected agents concurrently",
    )
    parallel_mode.add_argument(
        "--sequential",
        dest="parallel_execution",
        action="store_false",
        help="Run selected agents in sequence",
    )
    run_parser.set_defaults(parallel_execution=None)

    status_parser = commands.add_parser(
        "status",
        help="Show one workflow or recent workflow statuses",
    )
    status_parser.add_argument("workflow_id", nargs="?")
    status_parser.add_argument("--limit", type=int, default=10)
    status_parser.add_argument(
        "--show-task", action="store_true",
        help="Display stored task text (may contain sensitive data)",
    )
    status_parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")

    resume_parser = commands.add_parser(
        "resume",
        help="Resume a workflow; omit its ID when only one is recoverable",
    )
    resume_parser.add_argument("workflow_id", nargs="?")

    prune_parser = commands.add_parser(
        "prune",
        help="Preview or remove old completed workflow data",
    )
    prune_parser.add_argument("--older-than-days", type=int, default=30)
    prune_parser.add_argument(
        "--apply",
        action="store_true",
        help="Delete the previewed workflow state and unshared artifacts",
    )
    return parser


def show_workflow_status(runtime, workflow_id=None, limit=10, show_task=False):
    """Print concise state and timing information for saved workflows."""
    try:
        if workflow_id:
            workflows = [runtime.task_manager.get_task(workflow_id)]
        else:
            if limit < 1:
                print("[STATUS] --limit must be at least 1.")
                return False
            workflows = runtime.task_manager.get_all_tasks()[:limit]
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"[STATUS] Cannot read workflow state: {exc}")
        return False

    if not workflows:
        print("No workflows found.")
        return True

    for index, workflow in enumerate(workflows):
        if index:
            print()
        print(f"Workflow: {workflow.get('workflow_id', '(unknown)')}")
        print(f"Status: {workflow.get('status', 'UNKNOWN')}")
        task_text = workflow.get("task", "") if show_task else "[hidden; use --show-task to display]"
        print(f"Task: {task_text}")
        for agent, state in workflow.get("agents", {}).items():
            detail = f"  {agent}: {state.get('status', 'UNKNOWN')}"
            if state.get("error"):
                detail += f" | {state['error']}"
            print(detail)
            metrics = state.get("metrics", {})
            if metrics:
                last_duration = metrics.get("duration_seconds")
                total_duration = metrics.get("total_duration_seconds", 0)
                duration_text = (
                    f"last {last_duration:.2f}s, total {total_duration:.2f}s"
                    if last_duration is not None
                    else f"total {total_duration:.2f}s"
                )
                cost = metrics.get("cost_usd")
                cost_text = f"${cost:.4f}" if cost is not None else "unknown"
                print(
                    f"    attempts: {metrics.get('attempts', 0)} | "
                    f"duration: {duration_text} | cost: {cost_text}"
                )
        if workflow.get("final_report"):
            print(f"Final report: {workflow['final_report']}")
        if workflow.get("error"):
            print(f"Workflow error: {workflow['error']}")
        synthesis = workflow.get("synthesis", {})
        synthesis_duration = synthesis.get("duration_seconds")
        if synthesis_duration is not None:
            cost = synthesis.get("cost_usd")
            cost_text = f"${cost:.4f}" if cost is not None else "unknown"
            print(f"Synthesis: {synthesis_duration:.2f}s | cost: {cost_text}")
    return True


def _select_resume_id(runtime, workflow_id=None):
    if workflow_id:
        return workflow_id
    candidates = runtime.recovery_manager.get_recovery_candidates()
    if len(candidates) == 1:
        return candidates[0]["workflow_id"]
    if not candidates:
        print("No recoverable workflows found.")
    else:
        print("More than one workflow can be resumed. Choose an ID:")
        for workflow in candidates:
            print(f"- {workflow['workflow_id']} ({workflow['status']})")
    return None


def _select_agents(runtime, cli_args):
    if cli_args.route:
        return runtime.agents_for_route(
            runtime.CONFIGURATION,
            cli_args.route,
        )
    if cli_args.agent == "all":
        return list(runtime.CONFIGURATION["agents"])
    if cli_args.agent:
        if cli_args.agent not in runtime.CONFIGURATION["agents"]:
            raise ValueError(f"Agent '{cli_args.agent}' is not configured and enabled.")
        return [cli_args.agent]
    if runtime.CONFIGURATION["routes"]:
        first_route = next(iter(runtime.CONFIGURATION["routes"]))
        return runtime.agents_for_route(runtime.CONFIGURATION, first_route)
    if runtime.CONFIGURATION["agents"]:
        return [next(iter(runtime.CONFIGURATION["agents"]))]
    raise ValueError("No agents are configured. Add one in config/agents.yaml first.")


def _check_config(runtime):
    errors = []
    warnings = []
    project_root = Path(getattr(runtime, "PROJECT_ROOT", Path(__file__).resolve().parents[1]))
    try:
        loaded = runtime.load_configuration()
    except Exception as exc:
        errors.append(f"Configuration error: {exc}")
        return {"ok": False, "errors": errors, "warnings": warnings, "agents": 0, "routes": 0, "schemas": []}

    if not loaded["agents"]:
        warnings.append("No agents configured. Add one in config/agents.yaml.")
    if not loaded["routes"]:
        warnings.append("No routes configured in config/routing.yaml.")

    schemas_checked = []
    for schema_name in ("task_spec.schema.json", "agent_result.schema.json"):
        schema_path = project_root / "schemas" / schema_name
        if not schema_path.is_file():
            errors.append(f"Missing schema file: schemas/{schema_name}")
            schemas_checked.append({"schema": schema_name, "ok": False})
            continue
        try:
            data = json.loads(schema_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or "$schema" not in data:
                errors.append(f"Schema missing $schema field: schemas/{schema_name}")
                schemas_checked.append({"schema": schema_name, "ok": False})
            else:
                schemas_checked.append({"schema": schema_name, "ok": True})
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"Invalid schema JSON in schemas/{schema_name}: {exc}")
            schemas_checked.append({"schema": schema_name, "ok": False})

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "agents": len(loaded["agents"]),
        "routes": len(loaded["routes"]),
        "max_agents": loaded["max_agents"],
        "allow_parallel_execution": loaded["allow_parallel_execution"],
        "schemas": schemas_checked,
    }


def _run_cli_command(runtime, cli_args):
    if cli_args.command == "config-check":
        report = _check_config(runtime)
        if cli_args.as_json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            status = "OK" if report["ok"] else "FAILED"
            print(f"[CONFIG-CHECK] {status} | agents={report['agents']} routes={report['routes']}")
            for warning in report["warnings"]:
                print(f"[WARN] {warning}")
            for error in report["errors"]:
                print(f"[ERROR] {error}")
        return 0 if report["ok"] else 1

    if cli_args.command == "doctor":
        failed = False
        results = []
        if not runtime.CONFIGURATION["agents"]:
            if cli_args.as_json:
                print(json.dumps({"ok": True, "agents": [], "message": "No agents configured. Add one in config/agents.yaml."}, indent=2))
            else:
                print("[INFO] No agents configured. Add one in config/agents.yaml.")
            return 0
        for agent, agent_config in runtime.CONFIGURATION["agents"].items():
            try:
                if not runtime.agent_adapters.is_available(agent, agent_config):
                    raise runtime.agent_adapters.AgentAdapterError(
                        f"CLI '{agent_config.get('command', agent)}' not found on PATH."
                    )
                version = runtime.agent_adapters.probe_version(agent, agent_config)
                results.append({"agent": agent, "ok": True, "version": version, "error": None})
                if not cli_args.as_json:
                    print(f"[OK] {agent}: {version}")
            except runtime.agent_adapters.AgentAdapterError as exc:
                results.append({"agent": agent, "ok": False, "version": None, "error": str(exc)})
                if not cli_args.as_json:
                    print(f"[ERROR] {agent}: {exc}")
                failed = True
        if cli_args.as_json:
            print(json.dumps({"ok": not failed, "agents": results}, ensure_ascii=False, indent=2))
        return 1 if failed else 0

    if cli_args.command == "stats":
        data = runtime.analytics.compute_analytics()
        if cli_args.as_json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0
        print(f"Total workflows: {data['total_workflows']} | Success rate: {data['success_rate_pct']:.2f}%")
        print(
            f"Duration: avg {data['duration']['avg_seconds']:.2f}s | "
            f"p50 {data['duration']['p50_seconds']:.2f}s | p95 {data['duration']['p95_seconds']:.2f}s"
        )
        print(f"Total cost: ${data['total_cost_usd']:.6f} | Tokens: {data['total_tokens']}")
        ig = data["integrity"]
        print(
            f"Integrity: verified={ig['verified']} legacy={ig['legacy_valid']} "
            f"tampered={ig['tampered']} incomplete={ig['incomplete']}"
        )
        if data["agents"]:
            print("Agents:")
            for agent_id, metrics in data["agents"].items():
                avg_d = metrics["avg_duration_seconds"]
                avg_text = f"{avg_d:.2f}s" if avg_d is not None else "-"
                print(
                    f"  {agent_id}: runs={metrics['runs']} ok={metrics['successes']} "
                    f"fail={metrics['failures']} retries={metrics['retries']} "
                    f"avg={avg_text} cost=${metrics['total_cost_usd']:.6f}"
                )
        return 0

    if cli_args.command == "verify":
        if cli_args.workflow_id:
            result = runtime.integrity.verify_workflow(cli_args.workflow_id)
            ok = result["status"] in {"VERIFIED", "LEGACY_VALID"}
            if cli_args.as_json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(f"Workflow: {result['workflow_id']} | Integrity: {result['status']}")
                for layer_name, layer_data in result["layers"].items():
                    print(f"  {layer_name}: {layer_data['status']}")
                    for issue in layer_data.get("issues", []):
                        print(f"    - {issue}")
            return 0 if ok else 1
        report = runtime.integrity.verify_all_workflows()
        if cli_args.as_json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            c = report["counts"]
            print(
                f"Verified {report['total']} workflow(s): "
                f"VERIFIED={c['VERIFIED']} LEGACY_VALID={c['LEGACY_VALID']} "
                f"TAMPERED={c['TAMPERED']} INCOMPLETE={c['INCOMPLETE']}"
            )
            for item in report["workflows"]:
                if item["status"] not in {"VERIFIED", "LEGACY_VALID"}:
                    print(f"  [ALERT] {item['workflow_id']}: {item['status']}")
        return 0 if report["ok"] else 1

    if cli_args.command == "export":
        try:
            content = runtime.analytics.export_workflow(cli_args.workflow_id, fmt=cli_args.fmt)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print(f"[EXPORT] Cannot export workflow: {exc}")
            return 1
        if cli_args.output:
            target = Path(cli_args.output)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            print(f"[EXPORT] Saved {cli_args.fmt} report to {target}")
        else:
            print(content, end="")
        return 0

    if cli_args.command == "demo":
        if cli_args.output_dir:
            report = runtime.demo_runner.run_demo_suite(
                cli_args.output_dir,
                include_tamper_demo=cli_args.include_tamper_demo,
            )
        else:
            with TemporaryDirectory(prefix="pat-demo-") as temp_dir:
                report = runtime.demo_runner.run_demo_suite(
                    temp_dir,
                    include_tamper_demo=cli_args.include_tamper_demo,
                )
        if cli_args.as_json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            c = report["verification"]["counts"]
            print(f"Demo suite finished: {len(report['workflow_ids'])} workflow(s)")
            print(
                f"Integrity: VERIFIED={c['VERIFIED']} TAMPERED={c['TAMPERED']} "
                f"INCOMPLETE={c['INCOMPLETE']}"
            )
            if report.get("tampered_workflow_id"):
                print(f"Tamper demo workflow: {report['tampered_workflow_id']}")
        return 0

    if cli_args.command == "dashboard":
        try:
            return runtime.dashboard.serve_dashboard(
                host=cli_args.host,
                port=cli_args.port,
                state_dir=cli_args.state_dir,
                results_dir=cli_args.results_dir,
                demo=cli_args.demo,
            )
        except ValueError as exc:
            print(f"[DASHBOARD] {exc}")
            return 2

    if cli_args.command == "status":
        if cli_args.as_json:
            try:
                if cli_args.workflow_id:
                    items = [runtime.task_manager.get_task(cli_args.workflow_id)]
                else:
                    if cli_args.limit < 1:
                        print(json.dumps({"error": "--limit must be at least 1."}))
                        return 1
                    items = runtime.task_manager.get_all_tasks()[:cli_args.limit]
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                print(json.dumps({"error": str(exc)}))
                return 1
            sanitized = []
            for wf in items:
                copy_wf = dict(wf)
                if not cli_args.show_task:
                    copy_wf["task"] = "[hidden; use --show-task to display]"
                sanitized.append(copy_wf)
            print(json.dumps({"workflows": sanitized}, ensure_ascii=False, indent=2))
            return 0
        return 0 if show_workflow_status(
            runtime,
            cli_args.workflow_id,
            cli_args.limit,
            cli_args.show_task,
        ) else 1

    if cli_args.command == "resume":
        workflow_id = _select_resume_id(runtime, cli_args.workflow_id)
        if not workflow_id:
            return 0
        return runtime.resume_workflow(workflow_id) or 0

    if cli_args.command == "prune":
        try:
            report = runtime.prune_workflows(
                older_than_days=cli_args.older_than_days,
                apply=cli_args.apply,
            )
        except ValueError as exc:
            print(f"[PRUNE] {exc}")
            return 2
        if not report["workflows"]:
            print("No completed workflows match the retention cutoff.")
            return 0
        for item in report["workflows"]:
            print(f"Workflow: {item['workflow_id']}")
            print(f"  State: {item['workflow_file']}")
            for artifact in sorted(item["artifacts"]):
                print(f"  Artifact: {artifact}")
        if not cli_args.apply:
            print("Preview only. Add --apply to delete these files.")
            return 0
        print(f"Deleted files: {len(report['deleted'])}")
        for error in report["errors"]:
            print(f"[PRUNE] Could not delete: {error}")
        return 1 if report["errors"] else 0

    prompt = " ".join(cli_args.task).strip()
    try:
        selected_agents = _select_agents(runtime, cli_args)
    except ValueError as exc:
        print(f"[CONFIG] {exc}")
        return 2

    parallel = runtime.CONFIGURATION["parallel_execution"]
    if cli_args.route:
        try:
            route_mode = runtime.route_execution(
                runtime.CONFIGURATION,
                cli_args.route,
            )
        except ValueError as exc:
            print(f"[ROUTE] {exc}")
            return 2
        if route_mode == "sequential" and cli_args.parallel_execution is True:
            print(f"[ROUTE] {cli_args.route} is configured for sequential execution.")
            return 2
        if route_mode == "parallel" and cli_args.parallel_execution is False:
            print(f"[ROUTE] {cli_args.route} is configured for parallel execution.")
            return 2
        if route_mode == "parallel":
            parallel = True
        elif route_mode == "sequential":
            parallel = False
        elif cli_args.parallel_execution is not None:
            parallel = cli_args.parallel_execution
    elif cli_args.parallel_execution is not None:
        parallel = cli_args.parallel_execution

    if parallel and not runtime.CONFIGURATION["allow_parallel_execution"]:
        print("[POLICY] Parallel execution is disabled by policy.")
        return 2
    return runtime.run_workflow(prompt, selected_agents, parallel=parallel)


def _run_interactive(runtime):
    print("=" * 50)
    print("PERSONAL AI TEAM - ORCHESTRATOR")
    print("=" * 50)
    print("\nSelect operation:")
    print("\nConfigured agents:")
    if not runtime.AGENTS:
        print("  None yet. Add agents in config/agents.yaml, then restart.")
    for menu_key, selected in runtime.AGENTS.items():
        agent = selected[0]
        label = runtime.CONFIGURATION["agents"][agent].get("name", agent)
        print(f"{menu_key}. {label} ({agent})")
    route_key, resume_key = "r", "s"
    if runtime.CONFIGURATION["routes"]:
        print(f"{route_key}. Choose a configured route")
    print(f"{resume_key}. Resume interrupted workflow")

    choice = input("\nYour choice: ").strip()
    if choice == resume_key:
        workflow_id = runtime.select_recovery_workflow()
        if workflow_id:
            return runtime.resume_workflow(workflow_id)
        return 0

    route_execution_mode = "either"
    if choice == route_key and runtime.CONFIGURATION["routes"]:
        route_names = list(runtime.CONFIGURATION["routes"])
        print("\nTask types:")
        for index, name in enumerate(route_names, start=1):
            print(f"{index}. {name.replace('_', ' ').title()}")
        route_choice = input("Choose task type: ").strip()
        try:
            route_index = int(route_choice) - 1
            if route_index < 0 or route_index >= len(route_names):
                raise IndexError("task type selection is out of range")
            route_name = route_names[route_index]
            selected_agents = runtime.agents_for_route(
                runtime.CONFIGURATION,
                route_name,
            )
            route = runtime.CONFIGURATION["routes"][route_name]
            route_execution_mode = runtime.route_execution(
                runtime.CONFIGURATION,
                route_name,
            )
        except (ValueError, IndexError) as exc:
            print(f"Invalid or unavailable route: {exc}")
            return 2
    elif choice in runtime.AGENTS:
        selected_agents = runtime.AGENTS[choice]
    else:
        print("Invalid choice.")
        return 2

    if len(selected_agents) > runtime.CONFIGURATION["max_agents"]:
        print(
            "Selected workflow exceeds configured maximum of "
            f"{runtime.CONFIGURATION['max_agents']} agent(s)."
        )
        return 2

    parallel = False
    if route_execution_mode == "sequential":
        print("This route is configured for sequential execution.")
    elif route_execution_mode == "parallel":
        parallel = True
    elif len(selected_agents) > 1 and runtime.CONFIGURATION["allow_parallel_execution"]:
        default_parallel = runtime.CONFIGURATION["parallel_execution"]
        answer = input(
            "Run agents concurrently? "
            f"{'[Y/n]' if default_parallel else '[y/N]'}: "
        ).strip().lower()
        parallel = (
            answer not in {"n", "no"}
            if default_parallel
            else answer in {"y", "yes"}
        )

    prompt = runtime.read_multiline_prompt()
    if not prompt:
        print("Task cannot be empty.")
        return 2
    print("\nSelected agents:", ", ".join(selected_agents))
    return runtime.run_workflow(prompt, selected_agents, parallel=parallel)


def main(argv=None, runtime=None):
    """Entry point; runtime injection keeps CLI behavior easy to test."""
    if runtime is None:
        try:
            from . import main as runtime
        except ImportError:
            import main as runtime

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="backslashreplace")
            except (OSError, ValueError):
                pass

    argv = sys.argv[1:] if argv is None else argv
    parser = build_cli_parser(runtime.CONFIGURATION)
    cli_args = parser.parse_args(argv) if argv else None
    if cli_args and cli_args.command:
        return _run_cli_command(runtime, cli_args)
    if cli_args and cli_args.command is None and argv:
        parser.error(f"unknown command: {argv[0]}")
    return _run_interactive(runtime)
