"""Kiểm tra cấu hình: chạy bằng workflow 'Kiem tra cau hinh'."""
import json
import requests

from . import config, source, zalo


def line(ok, name, detail=""):
    print(f"{'✅' if ok else '❌'} {name}: {detail}")


def main():
    # Facebook
    if not config.FB_PAGES:
        line(False, "Facebook", "Chưa khai báo secret FB_PAGES")
    for page in config.FB_PAGES:
        try:
            r = requests.get(f"https://graph.facebook.com/{config.GRAPH_VERSION}/me",
                             params={"fields": "id,name", "access_token": page["token"]}, timeout=30).json()
            line(r.get("id") == page["id"], f"Facebook – {page['name']}",
                 f"{r.get('name')} ({r.get('id')})" if "id" in r else r)
        except Exception as e:
            line(False, f"Facebook – {page['name']}", e)
    # Gemini
    try:
        from .rewrite import call_gemini
        line(bool(call_gemini("Trả lời đúng 1 chữ: OK")), "Gemini API", config.GEMINI_MODEL)
    except Exception as e:
        line(False, "Gemini API", e)
    # Zalo
    me = zalo.call("getMe")
    line(me.get("ok"), "Zalo bot", me.get("result") or me)
    for u in zalo.get_updates():
        print(f"   💬 Tin nhắn từ chat_id={u['chat_id']}: {u['text']!r}")
    print(f"   Admin chat IDs đang khai báo: {config.ZALO_ADMIN_CHAT_IDS or '(chưa có)'}")
    # Apify
    try:
        posts, raw = source.fetch_posts()
        line(len(posts) > 0, "Apify – lấy bài VinFast", f"{len(posts)} bài")
        for p in posts:
            print(f"   • {p['time']} | ảnh: {len(p['images'])} | video: {p['is_video']} | {p['text'][:80]!r}")
        config.WORK_DIR.mkdir(exist_ok=True)
        (config.WORK_DIR / "apify_raw.json").write_text(json.dumps(raw, ensure_ascii=False, indent=2), "utf-8")
    except Exception as e:
        line(False, "Apify", e)


if __name__ == "__main__":
    main()
