# Kiến trúc Hệ thống — Personal AI Team

Personal AI Team là bộ điều phối đa tác tử (multi-agent orchestrator) chạy cục bộ, tối giản phụ thuộc (chỉ Python stdlib + `PyYAML` + `jsonschema`), hỗ trợ Windows, Linux và macOS trên Python 3.10–3.12.

## 1. Kiến trúc tổng thể

```mermaid
flowchart TD
    User["Người dùng / CI / Hội đồng"] --> CLI["orchestrator/cli.py<br/>(run, resume, status, stats, verify, export, demo, dashboard)"]
    CLI --> Main["orchestrator/main.py<br/>(Điều phối workflow & context loader)"]
    Main --> Config["orchestrator/configuration.py<br/>(config/*.yaml)"]
    Main --> Validator["orchestrator/validator.py<br/>(JSON Schema Draft 2020-12 + cache)"]
    Main --> Adapters["orchestrator/agent_adapters.py<br/>(command, codex, antigravity, ollama)"]
    Main --> Demo["orchestrator/demo_runner.py<br/>(Built-in mock adapter cô lập)"]
    Main --> State["orchestrator/state_manager.py<br/>(Advisory locks & atomic writes)"]
    Main --> Recovery["orchestrator/recovery_manager.py<br/>(Orphan reconciliation & resume)"]
    Main --> Integrity["orchestrator/integrity.py<br/>(3-layer SHA-256 sealing & verify)"]
    State --> Store[("state/workflows/WF-*.json")]
    Main --> Artifacts[("results/*.json & FINAL-WORKFLOW-*.md")]
    Integrity --> Store
    Integrity --> Artifacts
    Analytics["orchestrator/analytics.py"] --> Store
    Analytics --> Integrity
    Dashboard["orchestrator/dashboard.py<br/>(Loopback ThreadingHTTPServer)"] --> Analytics
    Dashboard --> Integrity
    Dashboard --> UI["orchestrator/static/<br/>(index.html, style.css, app.js)"]
    Dashboard --> OpenAPI["orchestrator/openapi_spec.py<br/>(/api/openapi.json)"]
```

## 2. Thực thi tuần tự / song song và khóa đồng thời

```mermaid
sequenceDiagram
    participant CLI as CLI / Runner
    participant SM as state_manager
    participant FS as OS File Lock
    participant A1 as Agent 1
    participant A2 as Agent 2
    participant IG as integrity.py

    CLI->>SM: create_workflow()
    SM->>FS: acquire .workflow-state.lock
    SM->>FS: atomic temp write + replace WF-*.json
    SM->>FS: release lock
    CLI->>FS: acquire .WF-*.lease.lock (workflow_lease)
    alt Sequential Mode
        CLI->>A1: run_agent(task)
        A1-->>CLI: validated JSON result
        CLI->>A2: run_agent(task + handoff A1)
        A2-->>CLI: validated JSON result
    else Parallel Mode
        par Worker Thread 1
            CLI->>A1: run_agent(original task)
        and Worker Thread 2
            CLI->>A2: run_agent(original task)
        end
        A1-->>CLI: validated JSON result
        A2-->>CLI: validated JSON result
    end
    CLI->>IG: seal_workflow_integrity(WF-*)
    IG->>SM: persist SHA-256 manifest atomically
    CLI->>FS: release workflow_lease
```

## 3. Máy trạng thái phục hồi sự cố (Crash Recovery)

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> RUNNING: claim workflow_lease & start_task
    RUNNING --> SUCCESS: tất cả agent SUCCESS (+ synthesis)
    RUNNING --> PARTIAL: một số agent SUCCESS hoặc synthesis lỗi
    RUNNING --> FAILED: không agent nào thành công
    RUNNING --> INTERRUPTED: process crash / mất nguồn
    INTERRUPTED --> RUNNING: resume với orphan reconciliation
    PARTIAL --> RUNNING: resume (giữ kết quả hợp lệ)
    SUCCESS --> [*]
    FAILED --> [*]
