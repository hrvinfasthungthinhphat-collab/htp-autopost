"""Viết lại nội dung bằng AI nhưng GIỮ TUYỆT ĐỐI số liệu, chính sách, ưu đãi.

Cơ chế (phân loại từng dòng):
1. Dòng ƯU ĐÃI/CHÍNH SÁCH và dòng LƯU Ý  -> khóa nguyên văn bằng [[P1]], [[P2]]...
2. Dòng THÔNG SỐ (có số nhưng không phải ưu đãi) -> AI được viết lại câu, nhưng từng
   "số + đơn vị" (vd 370 km, 43 kWh) phải xuất hiện y nguyên -> code kiểm tra.
3. Phần còn lại -> AI viết lại hoàn toàn, theo 1 "góc viết" chọn ngẫu nhiên mỗi bài.
4. Kiểm tra: đủ placeholder, đủ mọi số liệu, không thêm số/ưu đãi/link mới.
   Sai -> thử lại; vẫn sai -> dùng nguyên văn bài gốc.
"""
import random
import re
import time
import unicodedata

import requests

from . import config

# Có các từ này -> dòng là ưu đãi/chính sách -> KHÓA NGUYÊN VĂN
LOCK_KW = [
    "ưu đãi", "khuyến mại", "khuyến mãi", "miễn phí", "tặng", "giảm", "lãi suất", "trả góp",
    "trả trước", "bảo hành", "áp dụng", "điều kiện", "chính sách", "voucher", "hoàn tiền",
    "đặt cọc", "cọc", "quà", "chiết khấu", "thuê pin", "giá", "vay", "hỗ trợ", "thời gian",
    "từ ngày", "đến hết", "đến ngày", "hạn", "minh họa", "minh hoạ", "tham khảo", "lưu ý",
]
# AI không được tự thêm các từ khuyến mại này nếu bài gốc không có
NEW_PROMO_KW = [
    "ưu đãi", "khuyến mại", "khuyến mãi", "miễn phí", "tặng", "giảm giá", "lãi suất", "trả góp",
    "voucher", "hoàn tiền", "quà", "chiết khấu", "bảo hành", "thuê pin", "0 đồng", "0đ",
]
UNITS = r"(?:%|km/h|km|kwh|kw|triệu|tỷ|nghìn|ngàn|đồng|vnđ|vnd|đ|năm|tháng|ngày|chỗ|lít|giờ|phút|giây|mã lực|hp|nm|inch|mm|cm|kg|l)"
NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")
SPEC_RE = re.compile(r"\d+(?:[.,]\d+)*\s*" + UNITS + r"\b", re.I)
PH_RE = re.compile(r"\[\[P(\d+)\]\]")

ANGLES = [
    "Mở bằng một câu hỏi chạm đúng nỗi băn khoăn thực tế của người định mua xe.",
    "Mở bằng một tình huống đời thường (đi làm, đưa đón con, về quê, cuối tuần) rồi dẫn vào xe.",
    "Mở bằng con số/thông số ấn tượng nhất trong bài và giải thích nó có lợi gì cho người dùng.",
    "Mở bằng góc nhìn chi phí: tiết kiệm, vận hành nhẹ ví, đầu tư đáng tiền.",
    "Mở bằng góc nhìn gia đình: an toàn, rộng rãi, yên tâm cho người thân.",
    "Mở bằng một nhận định ngắn, mạnh, tự tin như lời tư vấn viên giàu kinh nghiệm.",
    "Mở bằng sự so sánh trước/sau khi chuyển sang xe điện.",
]


def _norm(t):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", t).lower()).strip()


def is_locked(line: str) -> bool:
    s = line.strip()
    if not s or all(tok.startswith("#") for tok in s.split()):
        return False
    low = _norm(s)
    return s.startswith("(*") or s.startswith("*") or any(k in low for k in LOCK_KW)


def mask(text: str):
    protected, out = [], []
    for ln in text.splitlines():
        if is_locked(ln):
            protected.append(ln)
            out.append(f"[[P{len(protected)}]]")
        else:
            out.append(ln)
    masked = "\n".join(out)
    specs = sorted({_norm(m.group(0)) for m in SPEC_RE.finditer(masked)})
    return masked, protected, specs


