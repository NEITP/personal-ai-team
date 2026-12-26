"""Three-layer SHA-256 integrity sealing and verification for workflows."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

try:
    from . import state_manager
    from .validator import validate_result
except ImportError:
    import state_manager
    from validator import validate_result


INTEGRITY_SCHEMA_VERSION = "1.0"


def _utc_now():
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(data):
    """Return hex SHA-256 digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    """Return (hex_sha256, size_bytes) for an existing file."""
    target = Path(path)
    digest = hashlib.sha256()
    size = 0
    with target.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _canonical_json(payload):
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _resolve_artifact_path(reference, project_root=None, result_dir=None):
    """Resolve stored artifact path safely across repo and isolated demo dirs."""
    if not reference:
        return None
    ref_path = Path(reference)
    if ref_path.is_file():
        return ref_path
    root = Path(project_root) if project_root is not None else state_manager.PROJECT_ROOT
    if not ref_path.is_absolute():
        candidate = root / ref_path
        if candidate.is_file():
            return candidate
    if result_dir is not None:
        candidate = Path(result_dir) / ref_path.name
        if candidate.is_file():
            return candidate
    if ref_path.is_absolute():
        return ref_path
    return root / ref_path


def _manifest_payload(workflow, agent_digests, report_digest):
    return {
        "schema_version": INTEGRITY_SCHEMA_VERSION,
        "workflow_id": workflow.get("workflow_id"),
        "status": workflow.get("status"),
        "execution_mode": workflow.get("execution_mode", "sequential"),
        "agents": dict(sorted(agent_digests.items())),
        "final_report": report_digest,
    }


def build_integrity_manifest(workflow, project_root=None, result_dir=None):
    """Build a canonical 3-layer SHA-256 manifest for a workflow."""
    agent_digests = {}
    for agent_id in sorted(workflow.get("agents", {})):
        agent_state = workflow["agents"][agent_id]
        result_ref = agent_state.get("result_file")
        if not result_ref:
            continue
        artifact_path = _resolve_artifact_path(result_ref, project_root, result_dir)
        if artifact_path is not None and artifact_path.is_file():
            digest, size = sha256_file(artifact_path)
            agent_digests[agent_id] = {
                "file": Path(result_ref).as_posix(),
                "task_id": agent_state.get("task_id"),
                "sha256": digest,
                "size_bytes": size,
            }

    report_digest = None
    final_report = workflow.get("final_report")
    if final_report:
        report_path = _resolve_artifact_path(final_report, project_root, result_dir)
        if report_path is not None and report_path.is_file():
            digest, size = sha256_file(report_path)
            report_digest = {
                "file": Path(final_report).as_posix(),
                "sha256": digest,
                "size_bytes": size,
            }

    canonical = _manifest_payload(workflow, agent_digests, report_digest)
    manifest_hash = sha256_bytes(_canonical_json(canonical).encode("utf-8"))
    return {
        "schema_version": INTEGRITY_SCHEMA_VERSION,
        "algorithm": "SHA-256",
        "sealed_at": _utc_now(),
        "manifest_sha256": manifest_hash,
        "agents": agent_digests,
        "final_report": report_digest,
    }


def seal_workflow_integrity(workflow_id, project_root=None, result_dir=None):
    """Compute and persist the SHA-256 integrity manifest inside workflow state."""
    workflow = state_manager.load_workflow(workflow_id)
    manifest = build_integrity_manifest(
        workflow,
        project_root=project_root,
        result_dir=result_dir,
    )
    workflow["integrity"] = manifest
    workflow["updated_at"] = state_manager.get_timestamp()
    state_manager.save_workflow(workflow)
    return manifest


def _load_workflow_from_dir(workflow_id, workflow_dir=None):
    if not isinstance(workflow_id, str) or not state_manager.WORKFLOW_ID_PATTERN.fullmatch(workflow_id):
        raise ValueError("Invalid workflow ID.")
    target_dir = Path(workflow_dir) if workflow_dir is not None else state_manager.WORKFLOW_DIR
    workflow_path = target_dir / f"{workflow_id}.json"
    if not workflow_path.is_file():
        raise FileNotFoundError(f"Workflow not found: {workflow_id}")
    with workflow_path.open("r", encoding="utf-8") as stream:
        workflow = json.load(stream)
    return workflow, workflow_path


