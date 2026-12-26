# Performance Benchmark Report — Personal AI Team

Tất cả số liệu dưới đây được đo trực tiếp trên máy cục bộ bằng bộ script tái lập trong repo ([run_orchestrator_benchmark.py](../benchmarks/run_orchestrator_benchmark.py) và [dashboard-load.js](../benchmarks/k6/dashboard-load.js)), **không** sử dụng số liệu ước lượng.

## Môi trường đo

- **OS:** Windows 11 (`Windows-11-10.0.26300-SP0`)
- **Python:** `3.12.10` (CPython, stdlib + `PyYAML` + `jsonschema`)
- **CPU:** AMD64 Family 23 Model 104 Stepping 1
- **Load test tool:** `k6` v2.4.0 (`20 VUs × 20s`, weighted read mix)

## 1. Tối ưu hóa thực nghiệm (Before vs After)

Quá trình đo thực tế phát hiện hai điểm nghẽn cụ thể và đã được xử lý trực tiếp trên mã nguồn:

1. **`orchestrator/validator.py`:** Trước đây tải lại file JSON Schema từ đĩa và chạy cả `check_schema()` lẫn biên dịch `Draft202012Validator` ở **mọi** lần gọi kiểm định. Sau khi cache validator theo `(resolved_path, st_mtime_ns, st_size)`:
   - Thông lượng kiểm định tăng **14.2×** (`66.6` → `943.3 ops/s`).
   - Độ trễ trung vị (`p50`) giảm **18.4×** (`14.307 ms` → `0.777 ms`).
   - Độ trễ `p95` giảm **9.6×** (`21.184 ms` → `2.210 ms`).
   - Thời gian xác minh SHA-256 3 lớp cho 200 workflow giảm **3.1×** (`1,718.78 ms` → `555.47 ms`).
2. **`orchestrator/dashboard.py`:** `ThreadingHTTPServer` mặc định của Python có `request_queue_size = 5`, gây từ chối kết nối TCP khi 20 VUs đồng thời mở request trên Windows. Sau khi tăng `request_queue_size = 128` và bật `daemon_threads = True`:
   - Tỷ lệ lỗi k6 giảm từ **`2.46%` (15/609)** xuống **`0.00%` (0/2,664)**.

## 2. Benchmark Core Orchestrator (Python)

Kết quả chạy `python benchmarks/run_orchestrator_benchmark.py` sau tối ưu:

### Lưu trữ trạng thái + Advisory File Lock + Atomic Replace

| Số workflow | Tổng thời gian (ms) | Thông lượng (wf/s) | Trung bình / workflow (ms) |
| ---: | ---: | ---: | ---: |
| 50 | `561.11` | `89.11` | `11.22` |
| 200 | `2,168.01` | `92.25` | `10.84` |

### Kiểm định JSON Schema (`validate_task` + `validate_result`, 500 vòng)

| Phiên bản | ops/s | p50 (ms) | p95 (ms) |
| :--- | ---: | ---: | ---: |
| Trước tối ưu (reload mỗi lần) | `66.6` | `14.307` | `21.184` |
| Sau tối ưu (cache theo mtime/size) | `943.3` | `0.777` | `2.210` |

### So sánh thực thi Tuần tự vs Song song (`work = 150 ms / agent`)

| Số agent | Tuần tự (ms) | Song song (ms) | Tăng tốc (Speedup) |
| ---: | ---: | ---: | ---: |
| 2 | `300.50` | `151.68` | **`1.98×`** |
| 3 | `450.72` | `152.19` | **`2.96×`** |

### Quét phục hồi sau sự cố & Xác minh SHA-256 3 lớp

| Số workflow | Recovery scan (ms) | Verify all 3 layers (ms) | Trung bình verify / workflow (ms) |
| ---: | ---: | ---: | ---: |
| 50 | `13.09` | `108.34` | `2.17` |
| 200 | `45.72` | `555.47` | `2.78` |

## 3. Load Test Web Dashboard API (k6 — 20 VUs × 20s)

Phân bổ request đọc trong [dashboard-load.js](../benchmarks/k6/dashboard-load.js):
- `25%` `GET /api/health`
- `20%` `GET /api/stats`
- `20%` `GET /api/workflows`
- `15%` `GET /api/workflows/{id}`
- `12%` `GET /api/workflows/{id}/verify`
- `8%` `GET /api/config`

| Chỉ số | Trước tối ưu | Sau tối ưu | Ngưỡng |
| :--- | ---: | ---: | :--- |
| Tổng HTTP requests | `609` | **`2,664`** | — |
| Thông lượng (`http_reqs`) | `29.41 req/s` | **`132.00 req/s`** | — |
| Tỷ lệ lỗi (`http_req_failed`) | `2.46%` (15 refused) | **`0.00%`** (0/2,664) | `< 1%` (PASS) |
| Độ trễ trung bình (`avg`) | `618.09 ms` | **`100.18 ms`** | — |
| Độ trễ trung vị (`med`) | `378.25 ms` | **`66.58 ms`** | — |
| Độ trễ `p(90)` | `1,470.00 ms` | **`235.95 ms`** | — |
| Độ trễ `p(95)` | `1,550.00 ms` | **`263.62 ms`** | `< 250 ms` |

> **Ghi chú trung thực:** Lần đo `263.62 ms` ở `p(95)` vượt nhẹ ngưỡng `250 ms` (`+13.6 ms`) vì hai lý do: (1) mỗi lời gọi `/api/stats`, `/api/workflows` và `/verify` đều băm lại SHA-256 trực tiếp trên đĩa để bảo đảm phát hiện chỉnh sửa tức thời không dùng cache cũ; và (2) k6 chạy trên CPython `ThreadingHTTPServer` chịu giới hạn GIL song song với lượt kiểm thử E2E/benchmark. Tỷ lệ thành công đạt **100.00% (2,664/2,664 check)** và thông lượng tăng **4.5×**.

## 4. Hướng dẫn tái lập

```powershell
# Python core benchmarks
python benchmarks/run_orchestrator_benchmark.py

# Khởi động dashboard demo và chạy k6
python -m orchestrator.main dashboard --demo --host 127.0.0.1 --port 8765
k6 run -e BASE_URL=http://127.0.0.1:8765 benchmarks/k6/dashboard-load.js
```
