"""Chạy 1 vòng: xử lý lệnh duyệt Zalo -> quét bài mới VinFast -> tạo bản nháp gửi Zalo."""
import json
import os
import re
import traceback
from datetime import datetime, timedelta, timezone

from . import config, facebook, filters, imaging, rewrite, source, zalo

CMD_RE = re.compile(r"^\s*(ok|duyet|duyệt|huy|hủy|sua|sửa|anhgoc|ảnhgốc|anh goc|ảnh gốc)\s*#?(\d+)\b\s*(.*)$", re.I | re.S)
NOW = datetime.now(timezone.utc)


def load_state():
    if config.STATE_PATH.exists():
        return json.loads(config.STATE_PATH.read_text(encoding="utf-8"))
    return {}


def save_state(st):
    st["seen"] = st.get("seen", [])[-300:]
    st["zalo_done"] = st.get("zalo_done", [])[-500:]
    config.STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.STATE_PATH.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------- 1. Lệnh duyệt từ Zalo ----------
def handle_zalo(st):
    pending = st.setdefault("pending", {})
    done = st.setdefault("zalo_done", [])
    if config.ZALO_INBOX_URL:
        updates, last = zalo.fetch_inbox(st.get("inbox_since", 1))
        st["inbox_since"] = last
    else:
        # Không có hộp thư webhook -> long polling (chỉ nhận tin gửi đúng lúc đang chạy)
        updates = zalo.get_updates(max_rounds=3, wait=30) if not config.ZALO_ADMIN_CHAT_IDS else zalo.get_updates()
    for u in updates:
        if u["message_id"] and u["message_id"] in done:
            continue
        done.append(u["message_id"])
        cid, text = u["chat_id"], u["text"]
        if not config.ZALO_ADMIN_CHAT_IDS:
            if config.ZALO_INBOX_URL:
                continue  # Apps Script đã tự trả lời Chat ID
            zalo.send_text(cid, f"Chat ID của bạn: {cid}\nHãy lưu số này vào secret ZALO_ADMIN_CHAT_IDS.")
            continue
        if cid not in config.ZALO_ADMIN_CHAT_IDS:
            continue
        m = CMD_RE.match(text)
        if not m:
            if text.lower() in ("help", "huongdan", "hướng dẫn", "?"):
                zalo.send_text(cid, help_text())
            elif text.lower() in ("chiphi", "chi phi", "chi phí", "cost"):
                u = _usage(st)
                d = _drafts_today(st)
                pd = _posts_today(st)
                zalo.send_text(cid, f"💰 Apify tháng {u['month']}: ~{u['usd']:.2f}/{config.APIFY_BUDGET_USD:.2f} USD "
                                    f"({u['posts']} bài, {u['photos']} ảnh HD)\n"
                                    f"📝 Bản nháp hôm nay: {d['count']}/{config.MAX_DRAFTS_PER_DAY}\n"
                                    f"📤 Bài đã đăng hôm nay: {pd['count']}/{config.MAX_POSTS_PER_DAY}")
            elif text.lower() in ("list", "ds", "danh sach", "danh sách"):
                zalo.send_text(cid, "Bài chờ duyệt: " + (", ".join(f"#{k}" for k in pending) or "không có"))
            continue
        act, code, extra = m.group(1).lower(), m.group(2), m.group(3).strip()
        item = pending.get(code)
        if not item:
            zalo.send_text(cid, f"Không tìm thấy bài #{code} (đã xử lý hoặc hết hạn).")
            continue
        try:
            if act in ("huy", "hủy"):
                pending.pop(code)
                zalo.broadcast(f"🗑 Đã hủy bài #{code}.")
            else:
                pd = _posts_today(st)
                if not item.get("done_pages") and pd["count"] >= config.MAX_POSTS_PER_DAY:
                    zalo.send_text(cid, f"⛔ Hôm nay đã đăng đủ {config.MAX_POSTS_PER_DAY} bài. Bài #{code} vẫn được giữ, "
                                        f"anh nhắn lại OK {code} vào ngày mai (bài chờ tối đa {config.PENDING_EXPIRE_HOURS}h).")
                    continue
                msg = item["message"]
                use_ids = item.get("photo_ids", {})
                if act in ("anhgoc", "ảnhgốc", "anh goc", "ảnh gốc"):
                    # phương án dự phòng: đăng ẢNH GỐC của VinFast (không thay logo)
                    src = item.get("src_images", [])
                    if not src:
                        zalo.send_text(cid, f"Bài #{code} không có ảnh gốc để dùng.")
                        continue
                    files = imaging.download_original(src, config.WORK_DIR, f"g{code}")
                    use_ids = {}
                    for page in config.FB_PAGES:
                        if page["id"] in item.get("done_pages", []):
                            continue
                        use_ids[page["id"]] = [facebook.upload_unpublished_photo(page, f)[0] for f in files]
                    item["photo_ids"] = {**item.get("photo_ids", {}), **use_ids}
                    use_ids = item["photo_ids"]
                if act in ("sua", "sửa"):
                    if not extra:
                        zalo.send_text(cid, f"Cú pháp: SUA {code} <nội dung mới>")
                        continue
                    msg = extra if "0974 489 876" in extra else rewrite.compose(extra)
                lines, left = [], []
                for page in config.FB_PAGES:
                    if page["id"] in item.get("done_pages", []):
                        continue
                    try:
                        ids = use_ids.get(page["id"], [])
                        _, link = facebook.publish(page, msg, ids)
                        item.setdefault("done_pages", []).append(page["id"])
                        lines.append(f"✅ {page['name']}: {link}")
                    except Exception as e:
                        left.append(page["name"])
                        lines.append(f"❌ {page['name']}: {e}")
                if len(lines) > len(left) and not item.get("counted"):
                    pd["count"] += 1
                    item["counted"] = True
                if left:
                    item["message"] = msg
                    lines.append(f"→ Nhắn lại OK {code} để thử đăng lại cho: {', '.join(left)}")
                else:
                    pending.pop(code)
                zalo.broadcast(f"Bài #{code}:\n" + "\n".join(lines))
        except Exception as e:
            zalo.send_text(cid, f"❌ Lỗi khi đăng #{code}: {e}")


