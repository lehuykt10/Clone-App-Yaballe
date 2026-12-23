# Tìm sản phẩm winning (organic, khách Mỹ)

## Chạy
Cần Python 3.10 trở lên. Windows: bấm đúp `start.bat`. Mac/Linux: `./start.sh`. Sau đó mở http://localhost:8000

Muốn tìm tự động: copy `.env.example` thành `backend/.env`, điền `TRENDTRACK_API_KEY` và/hoặc `APIFY_TOKEN`, chạy lại.
Không có key vẫn dùng được bằng cách nhập CSV hoặc thêm tay.
Thử với dữ liệu giả: `python backend/samples/make_samples.py` rồi nhập hai file trong `backend/samples/`.

## Quét khuyến mãi
Mục "Quét quảng cáo khuyến mãi ở Mỹ" tìm các cụm như `50% off free shipping`. Cụm khuyến mãi cho ra người đang bán, không cho biết sản phẩm có viral không.
Sau khi quét: mở sản phẩm, sửa **Từ khoá tiếng Anh** thành cách người Mỹ gọi (tên trên link thường là tên thương hiệu, ví dụ `doggo dock` nên đổi thành `dog back seat extender`), rồi bấm **Tìm reels**.

## Quy trình mỗi ngày (khoảng 1 giờ)
1. **Reels trước.** Tìm reels theo nỗi đau (`pet hair`, `muddy paws`), không theo tên sản phẩm.
2. Đặt tên cho video và quảng cáo ở các mục "chưa rõ sản phẩm".
3. **Quảng cáo sau.** Tìm cùng từ khoá trên Trendtrack hoặc Ads Library để biết có ai trả tiền chạy lâu ngày không.
4. Mở sản phẩm điểm cao, chấm Viral / Chuyển đổi, đếm đối thủ.
5. Chỉ hỏi giá vốn và video thật cho sản phẩm còn trụ lại. Test 1–3 sản phẩm "Nên test".

## Cách tính (backend/research/scoring.py)
| Phần | Điểm | Dựa trên |
|---|---|---|
| Organic | 40 | view cao nhất và số reel trên 100k trong 30 ngày |
| Quảng cáo | 20 | số ngày chạy, số page, số mẫu |
| Độ trống | 20 | tài khoản bán có video trên 100k: dưới 3 = 20, 3–10 = 10 |
| Đánh giá của bạn | 20 | Viral + Chuyển đổi |

**Loại** khi: trên 10 đối thủ, Viral và Chuyển đổi đều dưới 4, vốn từ 45% giá bán, giao trên 12 ngày, hoặc không có video thật.
**Nên test** khi không bị loại, đủ dữ liệu và có reel từ 1 triệu view trong 30 ngày. Còn lại là **Theo dõi**.

Trọng số điểm là giả định ban đầu; chỉnh lại khi có số liệu bán thật.

## Kịch bản
Mở http://localhost:8000/playbook, hoặc bấm "Viết kịch bản cho sản phẩm này" trong từng sản phẩm. Mục "Video triệu view để học" liệt kê reels trên 1 triệu view kèm tỷ lệ thích và bình luận.

## Giới hạn
- Instagram không cho biết người xem ở nước nào. Bộ lọc Mỹ chỉ chắc chắn với quảng cáo.
- Ghép video với sản phẩm dựa vào caption, nên có thể sót hoặc nhầm. "Còn trống" cần xem lại bằng mắt trên TikTok và Facebook.
- Quảng cáo tự thành sản phẩm khi link có dạng `/products/ten-san-pham` (Shopify). Quảng cáo dẫn về trang phễu nằm ở mục "Quảng cáo chưa rõ sản phẩm" để bạn đặt tên.
- Tìm Instagram theo từ khoá chủ yếu ra reel cũ. Nếu dưới 10 reel trong 30 ngày, phần mềm không kết luận "Còn trống" mà yêu cầu nhập tay.
- API chính thức của Meta không trả về quảng cáo bán hàng chỉ chạy ở Mỹ, nên không dùng ở đây.
