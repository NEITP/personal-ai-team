
from pathlib import Path
from datetime import datetime
from contextlib import contextmanager
import json
import uuid
import threading
from functools import wraps
import os
import time
import re

try:
    from .configuration import load_configuration
except ImportError:
    from configuration import load_configuration


# ==========================================
# CONFIGURATION
# ==========================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MAX_AGENTS_PER_WORKFLOW = load_configuration()["max_agents"]

STATE_DIR = PROJECT_ROOT / "state"
WORKFLOW_DIR = STATE_DIR / "workflows"

WORKFLOW_STATUSES = {
    "PENDING",
    "RUNNING",
    "SUCCESS",
    "PARTIAL",
    "FAILED",
    "INTERRUPTED",
}

AGENT_STATUSES = {
    "PENDING",
    "RUNNING",
    "SUCCESS",
    "PARTIAL",
    "FAILED",
    "SKIPPED",
}

_STATE_LOCK = threading.RLock()
_LOCK_LOCAL = threading.local()


class WorkflowBusyError(RuntimeError):
    """Raised when another process currently owns a workflow lease."""


@contextmanager
def _file_lock(lock_path, timeout=30):
    """Cross-process advisory file lock for Windows and POSIX."""
    lock_path = Path(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    stream = lock_path.open("a+b")
    locked = False
    deadline = time.monotonic() + timeout
    try:
        if os.name == "nt":
            import msvcrt

            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b"0")
                stream.flush()
            while not locked:
                stream.seek(0)
                try:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    locked = True
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(
                            f"Timed out waiting for workflow lock: {lock_path}"
                        )
                    time.sleep(0.05)
        else:
            import fcntl

            while not locked:
                try:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(
                            f"Timed out waiting for workflow lock: {lock_path}"
                        )
                    time.sleep(0.05)
        yield
    finally:
        if locked:
            if os.name == "nt":
                import msvcrt
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        stream.close()


def _synchronized(function):
    """Serialize workflow read-modify-write operations across worker threads."""
    @wraps(function)
    def wrapper(*args, **kwargs):
        with _STATE_LOCK:
            depth = getattr(_LOCK_LOCAL, "state_depth", 0)
            if depth:
                _LOCK_LOCAL.state_depth = depth + 1
                try:
                    return function(*args, **kwargs)
                finally:
                    _LOCK_LOCAL.state_depth -= 1

            lock_path = WORKFLOW_DIR.parent / ".workflow-state.lock"
            with _file_lock(lock_path):
                _LOCK_LOCAL.state_depth = 1
                try:
                    return function(*args, **kwargs)
                finally:
                    _LOCK_LOCAL.state_depth = 0
    return wrapper


@contextmanager
def workflow_lease(workflow_id, timeout=0):
    """Claim a workflow for a single runner/resumer process."""
    get_workflow_path(workflow_id)  # validate before deriving a lock path
    lock_path = WORKFLOW_DIR / f".{workflow_id}.lease.lock"
    try:
        with _file_lock(lock_path, timeout=timeout):
            yield
    except TimeoutError as exc:
        raise WorkflowBusyError(
            f"Workflow {workflow_id} is already being run or resumed."
        ) from exc


# ==========================================
# HELPERS
# ==========================================

def get_timestamp():
    return datetime.now().astimezone().isoformat()


_WF_SEQ = 0


def generate_workflow_id():
    global _WF_SEQ
    with _STATE_LOCK:
        _WF_SEQ = (_WF_SEQ + 1) % 1000
        seq = _WF_SEQ
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    return f"WF-{timestamp}{seq:03d}"


WORKFLOW_ID_PATTERN = re.compile(r"^WF-[A-Za-z0-9_-]+$")


def reload_configuration():
    """Reload max-agents policy from config without breaking monkeypatches."""
    global MAX_AGENTS_PER_WORKFLOW
    configuration = load_configuration()
    MAX_AGENTS_PER_WORKFLOW = configuration["max_agents"]
    return configuration


