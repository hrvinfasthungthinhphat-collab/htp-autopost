# HỆ THỐNG TỰ ĐỘNG ĐĂNG BÀI – VINFAST HƯNG THỊNH PHÁT

## Cách hệ thống chạy

```
Cứ 30 phút (GitHub Actions, miễn phí, không cần server):
  1. Đọc tin nhắn Zalo → OK / HUY / SUA bài nào thì xử lý bài đó
  2. Cứ 3 tiếng: quét fanpage VinFast chính thức (Apify)
  3. Có bài mới → tải ảnh → chèn logo VinFast | Hưng Thịnh Phát
               → Gemini viết lại (KHÓA CỨNG dòng có số liệu/chính sách)
               → thêm chân trang đại lý → gửi bản nháp về Zalo
  4. Anh nhắn "OK 12" → bài lên fanpage
```

**Cách giữ đúng tuyệt đối con số và chính sách:** code tự tách mọi dòng có **chữ số** hoặc **từ khóa chính sách** (ưu đãi, tặng, giảm, miễn phí, lãi suất, trả góp, bảo hành, giá…). AI không được nhìn thấy hay sửa các dòng này, chỉ viết lại phần còn lại. Sau đó code kiểm tra lại. Nếu AI tự thêm con số, từ ngữ ưu đãi hay link mới thì bản đó bị loại. Thử lại 3 lần vẫn sai thì hệ thống **dùng nguyên văn bài gốc** và gắn cảnh báo ⚠️ trong bản nháp gửi Zalo.

**Phạm vi giai đoạn 1:** bài ảnh và bài chữ. Bài video sẽ được báo về Zalo kèm link để anh tự xử lý.

---

## Cần chuẩn bị (khoảng 45 phút làm một lần)

| # | Tài khoản | Chi phí |
|---|---|---|
| 1 | GitHub (chạy hệ thống) | Miễn phí |
| 2 | Meta Developer (đăng bài lên page) | Miễn phí |
| 3 | Zalo Bot (duyệt bài) | Miễn phí |
| 4 | Google AI Studio – Gemini (viết lại nội dung) | Gói miễn phí là đủ |
| 5 | Apify (lấy bài từ page VinFast) | Có 5 USD credit miễn phí mỗi tháng. Kiểm tra giá của actor trước khi chạy |

---

## BƯỚC 1 – Tạo App Facebook và lấy Page Token

> Dùng tài khoản Facebook cá nhân **đang là admin** của page VinFast Hưng Thịnh Phát.

**1.1. Đăng ký nhà phát triển**
- Vào https://developers.facebook.com, đăng nhập rồi bấm **Get Started / Bắt đầu**.
- Xác minh số điện thoại và email theo hướng dẫn.

**1.2. Tạo App**
- Vào **My Apps → Create App**.
- Tên app: `HTP AutoPost`.
- Use case: chọn **"Manage everything on your Page"** (Quản lý mọi thứ trên Trang). Nếu không thấy mục này, chọn **Other → Business**.
- Bấm Create. Nếu Facebook yêu cầu Business Portfolio, chọn portfolio của đại lý hoặc bỏ qua.

**1.3. Lấy User Token ngắn hạn**
- Vào https://developers.facebook.com/tools/explorer
- Ở góc phải: **Meta App** chọn `HTP AutoPost`, **User or Page** chọn *User Token*.
- **Add permissions**, tick 3 quyền:
  - `pages_show_list`
  - `pages_read_engagement`
  - `pages_manage_posts`
- Bấm **Generate Access Token**. Khi Facebook hỏi, chọn **đúng page Hưng Thịnh Phát** và cho phép hết.

**1.4. Đổi sang token dài hạn**
- Copy token vừa tạo, mở https://developers.facebook.com/tools/debug/accesstoken
- Dán token → **Debug** → kéo xuống bấm **Extend Access Token** → copy token mới (token này dùng được khoảng 60 ngày).