def _drop_fake_ph(text, n):
    """Xóa các mã [[Pk]] do AI tự bịa (k > số dòng đã khóa); bỏ luôn dòng chỉ chứa mã bịa."""
    def fake(m):
        return "" if int(m.group(1)) > n else m.group(0)
    lines = []
    for ln in text.splitlines():
        new = PH_RE.sub(fake, ln)
        if new.strip() == "" and ln.strip() != "":
            continue
        lines.append(new.rstrip())
    return "\n".join(lines)


def validate(ai_text: str, n_protected: int, original: str, specs=()):
    found = [int(x) for x in PH_RE.findall(ai_text)]
    if found != list(range(1, n_protected + 1)):
        return f"Mã khóa sai. Cần đúng [[P1]]..[[P{n_protected}]] mỗi mã 1 lần, đúng thứ tự; nhận được {found}."
    rest = PH_RE.sub("", ai_text)
    nrest = _norm(rest)
    missing = [sp for sp in specs if re.sub(r"\s", "", sp) not in re.sub(r"\s", "", nrest)]
    if missing:
        return f"Thiếu hoặc sai thông số: {missing}. Phải giữ y nguyên từng số kèm đơn vị."
    allowed = set(NUM_RE.findall(original))
    new_nums = [n for n in NUM_RE.findall(rest) if n not in allowed]
    if new_nums:
        return f"Có con số không có trong bài gốc: {new_nums}. Không được thêm con số."
    low_orig = _norm(original)
    new_kw = [k for k in NEW_PROMO_KW if k in nrest and k not in low_orig]
    if new_kw:
        return f"Có từ ngữ ưu đãi không có trong bài gốc: {new_kw}. Không được thêm."
    for bad in ("http", "www.", "hotline", "0974"):
        if bad in nrest and bad not in low_orig:
            return "Không được tự thêm link/hotline/thông tin liên hệ."
    if len(rest.strip()) < 40:
        return "Nội dung viết lại quá ngắn."
    return None


def unmask(ai_text: str, protected):
    return PH_RE.sub(lambda m: protected[int(m.group(1)) - 1], ai_text)


PROMPT = """Bạn là copywriter giỏi nhất của VinFast Hưng Thịnh Phát – đại lý ủy quyền chính thức (Thái Bình/Hưng Yên).
Nhiệm vụ: VIẾT LẠI HOÀN TOÀN bài đăng fanpage dưới đây thành một bài mới, hay hơn, tự nhiên như người thật viết,
không trùng câu chữ với bài gốc của hãng (để Facebook không coi là nội dung sao chép).

GÓC VIẾT CHO BÀI NÀY: {angle}

YÊU CẦU VĂN PHONG:
- Viết lại toàn bộ thân bài bằng câu chữ mới: đổi cấu trúc câu, đổi thứ tự trình bày, đổi cách diễn đạt. KHÔNG chép lại câu nào của bài gốc (trừ các mã khóa).
- Giọng đại lý: gần gũi, chân thành, chuyên nghiệp, có cảm xúc nhưng không sến, không khẩu hiệu sáo rỗng.
- Câu đầu tiên phải cuốn hút, khác hẳn các câu mở đầu đã dùng gần đây (liệt kê bên dưới). Không mở đầu bằng "Bà con", không lặp lại cấu trúc "...đang nhắm/đang tìm... chưa, ghé ngay...".
- Không cần lần nào cũng nhắc tên tỉnh; nếu nhắc thì tự nhiên, tối đa 1 lần.
- Thông số kỹ thuật: diễn đạt thành LỢI ÍCH cho người dùng; được viết lại câu nhưng PHẢI giữ y nguyên từng con số kèm đơn vị.
- Gạch đầu dòng ngắn gọn, emoji vừa phải (3–6 cái), độ dài tương đương bài gốc.
- Kết bài bằng 1 câu kêu gọi hành động mới mẻ (lái thử, ghé showroom, inbox), không lặp khuôn.
- Hashtag: giữ hashtag dòng xe, thêm #VinFastHungThinhPhat #VinFastThaiBinh.

QUY TẮC BẮT BUỘC (vi phạm sẽ bị loại):
{ph_rule}
- Giữ y nguyên các thông số: {specs}
- TUYỆT ĐỐI không thêm con số, giá, %, ngày tháng, ưu đãi, quà tặng nào không có trong bài gốc.
- Không thêm hotline, địa chỉ, link (hệ thống tự thêm chân trang).
- Chỉ trả về nội dung bài viết, không giải thích.

CÁC CÂU MỞ ĐẦU ĐÃ DÙNG GẦN ĐÂY (KHÔNG được dùng lại hoặc na ná):
{recent}

BÀI GỐC:
<<<
{masked}
>>>"""