def _write_text_atomic(target_path, content):
    """Write UTF-8 text atomically using a unique same-directory temp file."""
    target_path = Path(target_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = (
        target_path.parent
        / f".{target_path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    )
    try:
        with temp_path.open("w", encoding="utf-8") as file:
            file.write(content)
        temp_path.replace(target_path)
    except Exception:
        try:
            if temp_path.exists():
                temp_path.unlink()
        except OSError:
            pass
        raise
    return target_path


def get_workflow_path(workflow_id):
    if not isinstance(workflow_id, str) or not WORKFLOW_ID_PATTERN.fullmatch(workflow_id):
        raise ValueError("Invalid workflow ID.")

    return WORKFLOW_DIR / f"{workflow_id}.json"


@_synchronized
def save_workflow(workflow):
    """Save workflow state atomically."""

    WORKFLOW_DIR.mkdir(parents=True, exist_ok=True)

    workflow_id = workflow["workflow_id"]
    workflow_path = get_workflow_path(workflow_id)

    payload = json.dumps(
        workflow,
        ensure_ascii=False,
        indent=2,
    )
    return _write_text_atomic(workflow_path, payload)


# ==========================================
# WORKFLOW CREATION
# ==========================================

@_synchronized
def create_workflow(original_task, agents, execution_mode="sequential"):
    """Create a new workflow and initialize agent states."""

    if not isinstance(original_task, str) or not original_task.strip():
        raise ValueError("Task cannot be empty.")

    if not agents:
        raise ValueError("At least one agent is required.")

    if len(agents) > MAX_AGENTS_PER_WORKFLOW:
        raise ValueError(
            "Workflow exceeds configured max_agents_per_task "
            f"({MAX_AGENTS_PER_WORKFLOW})."
        )

    if len(set(agents)) != len(agents):
        raise ValueError("Duplicate agents are not allowed.")

    if execution_mode not in {"sequential", "parallel"}:
        raise ValueError("Execution mode must be sequential or parallel.")

    for agent in agents:
        if not isinstance(agent, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", agent):
            raise ValueError(f"Invalid agent ID: {agent!r}")

    now = get_timestamp()
    workflow_id = generate_workflow_id()

    workflow = {
        "schema_version": "1.0",
        "workflow_id": workflow_id,
        "task": original_task.strip(),
        "execution_mode": execution_mode,
        "status": "PENDING",
        "created_at": now,
        "updated_at": now,
        "agents": {
            agent: {
                "status": "PENDING",
                "task_id": None,
                "result_file": None,
                "started_at": None,
                "completed_at": None,
                "error": None,
                "metrics": {
                    "attempts": 0,
                    "duration_seconds": None,
                    "total_duration_seconds": 0.0,
                    "usage": None,
                    "cost_usd": None,
                },
            }
            for agent in agents
        },
        "synthesis": {
            "duration_seconds": None,
            "usage": None,
            "cost_usd": None,
        },
        "final_report": None,
        "error": None,
    }

    save_workflow(workflow)

    return workflow


# ==========================================
# WORKFLOW RETRIEVAL
# ==========================================

def load_workflow(workflow_id):
    """Load a workflow from persistent storage."""

    workflow_path = get_workflow_path(workflow_id)

    if not workflow_path.is_file():
        raise FileNotFoundError(
            f"Workflow not found: {workflow_id}"
        )

    with workflow_path.open("r", encoding="utf-8") as file:
        workflow = json.load(file)

    if workflow.get("workflow_id") != workflow_id:
        raise ValueError("Workflow ID mismatch.")

    return workflow


def list_workflows():
    """Return all stored workflows."""

    if not WORKFLOW_DIR.exists():
        return []

    workflows = []

    for workflow_path in sorted(
        WORKFLOW_DIR.glob("WF-*.json"),
        reverse=True,
    ):
        try:
            with workflow_path.open("r", encoding="utf-8") as file:
                workflows.append(json.load(file))
        except (OSError, json.JSONDecodeError):
            continue

    return workflows


# ==========================================
# WORKFLOW STATUS
# ==========================================

@_synchronized
def update_workflow_status(workflow_id, status, error=None):
    """Update the overall workflow status."""

    if status not in WORKFLOW_STATUSES:
        raise ValueError(f"Invalid workflow status: {status}")

    workflow = load_workflow(workflow_id)

    workflow["status"] = status
    workflow["updated_at"] = get_timestamp()
    workflow["error"] = error

    save_workflow(workflow)

    return workflow


# ==========================================
# AGENT STATUS
# ==========================================

@_synchronized
def update_agent_status(
    workflow_id,
    agent,
    status,
    task_id=None,
    result_file=None,
    error=None,
):
    """Update one agent's execution state."""

    if status not in AGENT_STATUSES:
        raise ValueError(f"Invalid agent status: {status}")

    workflow = load_workflow(workflow_id)

    if agent not in workflow["agents"]:
        raise ValueError(
            f"Agent is not registered in workflow: {agent}"
        )

    agent_state = workflow["agents"][agent]
    now = get_timestamp()

    metrics = agent_state.setdefault("metrics", {})
    metrics.setdefault("attempts", 0)
    metrics.setdefault("duration_seconds", None)
    metrics.setdefault("total_duration_seconds", 0.0)
    metrics.setdefault("usage", None)
    metrics.setdefault("cost_usd", None)

    if (
        status == "RUNNING"
        and task_id is not None
        and task_id != agent_state.get("task_id")
    ):
        metrics["attempts"] += 1

    agent_state["status"] = status

    if task_id is not None:
        agent_state["task_id"] = task_id

    if result_file is not None:
        agent_state["result_file"] = str(result_file)

    if status == "RUNNING":
        agent_state["started_at"] = now
        agent_state["completed_at"] = None

    if status in {"SUCCESS", "PARTIAL", "FAILED", "SKIPPED"}:
        agent_state["completed_at"] = now

    agent_state["error"] = error

    workflow["updated_at"] = now

    save_workflow(workflow)

    return workflow


@_synchronized
def record_agent_metrics(
    workflow_id,
    agent,
    duration_seconds,
    usage=None,
    cost_usd=None,
):
    """Record timing and provider usage when the adapter exposes it."""
    workflow = load_workflow(workflow_id)
    if agent not in workflow["agents"]:
        raise ValueError(f"Agent is not registered in workflow: {agent}")

    agent_state = workflow["agents"][agent]
    metrics = agent_state.setdefault("metrics", {})
    metrics.setdefault("attempts", 0)
    metrics.setdefault("total_duration_seconds", 0.0)
    metrics["duration_seconds"] = round(float(duration_seconds), 3)
    metrics["total_duration_seconds"] = round(
        metrics["total_duration_seconds"] + float(duration_seconds),
        3,
    )
    metrics["usage"] = usage
    metrics["cost_usd"] = cost_usd

    workflow["updated_at"] = get_timestamp()
    save_workflow(workflow)
    return workflow


@_synchronized
def record_synthesis_metrics(
    workflow_id,
    duration_seconds,
    usage=None,
    cost_usd=None,
):
    """Record timing and provider usage for final report synthesis."""
    workflow = load_workflow(workflow_id)
    metrics = workflow.setdefault("synthesis", {})
    metrics["duration_seconds"] = round(float(duration_seconds), 3)
    metrics["usage"] = usage
    metrics["cost_usd"] = cost_usd
    workflow["updated_at"] = get_timestamp()
    save_workflow(workflow)
    return workflow


# ==========================================
# FINAL REPORT
# ==========================================

@_synchronized
def set_final_report(workflow_id, report_file):
    """Register the final report generated by the synthesizer."""

    workflow = load_workflow(workflow_id)

    report_path = Path(report_file)

    if not report_path.is_absolute():
        report_path = PROJECT_ROOT / report_path

    if not report_path.is_file():
        raise FileNotFoundError(
            f"Final report does not exist: {report_path}"
        )

    workflow["final_report"] = str(
        report_path.relative_to(PROJECT_ROOT)
    )

    workflow["updated_at"] = get_timestamp()

    save_workflow(workflow)

    return workflow


@_synchronized
def clear_final_report(workflow_id):
    """Clear the registered final report from a workflow."""

    workflow = load_workflow(workflow_id)

    workflow["final_report"] = None
    workflow["updated_at"] = get_timestamp()

    save_workflow(workflow)

    return workflow


# ==========================================
# RECOVERY
# ==========================================

def get_incomplete_workflows():
    """Find workflows that may need recovery."""

    terminal_statuses = {
        "SUCCESS",
        "FAILED",
    }

    return [
        workflow
        for workflow in list_workflows()
        if workflow.get("status") not in terminal_statuses
    ]


# ==========================================
# TEST
# ==========================================

if __name__ == "__main__":

    print("=" * 50)
    print("PERSONAL AI TEAM - STATE MANAGER TEST")
    print("=" * 50)

    workflow = create_workflow(
        original_task="Test workflow state management.",
        agents=["codex", "antigravity"],
    )

    workflow_id = workflow["workflow_id"]

    print("\nWORKFLOW CREATED")
    print("Workflow ID:", workflow_id)
    print("Status:", workflow["status"])

    update_workflow_status(
        workflow_id,
        "RUNNING",
    )

    update_agent_status(
        workflow_id,
        "codex",
        "RUNNING",
        task_id="TASK-TEST-001",
    )

    update_agent_status(
        workflow_id,
        "codex",
        "SUCCESS",
        task_id="TASK-TEST-001",
        result_file="results/TASK-TEST-001_codex.json",
    )

    loaded_workflow = load_workflow(workflow_id)

    print("\nWORKFLOW RELOADED")
    print(
        json.dumps(
            loaded_workflow,
            ensure_ascii=False,
            indent=2,
        )
    )

    print("\nINCOMPLETE WORKFLOWS")
    print(len(get_incomplete_workflows()))

    print("\nSTATE MANAGER TEST: SUCCESS")
    print("State directory:", WORKFLOW_DIR)
