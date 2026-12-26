# Kịch bản Bảo vệ Đồ án (10–12 phút) — Personal AI Team

Tài liệu này hướng dẫn trình bày và demo trực tiếp toàn bộ giá trị kỹ thuật của **Personal AI Team** mà không cần cài đặt hay gọi API LLM trả phí bên ngoài.

## Cấu trúc thời lượng

| Phần | Thời lượng | Mục tiêu |
| :--- | :--- | :--- |
| 1. Bài toán & kiến trúc | 2 phút | Nêu rõ yêu cầu điều phối đa tác tử local, an toàn và không khóa cứng nhà cung cấp |
| 2. Demo trực tiếp trên Web Dashboard | 4 phút | Chạy `dashboard --demo`, trình diễn tuần tự/song song, phát hiện giả mạo SHA-256 |
| 3. Điểm nhấn kỹ thuật & bảo mật | 3 phút | Khóa `workflow_lease`, crash recovery, secret scanning, CSP, zero `innerHTML` |
| 4. Thực nghiệm hiệu năng & CI đa nền tảng | 2 phút | Benchmark trước/sau tối ưu validator, k6 load test, ma trận 9-cell + E2E + Docker |
| 5. Hỏi đáp | 1–2 phút | Giải thích trade-off thiết kế và hướng mở rộng |

## Các lệnh demo trực tiếp

### Bước 1 — Kiểm tra cấu hình & sức khỏe CLI (30 giây)

```powershell
python -m orchestrator.main config-check
python -m orchestrator.main doctor
```

Giải thích: mặc định repo **không** bật sẵn agent hay route nào (`agents: {}`, `routing: {}`), bảo đảm người dùng toàn quyền cấu hình CLI nội bộ.

### Bước 2 — Chạy bộ demo cô lập kèm phát hiện chỉnh sửa (1 phút)

```powershell
python -m orchestrator.main demo --include-tamper-demo --json
```

Chỉ ra kết quả JSON gồm 4 workflow thực thi qua pipeline thật (tuần tự, song song, partial/retry, và 1 workflow bị chỉnh sửa hậu kiểm): `VERIFIED=3`, `TAMPERED=1`.

### Bước 3 — Mở Web Dashboard trực quan (2.5 phút)

```powershell
python -m orchestrator.main dashboard --demo --host 127.0.0.1 --port 8765
```

Trình tự thao tác trên trình duyệt:
1. Chỉ vào dải **5 thẻ KPI** — đặc biệt thẻ **SHA-256 Integrity** nổi bật đỏ `1 TAMPER ALERT(S)`.
2. Chỉ vào biểu đồ **Per-Agent Latency & Reliability** và **Status Distribution**.
3. Chọn workflow `SUCCESS + VERIFIED` → cho thấy đủ 3 lớp `PASS` và báo cáo Markdown tổng hợp. Nhấn **Re-verify SHA-256** để gọi live `/api/workflows/{id}/verify`.
4. Chọn workflow **`TAMPERED`** → chỉ ra **Layer 2 · Agent Results: FAIL** với thông báo `security: SHA-256 mismatch for security result file.`
5. Bấm **Config & Policies** và chuyển **Light Mode** để chứng minh cấu hình được khử dữ liệu nhạy cảm và giao diện hỗ trợ sáng/tối + responsive.

### Bước 4 — Nhấn mạnh bằng chứng chất lượng (2 phút)

- Chạy nhanh test suite (77 bài kiểm thử `unittest` gồm cả crash recovery đa tiến trình và OpenAPI drift test):
  ```powershell
  python -m unittest discover -s tests -v
  ```
- Nêu số liệu thực nghiệm từ [performance-benchmark.md](performance-benchmark.md):
  - Cache validator theo `mtime`/`size` tăng thông lượng kiểm định **14.2×** (`66.6` → `943.3 ops/s`).
  - Thực thi song song đạt speedup **1.98×** (2 agent) và **2.96×** (3 agent).
  - k6 `20 VUs × 20s`: **0.00% lỗi** (`0/2,664`), thông lượng **`132.0 req/s`** (tăng `4.5×` sau tối ưu).
- GitHub Actions chạy đủ **11 job**: ma trận 9 tổ hợp (`ubuntu`/`windows`/`macos` × Python `3.10`/`3.11`/`3.12`) + **headless Chrome E2E** + **Docker build & test**.

## Câu hỏi phản biện thường gặp

1. **Vì sao không dùng Flask hay FastAPI cho Dashboard?**
   Vì repo hướng tới core siêu gọn, chạy được ngay trên 3 hệ điều hành chỉ với `PyYAML` và `jsonschema`. Dùng `ThreadingHTTPServer` của stdlib giữ `requirements.txt` tối thiểu và loại bỏ bề mặt lỗ hổng từ framework bên ngoài.
2. **Làm sao bảo vệ prompt khi đọc file dự án?**
   `orchestrator/main.py` kiểm tra giới hạn workspace (`is_relative_to`), chặn cả tên file lẫn thư mục nhạy cảm (`.git`, `.aws`, `.ssh`, `secrets`), và quét regex cho private key / token (`sk-`, `ghp_`, `github_pat_`, `AKIA`, `AIza`, `xox*`, `Bearer`).
3. **Nếu máy bị tắt đột ngột giữa lúc agent đang chạy thì sao?**
   `recovery_manager.py` phát hiện workflow `RUNNING`/`INTERRUPTED`, kiểm định lại các kết quả đã lưu trên đĩa theo schema + `task_id` + `agent`, tái sử dụng phần hợp lệ và chỉ chạy lại phần thiếu.
4. **Cơ chế SHA-256 3 lớp phát hiện được gì?**
   Phát hiện bất kỳ sửa đổi nào sau khi hoàn tất ở (1) trạng thái/manifest workflow, (2) từng file JSON kết quả agent, và (3) báo cáo Markdown cuối cùng.
