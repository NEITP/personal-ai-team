## Mô tả thay đổi
<!-- Tóm tắt ngắn gọn thay đổi và lý do thực hiện -->

## Loại thay đổi (Conventional Commits / SemVer)
- [ ] `fix:` sửa lỗi tương thích ngược (PATCH)
- [ ] `feat:` tính năng mới tương thích ngược (MINOR)
- [ ] `feat!:` / `BREAKING CHANGE:` thay đổi phá vỡ tương thích ngược (MAJOR)
- [ ] `ci:` / `docs:` / `refactor:` / `test:` / `chore:`

## Bằng chứng kiểm thử
- [ ] Đã chạy `python -m unittest discover -s tests -v`
- [ ] Đã kiểm tra `node tests/e2e_dashboard.mjs` (nếu sửa UI/dashboard)
- [ ] Đã cập nhật `docs/openapi.json` nếu thay đổi API (qua `tools/export_openapi.py`)

## Kiểm tra Bảo mật (DevSecOps)
- [ ] Không chứa secrets, API keys, token thật hay đường dẫn cá nhân
- [ ] Giữ nguyên mặc định an toàn (`config/agents.yaml` rỗng, logging redacted, loopback-only dashboard)
- [ ] Không thêm phụ thuộc bên thứ ba không cần thiết vào `requirements.txt`

## Kế hoạch Rollback
<!-- Mô tả cách hoàn nguyên nhanh nếu phát sinh sự cố -->
