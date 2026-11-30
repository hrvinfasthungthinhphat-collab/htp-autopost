"""Zalo Bot Platform (bot.zaloplatforms.com) – gửi bản nháp & nhận lệnh duyệt."""
import re

import requests

from . import config

BASE = "https://bot-api.zaloplatforms.com"


def call(method, payload=None, timeout=60):
    r = requests.post(f"{BASE}/bot{config.ZALO_BOT_TOKEN}/{method}", json=payload or {}, timeout=timeout)
    try:
        return r.json()
    except ValueError:
        return {"ok": False, "description": r.text[:300]}


def _scrub(text):
    """Che token/khóa bí mật trước khi gửi lên Zalo."""
    text = re.sub(r"(token|key|access_token)=[^&\s]+", r"\1=***", text)
    return re.sub(r"apify_api_[A-Za-z0-9]+", "apify_api_***", text)


def send_text(chat_id, text):
    text = _scrub(text or "(trống)")
    chunks, buf = [], ""
    for line in text.split("\n"):
        while len(line) > 1900:
            chunks.append(line[:1900]); line = line[1900:]
        if len(buf) + len(line) + 1 > 1900:
            chunks.append(buf); buf = ""
        buf += line + "\n"
    if buf.strip():
        chunks.append(buf)
    for c in chunks:
        r = call("sendMessage", {"chat_id": str(chat_id), "text": c.rstrip()})
        if not r.get("ok"):
            print("[zalo sendMessage lỗi]", str(r)[:300])


def send_photo(chat_id, url, caption=None):
    p = {"chat_id": str(chat_id), "photo": url}
    if caption:
        p["caption"] = caption[:1900]
    return call("sendPhoto", p)


def broadcast(text):
    for cid in config.ZALO_ADMIN_CHAT_IDS:
        send_text(cid, text)


def _extract(it):
    """Rút chat_id / text / message_id từ 1 update (chấp nhận vài dạng cấu trúc)."""
    it = it or {}
    msg = it.get("message")
    if not msg and isinstance(it.get("result"), dict):
        msg = it["result"].get("message")
    msg = msg or {}
    chat = msg.get("chat") or {}
    sender = msg.get("from") or it.get("sender") or {}
    return {
        "chat_id": str(chat.get("id") or sender.get("id") or ""),
        "text": (msg.get("text") or "").strip(),
        "message_id": str(msg.get("message_id") or msg.get("msg_id") or ""),
        "event": it.get("event_name", ""),
    }


def get_updates(max_rounds=10, wait=10):
    """Lấy tin nhắn mới (long polling). Trả về list dict {chat_id, text, message_id}."""
    out = []
    for _ in range(max_rounds):
        res = call("getUpdates", {"timeout": str(wait)}, timeout=wait + 30)
        print("[zalo getUpdates]", str(res)[:800])
        if not res.get("ok"):
            if res.get("error_code") == 408 and _ < max_rounds - 1 and wait >= 30:
                continue  # chế độ chờ dài: hết 1 lượt thì nghe tiếp
            break
        result = res.get("result")
        items = result if isinstance(result, list) else ([result] if result else [])
        if not items:
            break
        new = 0
        for it in items:
            u = _extract(it)
            if not u["chat_id"] or any(o["message_id"] == u["message_id"] and u["message_id"] for o in out):
                continue
            new += 1
            out.append(u)
        if new == 0:
            break
    print(f"[zalo] nhận {len(out)} tin nhắn")
    return out


def fetch_inbox(since):
    """Đọc tin nhắn từ hộp thư Google Apps Script (webhook). Trả về (list, last_row)."""
    r = requests.get(config.ZALO_INBOX_URL, params={"s": config.ZALO_INBOX_SECRET, "since": since}, timeout=60)
    data = r.json()
    if not data.get("ok"):
        print("[inbox lỗi]", str(data)[:300])
        return [], since
    items = [{"chat_id": i["chat_id"], "text": (i.get("text") or "").strip(),
              "message_id": f"row{i['row']}", "event": ""} for i in data.get("items", [])]
    print(f"[inbox] {len(items)} tin nhắn mới")
    return items, int(data.get("last_row", since))
