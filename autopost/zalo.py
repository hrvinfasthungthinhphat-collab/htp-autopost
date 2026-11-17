"""Zalo Bot Platform (bot.zaloplatforms.com) – gửi bản nháp & nhận lệnh duyệt."""
import requests

from . import config

BASE = "https://bot-api.zaloplatforms.com"


def call(method, payload=None, timeout=60):
    r = requests.post(f"{BASE}/bot{config.ZALO_BOT_TOKEN}/{method}", json=payload or {}, timeout=timeout)
    try:
        return r.json()
    except ValueError:
        return {"ok": False, "description": r.text[:300]}


def send_text(chat_id, text):
    text = text or "(trống)"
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
        call("sendMessage", {"chat_id": str(chat_id), "text": c.rstrip()})


def send_photo(chat_id, url, caption=None):
    p = {"chat_id": str(chat_id), "photo": url}
    if caption:
        p["caption"] = caption[:1900]
    return call("sendPhoto", p)


def broadcast(text):
    for cid in config.ZALO_ADMIN_CHAT_IDS:
        send_text(cid, text)


def get_updates(max_rounds=10):
    """Lấy tin nhắn mới (long polling). Trả về list dict {chat_id, text, message_id}."""
    out = []
    for _ in range(max_rounds):
        res = call("getUpdates", {"timeout": "5"}, timeout=30)
        if not res.get("ok"):
            break
        result = res.get("result")
        items = result if isinstance(result, list) else ([result] if result else [])
        if not items:
            break
        new = 0
        for it in items:
            msg = (it or {}).get("message") or {}
            mid = str(msg.get("message_id") or "")
            if any(o["message_id"] == mid for o in out):
                continue
            new += 1
            out.append({
                "chat_id": str((msg.get("chat") or {}).get("id") or (msg.get("from") or {}).get("id") or ""),
                "text": (msg.get("text") or "").strip(),
                "message_id": mid,
                "event": (it or {}).get("event_name", ""),
            })
        if new == 0:
            break
    return out