def verify_workflow(workflow_id, workflow_dir=None, project_root=None, result_dir=None):
    """Verify Layer 1 (state manifest), Layer 2 (agent results), and Layer 3 (final report)."""
    if project_root is None and workflow_dir is not None:
        wf_dir_path = Path(workflow_dir).resolve()
        if wf_dir_path.name == "workflows" and wf_dir_path.parent.name == "state":
            project_root = wf_dir_path.parent.parent
    if result_dir is None and project_root is not None:
        candidate_results = Path(project_root) / "results"
        if candidate_results.is_dir():
            result_dir = candidate_results

    try:
        workflow, workflow_path = _load_workflow_from_dir(workflow_id, workflow_dir)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return {
            "workflow_id": workflow_id,
            "status": "INCOMPLETE",
            "sealed": False,
            "verified_at": _utc_now(),
            "layers": {
                "state_manifest": {"status": "FAIL", "issues": [str(exc)], "expected_sha256": None, "actual_sha256": None},
                "agent_results": {"status": "SKIPPED", "issues": [], "agents": {}},
                "final_report": {"status": "SKIPPED", "issues": [], "expected_sha256": None, "actual_sha256": None},
            },
        }

    stored_integrity = workflow.get("integrity")
    sealed = isinstance(stored_integrity, dict) and bool(stored_integrity.get("manifest_sha256"))

    state_issues = []
    required_keys = {"schema_version", "workflow_id", "status", "agents"}
    missing_keys = sorted(required_keys - set(workflow.keys()))
    if missing_keys:
        state_issues.append(f"Missing required workflow keys: {', '.join(missing_keys)}")
    if workflow.get("workflow_id") != workflow_id:
        state_issues.append(
            f"Workflow ID mismatch: filename={workflow_id}, body={workflow.get('workflow_id')}"
        )

    expected_manifest_hash = stored_integrity.get("manifest_sha256") if sealed else None
    actual_manifest_hash = None
    manifest_tampered = False

    if sealed:
        recomputed_canonical = _manifest_payload(
            workflow,
            stored_integrity.get("agents", {}),
            stored_integrity.get("final_report"),
        )
        actual_manifest_hash = sha256_bytes(_canonical_json(recomputed_canonical).encode("utf-8"))
        if actual_manifest_hash != expected_manifest_hash:
            manifest_tampered = True
            state_issues.append(
                "Manifest SHA-256 mismatch: workflow state or integrity block was modified after sealing."
            )

    layer1_status = "FAIL" if manifest_tampered else ("INCOMPLETE" if state_issues else ("PASS" if sealed else "LEGACY"))

    # Layer 2: Agent result files + JSON schema + SHA-256
    agent_issues = []
    agent_checks = {}
    agent_tampered = False
    agent_incomplete = False
    sealed_agents = stored_integrity.get("agents", {}) if sealed else {}

    for agent_id, agent_state in workflow.get("agents", {}).items():
        result_ref = agent_state.get("result_file")
        expected_entry = sealed_agents.get(agent_id)
        if not result_ref and expected_entry is None:
            agent_checks[agent_id] = {
                "status": "SKIPPED",
                "file": None,
                "expected_sha256": None,
                "actual_sha256": None,
                "issues": [],
            }
            continue

        item_issues = []
        item_tampered = False
        actual_sha = None
        expected_sha = expected_entry.get("sha256") if isinstance(expected_entry, dict) else None
        artifact_path = _resolve_artifact_path(result_ref, project_root, result_dir)

        if artifact_path is None or not artifact_path.is_file():
            item_issues.append(f"Result file missing: {result_ref or '(unset)'}")
            agent_incomplete = True
        else:
            actual_sha, _ = sha256_file(artifact_path)
            if expected_sha is not None and actual_sha != expected_sha:
                item_tampered = True
                agent_tampered = True
                item_issues.append(
                    f"SHA-256 mismatch for {agent_id} result file."
                )
            try:
                parsed = json.loads(artifact_path.read_text(encoding="utf-8"))
                if not isinstance(parsed, dict):
                    item_issues.append("Result JSON root must be an object.")
                    agent_incomplete = True
                else:
                    valid, schema_errors = validate_result(parsed)
                    if not valid:
                        item_issues.append("Schema invalid: " + "; ".join(schema_errors[:3]))
                        agent_incomplete = True
                    if agent_state.get("task_id") and parsed.get("task_id") != agent_state.get("task_id"):
                        item_issues.append("Result task_id does not match workflow state.")
                        agent_incomplete = True
                    if parsed.get("agent") != agent_id:
                        item_issues.append("Result agent does not match workflow agent key.")
                        agent_incomplete = True
            except (OSError, json.JSONDecodeError) as exc:
                item_issues.append(f"Cannot parse result JSON: {exc}")
                agent_incomplete = True

        if item_tampered:
            item_status = "TAMPERED"
        elif item_issues:
            item_status = "INCOMPLETE"
        elif expected_sha is not None:
            item_status = "PASS"
        else:
            item_status = "LEGACY"

        agent_checks[agent_id] = {
            "status": item_status,
            "file": Path(result_ref).as_posix() if result_ref else None,
            "expected_sha256": expected_sha,
            "actual_sha256": actual_sha,
            "issues": item_issues,
        }
        agent_issues.extend(f"{agent_id}: {msg}" for msg in item_issues)

    if agent_tampered:
        layer2_status = "FAIL"
    elif agent_incomplete:
        layer2_status = "INCOMPLETE"
    elif sealed:
        layer2_status = "PASS"
    else:
        layer2_status = "LEGACY"

    # Layer 3: Final synthesized report
    report_issues = []
    report_tampered = False
    report_incomplete = False
    final_report = workflow.get("final_report")
    sealed_report = stored_integrity.get("final_report") if sealed else None
    expected_report_sha = sealed_report.get("sha256") if isinstance(sealed_report, dict) else None
    actual_report_sha = None

    if not final_report and not sealed_report:
        layer3_status = "SKIPPED"
    else:
        report_path = _resolve_artifact_path(final_report, project_root, result_dir)
        if report_path is None or not report_path.is_file():
            report_issues.append(f"Final report missing: {final_report or '(unset)'}")
            report_incomplete = True
        else:
            actual_report_sha, _ = sha256_file(report_path)
            if expected_report_sha is not None and actual_report_sha != expected_report_sha:
                report_tampered = True
                report_issues.append("SHA-256 mismatch for final report Markdown file.")
            try:
                content = report_path.read_text(encoding="utf-8")
                if not content.strip():
                    report_issues.append("Final report is empty.")
                    report_incomplete = True
            except UnicodeDecodeError as exc:
                report_issues.append(f"Final report is not valid UTF-8: {exc}")
                report_incomplete = True

        if report_tampered:
            layer3_status = "FAIL"
        elif report_incomplete:
            layer3_status = "INCOMPLETE"
        elif expected_report_sha is not None:
            layer3_status = "PASS"
        else:
            layer3_status = "LEGACY"

    if manifest_tampered or agent_tampered or report_tampered:
        overall = "TAMPERED"
    elif state_issues or agent_incomplete or report_incomplete:
        overall = "INCOMPLETE"
    elif sealed:
        overall = "VERIFIED"
    else:
        overall = "LEGACY_VALID"

    return {
        "workflow_id": workflow_id,
        "status": overall,
        "sealed": sealed,
        "algorithm": "SHA-256",
        "sealed_at": stored_integrity.get("sealed_at") if sealed else None,
        "verified_at": _utc_now(),
        "layers": {
            "state_manifest": {
                "status": layer1_status,
                "expected_sha256": expected_manifest_hash,
                "actual_sha256": actual_manifest_hash,
                "issues": state_issues,
            },
            "agent_results": {
                "status": layer2_status,
                "issues": agent_issues,
                "agents": agent_checks,
            },
            "final_report": {
                "status": layer3_status,
                "file": Path(final_report).as_posix() if final_report else None,
                "expected_sha256": expected_report_sha,
                "actual_sha256": actual_report_sha,
                "issues": report_issues,
            },
        },
    }


def list_workflow_files(workflow_dir=None):
    target_dir = Path(workflow_dir) if workflow_dir is not None else state_manager.WORKFLOW_DIR
    if not target_dir.is_dir():
        return []
    return sorted(target_dir.glob("WF-*.json"), reverse=True)


def verify_all_workflows(workflow_dir=None, project_root=None, result_dir=None):
    """Run 3-layer SHA-256 verification across every stored workflow."""
    files = list_workflow_files(workflow_dir)
    results = [
        verify_workflow(
            path.stem,
            workflow_dir=workflow_dir,
            project_root=project_root,
            result_dir=result_dir,
        )
        for path in files
    ]
    counts = {
        "VERIFIED": 0,
        "LEGACY_VALID": 0,
        "TAMPERED": 0,
        "INCOMPLETE": 0,
    }
    for item in results:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return {
        "total": len(results),
        "counts": counts,
        "ok": counts["TAMPERED"] == 0 and counts["INCOMPLETE"] == 0,
        "workflows": results,
    }