_BASE = "https://generativelanguage.googleapis.com/v1beta"


def _list_models():
    r = requests.get(f"{_BASE}/models", headers={"x-goog-api-key": config.GEMINI_API_KEY},
                     params={"pageSize": 200}, timeout=60)
    names = [m["name"].split("/", 1)[1] for m in r.json().get("models", [])
             if "generateContent" in m.get("supportedGenerationMethods", [])]
    bad = ("image", "tts", "live", "audio", "embedding", "robotics", "preview", "exp", "learnlm", "gemma")
    flash = [n for n in names if "flash" in n and not any(b in n for b in bad)]
    # ưu tiên: flash-latest -> flash-lite-latest -> các bản flash mới nhất
    order = [n for n in ("gemini-flash-latest", "gemini-flash-lite-latest") if n in names]
    order += sorted([n for n in flash if n not in order], reverse=True)
    return order or names


_MODEL = None
_RETRY = (429, 500, 502, 503, 504)


def _post(model, body):
    return requests.post(f"{_BASE}/models/{model}:generateContent", json=body,
                         headers={"x-goog-api-key": config.GEMINI_API_KEY}, timeout=90)


def call_gemini(prompt: str) -> str:
    """Gọi Gemini; quá tải thì chờ & thử lại, sau đó đổi sang model dự phòng."""
    global _MODEL
    _MODEL = _MODEL or config.GEMINI_MODEL
    body = {"contents": [{"parts": [{"text": prompt}]}]}
    tried, candidates = [], [_MODEL]
    last_err = None
    while candidates:
        model = candidates.pop(0)
        if model in tried:
            continue
        tried.append(model)
        for wait in (0, 8, 20):
            if wait:
                print(f"[gemini] {model} quá tải, chờ {wait}s rồi thử lại...")
                time.sleep(wait)
            try:
                r = _post(model, body)
            except requests.RequestException as e:
                last_err = f"mạng/timeout: {e}"
                continue
            if r.status_code == 200:
                _MODEL = model
                parts = r.json()["candidates"][0]["content"]["parts"]
                return "".join(p.get("text", "") for p in parts if not p.get("thought")).strip().strip("<>").strip()
            last_err = f"{r.status_code} {r.text[:200]}"
            if r.status_code not in _RETRY:
                break
        print(f"[gemini] {model} lỗi: {last_err}")
        if len(tried) == 1:          # lần đầu lỗi -> nạp danh sách model dự phòng
            try:
                candidates += [m for m in _list_models() if m not in tried][:3]
            except Exception as e:
                print("[gemini] không lấy được danh sách model:", e)
    raise RuntimeError(f"Gemini lỗi: {last_err}")


_OAI = "https://api.openai.com/v1"
_OAI_MODEL = None