def expire_pending(st):
    pending = st.setdefault("pending", {})
    for code in list(pending):
        created = datetime.fromisoformat(pending[code]["created"])
        if NOW - created > timedelta(hours=config.PENDING_EXPIRE_HOURS):
            pending.pop(code)
            zalo.broadcast(f"⌛ Bài #{code} quá {config.PENDING_EXPIRE_HOURS}h không duyệt, đã tự hủy.")


# ---------- 2. Quét bài mới ----------
def due_for_fetch(st):
    last = st.get("last_fetch")
    return not last or NOW - datetime.fromisoformat(last) >= timedelta(minutes=config.FETCH_INTERVAL_MIN - 10)


def make_draft(st, post):
    code = str(st.get("next_code", 1))
    st["next_code"] = int(code) + 1
    photo_ids, preview_urls, logo_note = {}, [], ""
    if post["images"]:
        files, replaced = imaging.process(post["images"], config.WORK_DIR, f"p{code}")
        logo_note = "\n🖼 Ảnh gốc: " + ", ".join(getattr(imaging.process, "last_sizes", []))
        if post.get("hd"):
            logo_note += f" (ảnh HD: {post['hd']})"
        kinds = getattr(imaging.process, "last_kinds", [])
        if kinds and all(k == "mau" for k in kinds):
            logo_note += "\n✅ Logo: đã nhận đúng logo VinFast gốc và thay thế"
        else:
            bad = [str(i + 1) for i, k in enumerate(kinds) if k != "mau"]
            logo_note += (f"\n⚠️ Logo ảnh {', '.join(bad)}: không khớp mẫu logo VinFast "
                          f"({'dò theo hình dạng' if 'hinh' in kinds else 'không tìm thấy, đặt ở góc trên trái'})"
                          f" – anh kiểm tra kỹ ảnh. Nếu lỗi: ANHGOC {code} để đăng ảnh gốc, hoặc HUY {code}.")
        for n, page in enumerate(config.FB_PAGES):
            photo_ids[page["id"]] = []
            for f in files:
                pid, url = facebook.upload_unpublished_photo(page, f)
                photo_ids[page["id"]].append(pid)
                if n == 0:
                    preview_urls.append(url)
    recent = st.setdefault("recent_hooks", [])
    body, used_ai, note = rewrite.rewrite(post["text"], recent_hooks=recent[-8:])
    if used_ai:
        recent.append(rewrite.first_line(body))
        st["recent_hooks"] = recent[-8:]
    message = rewrite.compose(body)
    st["pending"][code] = {
        "source_id": post["id"], "source_url": post["url"], "message": message,
        "photo_ids": photo_ids, "src_images": post.get("images", []), "created": NOW.isoformat(),
    }
    for cid in config.ZALO_ADMIN_CHAT_IDS:
        for i, url in enumerate(preview_urls):
            zalo.send_photo(cid, url, f"#{code} – ảnh {i + 1}/{len(preview_urls)}")
        zalo.send_text(cid, f"📝 BẢN NHÁP #{code}" + (f" ({post['why']})" if post.get('why') else "") + f"\nNguồn: {post['url']}\n{'🤖 ' if used_ai else '⚠️ '}{note}{logo_note}\n"
                            f"━━━━━━━━━━━━\n{message}")
        zalo.send_text(cid, f"👉 Trả lời:\nOK {code}  → đăng lên {len(config.FB_PAGES)} page\nHUY {code}  → bỏ bài\n"
                            f"SUA {code} <nội dung mới>  → đăng bản anh sửa\n"
                            f"ANHGOC {code}  → đăng với ẢNH GỐC VinFast (khi ảnh thay logo bị lỗi)")