```

- Khi khôi phục, `recovery_manager.py` kiểm định lại file kết quả trên đĩa bằng `validator.py` (khớp `schema_version`, `task_id`, `agent`).
- Tệp mồ côi (`orphan`) chỉ được tái sử dụng khi khớp đầy đủ định danh và schema; kết quả lỗi hoặc thiếu bị đánh dấu `RETRY`.
- Khóa tiến trình `workflow_lease` ngăn hai tiến trình CLI cùng resume một workflow.

## 4. Ranh giới bảo mật & lọc ngữ cảnh

```mermaid
flowchart LR
    Prompt["Prompt người dùng"] --> Extract["extract_file_references()"]
    Extract --> Confinement{"is_relative_to(PROJECT_ROOT)?"}
    Confinement -- No --> Block1["BLOCKED: path traversal"]
    Confinement -- Yes --> PathCheck{"Khớp pattern/dir nhạy cảm?<br/>(.git, .aws, .ssh, secrets, .env, *.key)"}
    PathCheck -- Yes --> Block2["BLOCKED SENSITIVE FILE"]
    PathCheck -- No --> SizeCheck{"<= max_file_size?"}
    SizeCheck -- No --> Block3["TOO LARGE"]
    SizeCheck -- Yes --> SecretScan{"Khớp token/private key?<br/>(sk-, ghp_, github_pat_, AKIA, AIza, xox*, Bearer, PEM/PGP)"}
    SecretScan -- Yes --> Block4["BLOCKED SENSITIVE CONTENT"]
    SecretScan -- No --> Inject["Đưa vào prompt dưới dạng<br/>dữ liệu không tin cậy"]
```

- **Dashboard HTTP:** Chỉ bind loopback (`127.0.0.1`, `localhost`, `::1`), chỉ chấp nhận `GET`/`HEAD` (`405` với mọi method ghi), gắn `CSP`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` cho `/api/*`.
- **Frontend UI:** 100% offline, không CDN, không `.innerHTML` / `.insertAdjacentHTML` / `eval()`.

## 5. Xác minh toàn vẹn SHA-256 3 lớp

```mermaid
flowchart TD
    Verify["verify_workflow(WF-*)"] --> L1["Lớp 1: State Manifest<br/>Đối chiếu khóa bắt buộc, WF ID,<br/>canonical manifest_sha256"]
    Verify --> L2["Lớp 2: Agent Results<br/>Kiểm tra tồn tại file, JSON Schema,<br/>task_id/agent và SHA-256 từng file"]
    Verify --> L3["Lớp 3: Final Report<br/>Kiểm tra file Markdown UTF-8 khác rỗng<br/>và SHA-256 sau khi seal"]
    L1 --> Merge{"Tổng hợp trạng thái"}
    L2 --> Merge
    L3 --> Merge
    Merge -- "Có sai lệch hash" --> T["TAMPERED (exit 1)"]
    Merge -- "Thiếu file / lỗi schema" --> I["INCOMPLETE (exit 1)"]
    Merge -- "Không có seal cũ, dữ liệu hợp lệ" --> LV["LEGACY_VALID (exit 0)"]
    Merge -- "Đủ 3 lớp khớp SHA-256" --> V["VERIFIED (exit 0)"]
```

## Bản đồ module chính

| Module | Vai trò |
| :--- | :--- |
| `orchestrator/configuration.py` | Đọc và kiểm tra `config/*.yaml` |
| `orchestrator/agent_adapters.py` | Adapter an toàn không qua shell (`command`, `codex`, `antigravity`, `ollama`) |
| `orchestrator/validator.py` | Kiểm định JSON Schema Draft 2020-12 có cache theo `mtime`/`size` |
| `orchestrator/state_manager.py` | Lock chéo tiến trình (`msvcrt`/`fcntl`) và ghi nguyên tử bằng file tạm duy nhất |
| `orchestrator/recovery_manager.py` | Dựng kế hoạch resume và tái sử dụng kết quả hợp lệ |
| `orchestrator/integrity.py` | Đóng dấu và xác minh toàn vẹn SHA-256 3 lớp |
| `orchestrator/analytics.py` | Thống kê KPI, p50/p95, retry, chi phí và export Markdown/JSON |
| `orchestrator/demo_runner.py` | Mock adapter cô lập và kịch bản demo kèm tamper detection |
| `orchestrator/dashboard.py` | Web Dashboard read-only thuần stdlib trên loopback |
| `orchestrator/openapi_spec.py` | Sinh đặc tả OpenAPI 3.1.0 đồng bộ với API thực tế |
