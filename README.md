# Personal AI Team

Personal AI Team là bộ khung local để điều phối các AI CLI mà chính người dùng lựa chọn. Repo không bật sẵn Codex, Antigravity, Ollama hay route nào. Người dùng khai báo CLI trong YAML, đặt ID tùy ý, rồi chạy agent riêng lẻ hoặc phối hợp qua route — kèm kiểm định toàn vẹn SHA-256 3 lớp, thống kê hiệu năng, demo cô lập không phụ thuộc API ngoài và Web Dashboard read-only thuần Python stdlib.

## Cài đặt

Yêu cầu Python 3.10 trở lên.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## Chạy nhanh không cần cài AI CLI ngoài

Khởi chạy ngay Web Dashboard với dữ liệu demo thực thi qua pipeline thật (bao gồm 1 kịch bản giả mạo artifact để minh họa phát hiện SHA-256):

```powershell
python -m orchestrator.main dashboard --demo --host 127.0.0.1 --port 8765
```

Hoặc chạy nhanh bộ demo từ CLI:

```powershell
python -m orchestrator.main demo --include-tamper-demo
```

## Bảng lệnh CLI

| Lệnh | Mô tả |
| :--- | :--- |
| `python -m orchestrator.main` | Mở menu tương tác nhiều dòng |
| `config-check [--json]` | Kiểm tra hợp lệ `config/*.yaml` và JSON schemas |
| `doctor [--json]` | Kiểm tra CLI và phiên bản các agent đã bật |
| `run "<task>" [--route X \| --agent Y] [--parallel \| --sequential]` | Tạo và chạy workflow đa tác tử |
| `status [workflow_id] [--limit N] [--show-task] [--json]` | Xem trạng thái workflow (mặc định ẩn nội dung task) |
| `stats [--json]` | Tổng hợp KPI, độ trễ p50/p95, số lần retry và chi phí |
| `verify [workflow_id] [--json]` | Xác minh toàn vẹn SHA-256 3 lớp (exit `1` nếu có `TAMPERED`/`INCOMPLETE`) |
| `export <workflow_id> [--format markdown\|json] [--output file]` | Xuất báo cáo kiểm toán workflow |
| `resume [workflow_id]` | Phục hồi workflow bị gián đoạn (tái sử dụng kết quả hợp lệ) |
| `prune [--older-than-days N] [--apply]` | Xem trước hoặc dọn dữ liệu workflow cũ đã hoàn tất |
| `demo [--output-dir dir] [--include-tamper-demo] [--json]` | Chạy suite demo cô lập bằng built-in mock adapter |
| `dashboard [--host 127.0.0.1] [--port 8765] [--demo]` | Mở Web Dashboard read-only trên loopback |

## Thêm agent và route

Mở `config/agents.yaml` và khai báo ID, tên hiển thị cùng CLI (tham khảo [config/agents.example.yaml](config/agents.example.yaml)):

```yaml
version: 1
agents:
  assistant:
    name: My Assistant
    enabled: true
    adapter: command
    command: my-ai-cli
    args: ["--prompt", "{prompt}"]
    prompt_mode: argument
    version_args: ["--version"]

settings:
  require_human_approval: true
  auto_commit: false
  auto_merge: false
```

- Các phần tử trong `args` là danh sách đối số riêng biệt; chương trình không chạy qua shell.
- Hỗ trợ placeholder `{prompt}`, `{agent}` và `{project_root}`, hoặc `prompt_mode: stdin`.
- Các adapter `codex`, `antigravity`, `ollama` vẫn sẵn sàng khi khai báo rõ trong YAML.
- Route đa tác tử cấu hình tại `config/routing.yaml` (xem [config/routing.example.yaml](config/routing.example.yaml)).

## Xác minh toàn vẹn SHA-256 3 lớp

Mỗi workflow khi hoàn tất được đóng dấu manifest SHA-256 trong `state/workflows/WF-*.json` và có thể kiểm tra lại bất cứ lúc nào bằng `verify`:

1. **Lớp 1 — State Manifest:** Kiểm tra cấu trúc bắt buộc, khớp `workflow_id` và `manifest_sha256`.
2. **Lớp 2 — Agent Results:** Kiểm tra từng file JSON kết quả agent theo JSON Schema, `task_id`, `agent` và SHA-256.
3. **Lớp 3 — Final Report:** Kiểm tra file Markdown tổng hợp khác rỗng UTF-8 và SHA-256.

Workflow cũ chưa có seal trả về `LEGACY_VALID`; workflow bị chỉnh sửa trả về `TAMPERED` và exit code `1`.

## An toàn và bảo mật

- **Chặn rò rỉ ngữ cảnh:** `read_task_files` ràng buộc trong `PROJECT_ROOT`, chặn theo tên file và thư mục nhạy cảm (`.git`, `.aws`, `.ssh`, `secrets`, `.env`, `*.key`, ...), đồng thời quét các mẫu private key và token phổ biến (`sk-`, `ghp_`, `github_pat_`, `AKIA`, `AIza`, `xox*`, `Bearer`).
- **Logging mặc định khử dữ liệu nhạy cảm:** `config/policies.yaml` giữ `include_prompt`, `include_raw_output`, `include_diagnostics`, `include_structured_result` ở mức `false`.
- **Dashboard loopback read-only:** Chỉ bind `127.0.0.1` / `localhost` / `::1`, chỉ cho phép `GET`/`HEAD` (`405` cho phương thức ghi), gắn đầy đủ `CSP`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, không CDN và không `innerHTML`.
- **Lưu trữ an toàn:** File lock chéo tiến trình (`msvcrt`/`fcntl`) và ghi nguyên tử bằng file tạm duy nhất PID+UUID.

## Tài liệu kỹ thuật

- [docs/architecture.md](docs/architecture.md) — 5 sơ đồ Mermaid (kiến trúc, concurrency, crash recovery, security boundary, SHA-256 3 lớp).
- [docs/performance-benchmark.md](docs/performance-benchmark.md) — Kết quả benchmark Python & k6 (`20 VUs × 20s`, tối ưu `validator` 14.2× và `0.00%` lỗi).
- [docs/defense-runbook.md](docs/defense-runbook.md) — Kịch bản bảo vệ đồ án 10–12 phút kèm demo trực tiếp.
- [docs/openapi.json](docs/openapi.json) — Đặc tả OpenAPI 3.1.0 của Dashboard API (đồng bộ qua `tests/test_openapi.py`).

## Kiểm thử & CI

```powershell
# Unit & integration tests (Python 3.10-3.12)
python -m unittest discover -s tests -v

# Headless Chrome E2E cho Web Dashboard
node tests/e2e_dashboard.mjs

# Docker build & test
docker build -t personal-ai-team:local .
docker run --rm personal-ai-team:local python -m unittest discover -s tests -v
```

GitHub Actions chạy **11 job**:
- Ma trận `unittest` 9 tổ hợp: `ubuntu-latest`, `windows-latest`, `macos-latest` × Python `3.10`, `3.11`, `3.12`.
- `dashboard-e2e`: kiểm thử trình duyệt Chromium headless thật trên `ubuntu-latest`.
- `docker-build`: đóng gói Docker non-root và chạy toàn bộ test suite trong container.
