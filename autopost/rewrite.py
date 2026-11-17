"""Viết lại nội dung bằng Gemini, KHÓA CỨNG mọi dòng chứa con số / chính sách / ưu đãi.

Cơ chế:
1. Code tách mọi dòng có chữ số hoặc từ khóa chính sách -> thay bằng [[P1]], [[P2]]...
2. AI chỉ được viết lại phần còn lại, phải giữ nguyên các placeholder.
3. Code kiểm tra: đủ placeholder, đúng thứ tự, không có con số/link mới.
4. Code chèn lại NGUYÊN VĂN các dòng gốc. Sai -> thử lại; vẫn sai -> dùng nguyên văn bài gốc.
"""
import re
import requests

from . import config

POLICY_KW = [
    "ưu đãi", "khuyến mại", "khuyến mãi", "miễn phí", "tặng", "giảm", "hỗ trợ", "lãi suất",
    "trả góp", "bảo hành", "áp dụng", "điều kiện", "chính sách", "voucher", "hoàn tiền",
    "trả trước", "đặt cọc", "giá", "quà", "chiết khấu", "thời hạn", "từ ngày", "đến hết",
    "thuê pin", "ưu tiên", "bảo dưỡng", "cam kết", "độc quyền", "duy nhất",
]
NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")
PH_RE = re.compile(r"\[\[P(\d+)\]\]")


def is_protected(line: str) -> bool:
    s = line.strip()
    if not s:
        return False
    if all(tok.startswith("#") for tok in s.split()):   # dòng chỉ có hashtag
        return False
    low = s.lower()
    return bool(re.search(r"\d", s)) or any(k in low for k in POLICY_KW)


def mask(text: str):
    lines, protected, out = text.splitlines(), [], []
    for ln in lines:
        if is_protected(ln):
            protected.append(ln)
            out.append(f"[[P{len(protected)}]]")
        else:
            out.append(ln)
    return "\n".join(out), protected


def validate(ai_text: str, n_protected: int, original: str):
    found = [int(x) for x in PH_RE.findall(ai_text)]
    if found != list(range(1, n_protected + 1)):
        return f"Placeholder sai. Cần đúng [[P1]]..[[P{n_protected}]] mỗi cái 1 lần theo thứ tự, nhận được {found}."
    rest = PH_RE.sub("", ai_text)
    allowed = set(NUM_RE.findall(original))
    new_nums = [n for n in NUM_RE.findall(rest) if n not in allowed]
    if new_nums:
        return f"Có con số không có trong bài gốc: {new_nums}. Không được thêm con số."
    low_orig = original.lower()
    new_kw = [k for k in POLICY_KW if k in rest.lower() and k not in low_orig]
    if new_kw:
        return f"Có từ ngữ chính sách/ưu đãi không có trong bài gốc: {new_kw}. Không được thêm."
    for bad in ("http", "www.", "hotline", "0974"):
        if bad in rest.lower() and bad not in low_orig:
            return "Không được tự thêm link/hotline/thông tin liên hệ."
    if len(rest.strip()) < 10 and n_protected == 0:
        return "Nội dung quá ngắn."
    return None


def unmask(ai_text: str, protected):
    return PH_RE.sub(lambda m: protected[int(m.group(1)) - 1], ai_text)


PROMPT = """Bạn là copywriter của VinFast Hưng Thịnh Phát – đại lý ủy quyền chính thức tại Thái Bình/Hưng Yên.
Viết lại bài đăng fanpage dưới đây để KHÔNG trùng lặp với bài gốc của hãng, giữ nguyên ý.

QUY TẮC BẮT BUỘC:
- Các mã [[P1]], [[P2]]... là nội dung chính sách/số liệu bị khóa. Giữ NGUYÊN mỗi mã đúng 1 lần, đúng thứ tự, mỗi mã đứng riêng 1 dòng. Không sửa, không tách, không bỏ.
- TUYỆT ĐỐI không thêm bất kỳ con số, giá, %, ngày tháng, chính sách, quà tặng nào mới.
- Không thêm hotline, địa chỉ, link (sẽ được thêm tự động).
- Viết 1 câu hook mới hấp dẫn ở đầu bài, giọng gần gũi với khách hàng Thái Bình, chuyên nghiệp, không sến.
- Giữ emoji vừa phải, độ dài tương đương bài gốc. Có thể giữ hoặc viết lại hashtag, thêm #VinFastHungThinhPhat #VinFastThaiBinh.
- Chỉ trả về nội dung bài viết, không giải thích.

BÀI GỐC:
<<<
{masked}
>>>"""


def call_gemini(prompt: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent"
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.8}}
    r = requests.post(url, json=body, timeout=120, headers={"x-goog-api-key": config.GEMINI_API_KEY})
    r.raise_for_status()
    parts = r.json()["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts).strip().strip("<>").strip()


def rewrite(original: str, llm=call_gemini, tries=3):
    """Trả về (nội_dung, dùng_AI: bool, ghi_chú)."""
    if not original.strip():
        return "", False, "Bài gốc không có chữ."
    masked, protected = mask(original)
    prompt = PROMPT.format(masked=masked)
    err = None
    for _ in range(tries):
        try:
            out = llm(prompt if not err else prompt + f"\n\nLẦN TRƯỚC BỊ LỖI: {err} Hãy sửa.")
        except Exception as e:  # lỗi mạng / quota
            err = f"Lỗi gọi AI: {e}"
            continue
        err = validate(out, len(protected), original)
        if not err:
            return unmask(out, protected), True, f"Khóa {len(protected)} dòng số liệu/chính sách."
    return original, False, f"Dùng NGUYÊN VĂN bài gốc vì AI không đạt kiểm tra ({err})."


def compose(body: str) -> str:
    return f"{body.strip()}\n\n{config.footer()}"
