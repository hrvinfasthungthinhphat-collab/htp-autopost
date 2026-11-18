"""Viết lại nội dung bằng Gemini, KHÓA CỨNG mọi dòng chứa con số / chính sách / ưu đãi.

Cơ chế:
1. Code tách mọi dòng có chữ số hoặc từ khóa chính sách -> thay bằng [[P1]], [[P2]]...
2. AI chỉ được viết lại phần còn lại, phải giữ nguyên các placeholder.
3. Code kiểm tra: đủ placeholder, đúng thứ tự, không có con số/link mới.
4. Code chèn lại NGUYÊN VĂN các dòng gốc. Sai -> thử lại; vẫn sai -> dùng nguyên văn bài gốc.
"""
import re
import time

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


def rewrite(original: str, llm=None, tries=3):
    """Trả về (nội_dung, dùng_AI: bool, ghi_chú)."""
    if not original.strip():
        return "", False, "Bài gốc không có chữ."
    llm = llm or call_ai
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