**1.5. Lấy Page Token vĩnh viễn**
- Quay lại Graph API Explorer, dán token dài hạn vào ô Access Token.
- Gõ vào ô truy vấn: `me/accounts?fields=id,name,access_token` → **Submit**.
- Kết quả trả về danh sách page. Mỗi page có `id`, `name` và `access_token` (Page Token).
- Kiểm tra: dán 1 Page Token vào Access Token Debugger, dòng **Expires** phải là **Never**.
- Soạn sẵn trong Notepad, **mỗi page 1 dòng** theo dạng `ID|TOKEN|Tên`, ví dụ:
  ```
  1095519086975480|EAAP...token page 1...|Đông Hưng
  1043219388877425|EAAP...token page 2...|Quỳnh Phụ
  1050617144799590|EAAP...token page 3...|Thái Bình
  ```
  Toàn bộ khối này là giá trị của secret **FB_PAGES**.

**1.6. ⚠️ Chuyển App sang chế độ Live (bắt buộc)**
Khi app còn ở chế độ Development, bài đăng qua API **chỉ admin app mới thấy**, khách hàng không thấy.
- Vào **App Settings → Basic**, điền:
  - Privacy Policy URL: một trang chính sách bảo mật trên website đại lý, ví dụ `https://vinfasthungthinhphat.vn/chinh-sach-bao-mat` (nếu chưa có thì tạo một trang đơn giản)
  - Category: Business
  - App icon: logo đại lý
- Bấm **Save**, rồi gạt **App Mode** từ Development sang **Live**.
- App chỉ đăng lên page của chính anh nên **không cần App Review**.

> Token sẽ mất hiệu lực nếu anh đổi mật khẩu Facebook hoặc bị gỡ quyền admin page. Khi đó, làm lại từ bước 1.3.

---

## BƯỚC 2 – Tạo Zalo Bot

1. Vào https://bot.zaloplatforms.com, đăng nhập bằng Zalo.
2. Tạo bot mới, đặt tên ví dụ `HTP Duyệt Bài`.
3. Copy **Bot Token** (dạng `123456789:abcxyz...`) → đây là **ZALO_BOT_TOKEN**.
4. Mở Zalo, tìm bot vừa tạo và nhắn một câu bất kỳ, ví dụ `hello`. Ai cần quyền duyệt bài thì đều phải nhắn cho bot.
5. Lấy Chat ID ở **Bước 5**.

---

## BƯỚC 3 – Gemini API Key

1. Vào https://aistudio.google.com/apikey
2. **Create API key** → copy → đây là **GEMINI_API_KEY**.

---

## BƯỚC 4 – Apify

1. Đăng ký tại https://apify.com, gói Free.
2. Vào **Settings → API & Integrations** → copy **Personal API token** → đây là **APIFY_TOKEN**.
3. Mở https://apify.com/apify/facebook-posts-scraper và xem phần **Pricing**:
   - Nếu tính phí theo số bài (pay per result) thì dùng luôn. Với 4 bài mỗi lần quét, 8 lần/ngày, chi phí nằm trong khoảng 5 USD credit miễn phí.
   - Nếu actor đòi thuê theo tháng thì chọn một actor "Facebook Posts Scraper" khác tính phí theo kết quả, rồi khai báo ở Bước 5 (`APIFY_ACTOR`, `APIFY_INPUT_JSON`).

---

## BƯỚC 5 – Đưa hệ thống lên GitHub

**5.1. Tạo repository**
- Đăng ký https://github.com → **New repository** → tên `htp-autopost` → chọn **Private** → Create.
- Bấm **uploading an existing file** → kéo thả **toàn bộ nội dung** đã giải nén từ file zip (gồm cả thư mục `.github`) → **Commit**.

> Máy Windows/Mac có thể ẩn thư mục `.github`. Nếu không thấy, bật hiển thị file ẩn, hoặc trên GitHub bấm **Add file → Create new file**, gõ tên `.github/workflows/autopost.yml` rồi dán nội dung vào.