def _oai_pick():
    r = requests.get(f"{_OAI}/models", headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"}, timeout=60)
    ids = [m["id"] for m in r.json().get("data", [])]
    bad = ("audio", "realtime", "transcribe", "tts", "search", "image", "codex", "nano", "embedding")
    minis = sorted([i for i in ids if i.startswith("gpt-") and "mini" in i and not any(b in i for b in bad)], reverse=True)
    return minis[0] if minis else "gpt-4o-mini"


def call_openai(prompt: str) -> str:
    """Gọi ChatGPT (OpenAI API). Sai tên model thì tự tìm model 'mini' mới nhất."""
    global _OAI_MODEL
    _OAI_MODEL = _OAI_MODEL or config.OPENAI_MODEL
    hdr = {"Authorization": f"Bearer {config.OPENAI_API_KEY}"}
    last = None
    for attempt, wait in enumerate((0, 8, 20)):
        if wait:
            time.sleep(wait)
        try:
            r = requests.post(f"{_OAI}/chat/completions", headers=hdr, timeout=90,
                              json={"model": _OAI_MODEL, "messages": [{"role": "user", "content": prompt}]})
        except requests.RequestException as e:
            last = f"mạng/timeout: {e}"
            continue
        if r.status_code == 200:
            return r.json()["choices"][0]["message"]["content"].strip().strip("<>").strip()
        last = f"{r.status_code} {r.text[:200]}"
        if r.status_code in (400, 404) and "model" in r.text.lower() and attempt == 0:
            _OAI_MODEL = _oai_pick()
            print(f"[openai] đổi sang model: {_OAI_MODEL}")
            continue
        if r.status_code in (401, 403):
            break  # sai key / chưa nạp tiền -> khỏi thử lại
    raise RuntimeError(f"ChatGPT lỗi: {last}")


def call_ai(prompt: str) -> str:
    """Thử lần lượt các AI theo AI_ORDER; AI nào chưa có key thì bỏ qua."""
    errors = []
    for name in config.AI_ORDER:
        fn, key = {"openai": (call_openai, config.OPENAI_API_KEY),
                   "gemini": (call_gemini, config.GEMINI_API_KEY)}.get(name, (None, None))
        if not fn or not key:
            continue
        try:
            out = fn(prompt)
            print(f"[ai] dùng {name}")
            return out
        except Exception as e:
            print(f"[ai] {name} lỗi: {e}")
            errors.append(f"{name}: {str(e)[:120]}")
    raise RuntimeError(" | ".join(errors) or "Chưa khai báo key AI nào")


def rewrite(original: str, llm=None, tries=3, recent_hooks=()):
    """Trả về (nội_dung, dùng_AI: bool, ghi_chú)."""
    llm = llm or call_ai
    if not original.strip():
        return "", False, "Bài gốc không có chữ."
    masked, protected, specs = mask(original)
    ph_rule = ("- Các mã [[P1]], [[P2]]... là nội dung ưu đãi/chính sách/lưu ý đã khóa. Giữ NGUYÊN mỗi mã "
               "đúng 1 lần, đúng thứ tự, đứng riêng 1 dòng." if protected else
               "- Bài này KHÔNG có mã khóa: tuyệt đối không viết bất kỳ ký hiệu dạng [[P1]], [[P2]] nào.")
    prompt = PROMPT.format(ph_rule=ph_rule, angle=random.choice(ANGLES), specs=", ".join(specs) or "(không có)",
                           recent="\n".join(f"- {h}" for h in recent_hooks) or "(chưa có)",
                           masked=masked)
    err = None
    for _ in range(tries):
        try:
            out = llm(prompt if not err else prompt + f"\n\nLẦN TRƯỚC BỊ LOẠI VÌ: {err} Hãy viết lại cho đúng.")
        except Exception as e:  # lỗi mạng / quota
            err = f"Lỗi gọi AI: {e}"
            continue
        out = _drop_fake_ph(out, len(protected))
        err = validate(out, len(protected), original, specs)
        if not err:
            return (unmask(out, protected), True,
                    f"Viết lại toàn bài; khóa {len(protected)} dòng ưu đãi/chính sách, giữ {len(specs)} thông số.")
    return original, False, f"Dùng NGUYÊN VĂN bài gốc vì AI không đạt kiểm tra ({err})."


def first_line(text: str) -> str:
    for ln in text.splitlines():
        if ln.strip() and not PH_RE.search(ln):
            return ln.strip()[:150]
    return ""


def compose(body: str) -> str:
    return f"{body.strip()}\n\n{config.footer()}"