def _usage(st):
    month = NOW.strftime("%Y-%m")
    u = st.setdefault("usage", {})
    if u.get("month") != month:
        u.clear()
        u.update({"month": month, "usd": 0.0, "posts": 0, "photos": 0, "warned": False})
    return u


def _posts_today(st):
    day = (NOW + timedelta(hours=7)).strftime("%Y-%m-%d")   # theo giờ Việt Nam
    d = st.setdefault("posts_day", {})
    if d.get("day") != day:
        d.clear()
        d.update({"day": day, "count": 0})
    return d


def _drafts_today(st):
    day = (NOW + timedelta(hours=7)).strftime("%Y-%m-%d")   # theo giờ Việt Nam
    d = st.setdefault("drafts_day", {})
    if d.get("day") != day:
        d.clear()
        d.update({"day": day, "count": 0})
    return d


def fetch_new(st):
    u = _usage(st)
    if u["usd"] >= config.APIFY_BUDGET_USD:
        if not u.get("warned"):
            zalo.broadcast(f"💰 Đã dùng ~{u['usd']:.2f}/{config.APIFY_BUDGET_USD:.2f} USD Apify tháng này. "
                           f"Tạm dừng quét bài đến đầu tháng sau để không vượt ngân sách.")
            u["warned"] = True
        print(f"[ngân sách] hết ngân sách tháng ({u['usd']:.2f} USD) -> bỏ qua quét")
        return
    posts, raw = source.fetch_posts()
    u["posts"] += len(raw)
    u["usd"] = round(u["usd"] + len(raw) * config.PRICE_POST, 4)
    print(f"[apify] nhận {len(raw)} bản ghi, đọc được {len(posts)} bài")
    for p in posts:
        print(f"   • {p['id']} | ảnh: {len(p['images'])} | video: {p['is_video']} | {p['text'][:60]!r}")
    st["last_fetch"] = NOW.isoformat()
    seen = st.setdefault("seen", [])
    fails = st.setdefault("fails", {})
    if not st.get("bootstrapped"):
        seen.extend(p["id"] for p in posts if p["id"] not in seen)
        st["bootstrapped"] = True
        zalo.broadcast(f"🚀 Hệ thống đã khởi động. Bỏ qua {len(posts)} bài cũ, từ giờ bài mới của VinFast "
                       f"sẽ được gửi về đây để duyệt.\nGõ HELP để xem lệnh.")
        return
    new_posts = [p for p in posts if p["id"] not in seen]
    # lọc: chỉ làm bài xe + ưu đãi/thông số (bài ưu tiên xếp trước)
    new_posts, dropped = filters.pick(new_posts)
    for p in dropped:
        seen.append(p["id"])
    if dropped:
        zalo.broadcast("🔎 Bỏ qua bài không thuộc nhóm xe/ưu đãi:\n" +
                       "\n".join(f"• {p['why']}: {p['url']}" for p in dropped))
    # giới hạn số bản nháp mỗi ngày
    d = _drafts_today(st)
    room = max(0, config.MAX_DRAFTS_PER_DAY - d["count"])
    todo, over = new_posts[:room], new_posts[room:]
    for p in over:
        seen.append(p["id"])
    if over:
        zalo.broadcast(f"⏸ Đã đủ {config.MAX_DRAFTS_PER_DAY} bản nháp hôm nay, bỏ qua {len(over)} bài mới "
                       f"(anh tự xem nếu cần):\n" + "\n".join(p["url"] for p in over))
    photos = source.upgrade_images(todo) or 0
    u["photos"] += photos
    u["usd"] = round(u["usd"] + photos * config.PRICE_PHOTO, 4)
    print(f"[ngân sách] tháng {u['month']}: ~{u['usd']:.2f}/{config.APIFY_BUDGET_USD:.2f} USD")
    for post in todo:
        try:
            if post["is_video"]:
                zalo.broadcast(f"🎬 VinFast vừa đăng bài VIDEO (chưa hỗ trợ tự động):\n{post['url']}")
            elif not post["text"] and not post["images"]:
                pass
            else:
                make_draft(st, post)
                d["count"] += 1
                st["token_warned"] = False
            seen.append(post["id"])
            fails.pop(post["id"], None)
        except facebook.TokenError as e:
            # lỗi token: giữ bài lại (không tính lần lỗi), báo 1 lần rồi dừng xử lý lượt này
            if not st.get("token_warned"):
                zalo.broadcast("🔑 Token Facebook đã mất quyền đăng bài nên chưa tạo được bản nháp.\n"
                               f"Chi tiết: {e}\nAnh cấp lại token (FB_PAGES) – bài sẽ được xử lý lại tự động.")
                st["token_warned"] = True
            break
        except Exception as e:
            traceback.print_exc()
            fails[post["id"]] = fails.get(post["id"], 0) + 1
            if fails[post["id"]] >= 3:
                seen.append(post["id"])
                fails.pop(post["id"], None)
                zalo.broadcast(f"❌ Bỏ qua bài sau 3 lần lỗi: {post['url']}\n{e}")


def help_text():
    return ("📖 LỆNH:\nOK 12 → đăng bài #12\nHUY 12 → hủy bài #12\n"
            "SUA 12 <nội dung> → đăng với nội dung anh viết (tự thêm chân trang nếu thiếu)\n"
            "ANHGOC 12 → đăng bài #12 với ảnh gốc VinFast (dùng khi ảnh thay logo bị lỗi)\n"
            "LIST → xem các bài đang chờ duyệt\n"
            "CHIPHI → xem chi phí Apify tháng này & số bản nháp hôm nay")


def main():
    st = load_state()
    st.setdefault("pending", {})
    try:
        handle_zalo(st)
        expire_pending(st)
        if config.ZALO_ADMIN_CHAT_IDS and (due_for_fetch(st) or os.environ.get("FORCE_FETCH") == "1"):
            fetch_new(st)
        else:
            print(f"[apify] chưa đến giờ quét (lần trước: {st.get('last_fetch')}, đã khởi động: {st.get('bootstrapped')})")
    finally:
        save_state(st)


if __name__ == "__main__":
    main()