**5.2. Khai báo Secrets**
Vào **Settings → Secrets and variables → Actions → New repository secret**, tạo lần lượt:

| Tên | Giá trị |
|---|---|
| `FB_PAGES` | khối 3 dòng `ID\|TOKEN\|Tên` (Bước 1.5) |
| `ZALO_BOT_TOKEN` | Bước 2 |
| `GEMINI_API_KEY` | Bước 3 |
| `APIFY_TOKEN` | Bước 4 |
| `ZALO_ADMIN_CHAT_IDS` | để trống lúc đầu, điền ở 5.3 |

**5.3. Lấy Zalo Chat ID và kiểm tra cấu hình**
- Vào tab **Actions** → chọn **Kiem tra cau hinh** → **Run workflow**.
- Mở kết quả chạy. Mọi dòng phải là ✅, kèm thêm dòng `💬 Tin nhắn từ chat_id=XXXX`.
- Copy các chat_id đó vào secret `ZALO_ADMIN_CHAT_IDS`. Nhiều người thì ngăn cách bằng dấu phẩy, ví dụ `1234,5678`.
- Phần Apify trong kết quả liệt kê các bài vừa lấy được (số ảnh, nội dung). Nếu báo "ảnh: 0" trong khi bài gốc có ảnh, tải file `apify-raw` ở cuối trang kết quả và gửi em để chỉnh lại phần đọc dữ liệu.

**5.4. Bật hệ thống**
- Tab **Actions** → **VinFast HTP AutoPost** → **Run workflow**.
- Zalo sẽ nhận tin "🚀 Hệ thống đã khởi động". Các bài cũ được bỏ qua, chỉ bài **mới** của VinFast mới được gửi duyệt.
- Từ đó hệ thống tự chạy 30 phút một lần.

---

## Lệnh duyệt trên Zalo

| Nhắn | Tác dụng |
|---|---|
| `OK 12` | Đăng bài #12 lên **cả 3 page**. Page nào lỗi thì hệ thống báo lại, anh nhắn OK 12 lần nữa để đăng lại riêng page đó |
| `HUY 12` | Hủy bài #12 |
| `SUA 12 <nội dung mới>` | Đăng bài #12 với nội dung anh tự viết. Nếu thiếu chân trang, hệ thống tự thêm |
| `LIST` | Xem các bài đang chờ duyệt |
| `HELP` | Xem hướng dẫn |

Bài không được duyệt trong 72 giờ sẽ tự hủy.

**Độ trễ:** GitHub chạy mỗi 30 phút và đôi khi trễ thêm vài phút, nên sau khi anh nhắn OK, bài có thể mất **tối đa khoảng 30–40 phút** mới lên page. Muốn đăng ngay thì vào Actions → Run workflow.

---

## Tùy chỉnh (Settings → Secrets and variables → Actions → tab Variables)

| Variable | Mặc định | Ý nghĩa |
|---|---|---|
| `LOGO_POSITION` | `top-right` | Vị trí logo: `top-left`, `top-right`, `bottom-left`, `bottom-right` |
| `LOGO_WIDTH_RATIO` | `0.30` | Logo rộng bằng 30% chiều ngang ảnh |
| `FETCH_INTERVAL_MIN` | `180` | Bao nhiêu phút quét page VinFast một lần |
| `FETCH_LIMIT` | `3` | Số bài mới nhất lấy mỗi lần quét |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Model AI dùng để viết lại |
| `APIFY_ACTOR` | `apify~facebook-posts-scraper` | Actor Apify, ghi dạng `user~ten-actor` |
| `APIFY_INPUT_JSON` | (trống) | Input cho actor khác, ví dụ `{"pageUrls":["{URL}"],"maxPosts":{LIMIT}}` |

- **Sửa chân trang:** sửa file `autopost/footer.txt`.
- **Đổi logo:** thay file `assets/logo.png`.
- **Thêm từ khóa cần khóa cứng:** sửa danh sách `POLICY_KW` trong `autopost/rewrite.py`.
