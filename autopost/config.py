"""Cấu hình đọc từ biến môi trường (GitHub Secrets / Variables)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def env(name, default=""):
    v = os.environ.get(name, "")
    return v.strip() if v.strip() else default


# --- Bắt buộc (GitHub Secrets) ---
# FB_PAGES: mỗi dòng 1 page, dạng  PAGE_ID|PAGE_TOKEN|Tên hiển thị
def _pages():
    pages = []
    for ln in env("FB_PAGES").replace(",", "\n").splitlines():
        parts = [x.strip() for x in ln.split("|")]
        if len(parts) >= 2 and parts[0] and parts[1]:
            pages.append({"id": parts[0], "token": parts[1], "name": parts[2] if len(parts) > 2 else parts[0]})
    if not pages and env("FB_PAGE_ID") and env("FB_PAGE_TOKEN"):
        pages.append({"id": env("FB_PAGE_ID"), "token": env("FB_PAGE_TOKEN"), "name": "Page"})
    return pages


FB_PAGES = _pages()
APIFY_TOKEN = env("APIFY_TOKEN")
GEMINI_API_KEY = env("GEMINI_API_KEY")
ZALO_BOT_TOKEN = env("ZALO_BOT_TOKEN")
ZALO_INBOX_URL = env("ZALO_INBOX_URL")        # URL Web App Google Apps Script
ZALO_INBOX_SECRET = env("ZALO_INBOX_SECRET")
ZALO_ADMIN_CHAT_IDS = [x.strip() for x in env("ZALO_ADMIN_CHAT_IDS").split(",") if x.strip()]

# --- Tùy chọn (GitHub Variables) ---
SOURCE_PAGE_URL = env("SOURCE_PAGE_URL", "https://www.facebook.com/VinFastAuto.Official")
APIFY_ACTOR = env("APIFY_ACTOR", "apify~facebook-posts-scraper")
APIFY_INPUT_JSON = env("APIFY_INPUT_JSON")  # VD: {"pageUrls":["{URL}"],"maxPosts":{LIMIT}}
PHOTO_ACTOR = env("PHOTO_ACTOR", "apify~facebook-photos-scraper")  # lấy ảnh gốc độ phân giải cao
PHOTO_INPUT_JSON = env("PHOTO_INPUT_JSON")  # VD: {"startUrls":[{"url":"{URL}"}],"resultsLimit":{LIMIT}}
PHOTO_LIMIT = int(env("PHOTO_LIMIT", "4"))
VIDEO_ENABLED = env("VIDEO_ENABLED", "1") == "1"   # xử lý bài video/Reels
VIDEO_ACTOR = env("VIDEO_ACTOR", "hasnainnisar67~facebook-downloader,lance_api~facebook-video-downloader-api,memo23~facebook-video-downloader")
VIDEO_INPUT_JSON = env("VIDEO_INPUT_JSON", '{"videoUrls":["{URL}"]}')
QUIET_HOURS = env("QUIET_HOURS", "22-6")          # giờ VN không quét (tiết kiệm Apify), để trống = quét cả đêm
APIFY_PACING = env("APIFY_PACING", "1") == "1"   # chia đều 5 USD Apify cho cả chu kỳ
VIDEO_REPLACE_LOGO = env("VIDEO_REPLACE_LOGO", "0") == "1"   # 0 = giữ nguyên video & logo gốc
VIDEO_MAX_SEC = int(env("VIDEO_MAX_SEC", "180"))     # bỏ qua video dài hơn (giây)
FETCH_LIMIT = int(env("FETCH_LIMIT", "3"))               # số bài mới nhất lấy mỗi lần
FETCH_INTERVAL_MIN = int(env("FETCH_INTERVAL_MIN", "240"))  # bao lâu quét page VinFast 1 lần
OPENAI_API_KEY = env("OPENAI_API_KEY")
OPENAI_MODEL = env("OPENAI_MODEL", "gpt-5-mini")
# Thứ tự dùng AI: mặc định ChatGPT trước (nếu có key), Gemini dự phòng
AI_ORDER = [x.strip() for x in env("AI_ORDER", "openai,gemini").split(",") if x.strip()]
GEMINI_MODEL = env("GEMINI_MODEL", "gemini-flash-latest")
GRAPH_VERSION = env("GRAPH_VERSION", "v27.0")
LOGO_POSITION = env("LOGO_POSITION", "top-right")       # top-left | top-right | bottom-left | bottom-right
LOGO_WIDTH_RATIO = float(env("LOGO_WIDTH_RATIO", "0.26"))
# --- Lọc bài ---
FILTER_MODE = env("FILTER_MODE", "uu_tien")   # uu_tien: chỉ bài xe + ưu đãi/thông số | tat_ca

# --- Giới hạn chi phí ---
MAX_DRAFTS_PER_DAY = int(env("MAX_DRAFTS_PER_DAY", "6"))     # số bản nháp tối đa / ngày
MAX_POSTS_PER_DAY = int(env("MAX_POSTS_PER_DAY", "5"))        # số bài ĐĂNG lên page tối đa / ngày
APIFY_BUDGET_USD = float(env("APIFY_BUDGET_USD", "4.5"))      # ngân sách Apify ước tính / tháng
PRICE_POST = float(env("PRICE_POST", "0.0067"))                # USD / bài (công cụ lấy bài, gói Free)
PRICE_VIDEO = float(env("PRICE_VIDEO", "0.01"))               # USD / video (công cụ tải video)
PRICE_PHOTO = float(env("PRICE_PHOTO", "0.0035"))              # USD / ảnh (công cụ lấy ảnh HD)
# --- Hẹn giờ đăng ---
POST_SLOTS = [x.strip() for x in env("POST_SLOTS", "07:30,11:30,17:00,20:30").split(",") if x.strip()]  # khung giờ vàng (giờ VN)
MIN_GAP_MIN = int(env("MIN_GAP_MIN", "120"))   # 2 bài cách nhau tối thiểu (phút) khi tự xếp lịch
PENDING_EXPIRE_HOURS = int(env("PENDING_EXPIRE_HOURS", "72"))

LOGO_PATH = ROOT / "assets" / "logo.png"
FOOTER_PATH = ROOT / "autopost" / "footer.txt"
STATE_PATH = ROOT / "state" / "state.json"
WORK_DIR = ROOT / "work"


def footer():
    return FOOTER_PATH.read_text(encoding="utf-8").strip()
