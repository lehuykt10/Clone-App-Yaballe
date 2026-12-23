# DropShip Pro

Phần mềm đăng hàng **AliExpress → eBay**: import sản phẩm, tự tính giá, đăng lên eBay, theo dõi giá và tồn kho, đặt hàng trên AliExpress và cập nhật tracking.

## Chạy thử (không cần API key)

Cần Python 3.11+ và Node.js 20+.

```bash
./scripts/dev.sh
```

Mở http://localhost:3000 → đăng ký → **Cài đặt → Dùng tài khoản demo** → **Import sản phẩm** (nhập số bất kỳ từ 10 chữ số). Ở chế độ demo, sản phẩm và đơn hàng là dữ liệu giả, không gửi gì tới eBay hay AliExpress.

## Kết nối thật

Điền vào `backend/.env` (được tạo ở lần chạy đầu) rồi khởi động lại:

| Dịch vụ | Biến | Lấy ở đâu |
|---|---|---|
| eBay | `EBAY_APP_ID`, `EBAY_CERT_ID`, `EBAY_RUNAME` | developer.ebay.com → Application Keys → User Tokens (tạo RuName, bật OAuth) |
| AliExpress | `ALIEXPRESS_APP_KEY`, `ALIEXPRESS_APP_SECRET` | openservice.aliexpress.com → tạo app loại Dropshipping, chờ duyệt |
| AI viết tiêu đề (tuỳ chọn) | `ANTHROPIC_API_KEY` | platform.claude.com |
| Cảnh báo Telegram (tuỳ chọn) | `TELEGRAM_BOT_TOKEN` | @BotFather |

- eBay chỉ nhận địa chỉ callback **HTTPS**: `https://<tên-miền>/api/ebay/callback`. Đặt `FRONTEND_URL` đúng tên miền đó.
- Để kích hoạt key Production, đăng ký endpoint xoá dữ liệu `https://<tên-miền>/api/ebay/account-deletion` với `EBAY_VERIFICATION_TOKEN`.
- Thử với `EBAY_SANDBOX=true` trước, sau đó mới đổi sang `false`.
- Tài khoản eBay cần bật **Business policies** và **Out-of-stock control** (nếu không, listing về 0 sẽ bị eBay kết thúc).
- Khi chạy thật: đặt `DEMO_MODE=false`, dùng PostgreSQL cho `DATABASE_URL`, và chỉ chạy **một** tiến trình API và **một** worker.

## Cấu trúc

```
backend/   FastAPI
  api/aliexpress/client.py   AliExpress Dropshipping API + nguồn demo
  api/ebay/client.py         eBay REST API + eBay demo
  services/                  giá, tiêu đề/VeRO, đăng listing, đơn hàng, CSV
  jobs/                      worker: giá+tồn kho, đơn hàng, tracking
frontend/  Next.js (giao diện tiếng Việt)
```

## Kiểm thử

```bash
cd backend && .venv/bin/pytest
cd frontend && npm run typecheck && npm run build
```

Test dùng API giả lập ở mức HTTP; chưa chạy với eBay/AliExpress thật.

## Lưu ý chính sách eBay

eBay chỉ cho phép dropship từ nhà cung cấp bán sỉ; mua từ một sàn/nhà bán lẻ khác rồi gửi thẳng cho khách có thể bị hạn chế tài khoản. Hãy đọc chính sách dropshipping của eBay trước khi bán.
