"""Phân loại bài VinFast: ưu tiên bài XE + ƯU ĐÃI / THÔNG SỐ, bỏ qua bài không liên quan bán hàng."""
import re
import unicodedata

from . import config

# Tên dòng xe (viết liền hoặc cách đều nhận)
MODEL_RE = re.compile(
    r"\b(vf\s?[2-9]|vf\s?e34|mpv\s?7|limo\s?green|herio\s?green|nerio\s?green|minio\s?green|"
    r"ec\s?van|lạc\s?hồng|president|evo|feliz|klara|theon|vento|motio)\b", re.I)
PROMO_KW = ["ưu đãi", "đặt cọc", "giảm", "tặng", "trả góp", "lãi suất", "vay", "miễn phí", "khuyến mại",
            "khuyến mãi", "quà", "voucher", "hoàn tiền", "chiết khấu", "giá", "triệu đồng", "thuê pin",
            "lái thử", "bảo hiểm", "chính sách", "chương trình", "%"]
SPEC_KW = ["km/lần sạc", "km", "kwh", "kw", "mã lực", "camera", "túi khí", "cảm biến", "pin", "sạc",
           "adas", "chỗ ngồi", "cốp", "màn hình", "an toàn", "quãng đường", "vận hành"]
# Dấu hiệu bài KHÔNG phục vụ bán hàng tại đại lý
SKIP_KW = ["tuyển dụng", "minigame", "mini game", "cuộc thi", "giải thưởng dành cho", "livestream",
           "cổ phiếu", "nasdaq", "cổ đông", "báo cáo tài chính", "doanh thu", "ấn độ", "indonesia",
           "philippines", "hoa kỳ", "bắc mỹ", "châu âu", "xuất khẩu", "nhà máy", "ký kết", "hợp tác chiến lược",
           "hội thảo", "triển lãm quốc tế", "từ thiện", "chung tay", "trao tặng", "phỏng vấn", "chia buồn",
           "tri ân khách hàng tham dự", "lễ khánh thành", "khai trương đại lý", "showroom mới tại"]


def _norm(t):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", t or "").lower())


def classify(post):
    """Trả về (loại, lý_do). loại: 'uu_tien' | 'thuong' | 'bo_qua'."""
    t = _norm(post.get("text", ""))
    if post.get("is_video") and not config.VIDEO_ENABLED:
        return "bo_qua", "bài video"
    if not t.strip() and not post.get("images"):
        return "bo_qua", "bài trống"
    models = sorted({m.group(1).replace(" ", "").upper() for m in MODEL_RE.finditer(t)})
    promo = [k for k in PROMO_KW if k in t]
    spec = [k for k in SPEC_KW if k in t]
    skip = [k for k in SKIP_KW if k in t]
    if skip and not promo:
        return "bo_qua", f"không phải bài bán hàng ({skip[0].strip()})"
    if models and (promo or spec):
        return "uu_tien", f"xe {', '.join(models)}" + (" + ưu đãi" if promo else " + thông số")
    if promo and ("vinfast" in t or models):
        return "uu_tien", "bài ưu đãi"
    if models:
        return "thuong", f"có nhắc xe {', '.join(models)} nhưng không có ưu đãi/thông số"
    return "thuong", "bài thương hiệu/tin chung"


def pick(posts):
    """Chia bài mới thành (cần_làm, bị_bỏ) theo FILTER_MODE; bài ưu tiên xếp trước."""
    mode = config.FILTER_MODE
    rank = {"uu_tien": 0, "thuong": 1, "bo_qua": 2}
    tagged = []
    for p in posts:
        kind, why = classify(p)
        p["kind"], p["why"] = kind, why
        print(f"[lọc] {p['id']}: {kind} – {why}")
        tagged.append(p)
    tagged.sort(key=lambda p: rank[p["kind"]])
    if mode == "tat_ca":
        keep = [p for p in tagged if p["kind"] != "bo_qua"]
    else:  # uu_tien: chỉ làm bài xe + ưu đãi/thông số
        keep = [p for p in tagged if p["kind"] == "uu_tien"]
    drop = [p for p in tagged if p not in keep]
    return keep, drop
