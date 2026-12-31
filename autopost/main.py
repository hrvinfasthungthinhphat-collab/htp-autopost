"""Chạy 1 vòng: xử lý lệnh duyệt Zalo -> quét bài mới VinFast -> tạo bản nháp gửi Zalo."""
import json
import os
import re
import traceback
from datetime import datetime, timedelta, timezone

from . import config, facebook, filters, imaging, rewrite, source, store, video, zalo

CMD_RE = re.compile(r"^\s*(ok|duyet|duyệt|huy|hủy|sua|sửa|anhgoc|ảnhgốc|anh goc|ảnh gốc|hen|hẹn|xep|xếp)\s*#?(\d+)\b\s*(.*)$", re.I | re.S)
NOW = datetime.now(timezone.utc)
VN = timedelta(hours=7)


def _vn_day(dt):
    return (dt + VN).strftime("%Y-%m-%d")


def _vn_str(dt):
    return (dt + VN).strftime("%H:%M ngày %d/%m")


def _day_count(st, day):
    return st.setdefault("posts_by_day", {}).get(day, 0)


def _day_inc(st, day):
    d = st.setdefault("posts_by_day", {})
    d[day] = d.get(day, 0) + 1
    for k in sorted(d)[:-10]:
        d.pop(k)


def _post_times(st):
    keep = [t for t in st.setdefault("post_times", [])
            if datetime.fromisoformat(t) > NOW - timedelta(days=2)]
    st["post_times"] = keep
    return [datetime.fromisoformat(t) for t in keep]


WHEN_RE = re.compile(r"(?:(\d{1,2})\s*/\s*(\d{1,2})\s+)?(\d{1,2})\s*(?:[:h]\s*(\d{2})?)?", re.I)


def parse_when(text):
    """'16:30' | '16h30' | '20h' | 'mai 8:00' | '21/11 9h' -> datetime UTC (None nếu không đọc được)."""
    t = text.lower().strip()
    tomorrow = t.startswith("mai") or "ngày mai" in t
    t = t.replace("ngày mai", "").replace("mai", "").strip()
    m = WHEN_RE.search(t)
    if not m:
        return None
    dd, mm, hh, mi = m.group(1), m.group(2), int(m.group(3)), int(m.group(4) or 0)
    if hh > 23 or mi > 59:
        return None
    now_vn = NOW + VN
    if dd and mm:
        base = now_vn.replace(month=int(mm), day=int(dd))
        if base.date() < now_vn.date():
            base = base.replace(year=base.year + 1)
    else:
        base = now_vn + (timedelta(days=1) if tomorrow else timedelta())
    when_vn = base.replace(hour=hh, minute=mi, second=0, microsecond=0)
    if not (dd and mm) and not tomorrow and when_vn <= now_vn + timedelta(minutes=12):
        when_vn += timedelta(days=1)          # giờ đã qua hôm nay -> sang ngày mai
    return when_vn - VN


def next_slot(st):
    """Khung giờ vàng trống gần nhất: cách mọi bài khác >= MIN_GAP_MIN và chưa đủ hạn mức ngày."""
    taken = _post_times(st)
    gap = timedelta(minutes=config.MIN_GAP_MIN)
    now_vn = NOW + VN
    for day in range(0, 4):
        for sl in config.POST_SLOTS:
            hh, mi = [int(x) for x in sl.split(":")]
            when = (now_vn + timedelta(days=day)).replace(hour=hh, minute=mi, second=0, microsecond=0) - VN
            if when < NOW + timedelta(minutes=15):
                continue
            if _day_count(st, _vn_day(when)) >= config.MAX_POSTS_PER_DAY:
                continue
            if all(abs(when - t) >= gap for t in taken):
                return when
    return None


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
                zalo.send_text(cid, f"💰 Apify tháng {u['month']}: ~{u['usd']:.2f}/{config.APIFY_BUDGET_USD:.2f} USD "
                                    f"({u['posts']} bài, {u['photos']} ảnh HD)\n"
                                    f"📝 Bản nháp hôm nay: {d['count']}/{config.MAX_DRAFTS_PER_DAY}\n"
                                    f"📤 Bài đăng hôm nay (kể cả đã hẹn): {_day_count(st, _vn_day(NOW))}/{config.MAX_POSTS_PER_DAY}\n"
                                    f"🕒 Đã hẹn: " + (", ".join(_vn_str(t) for t in sorted(_post_times(st)) if t > NOW) or "không có"))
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
                when = None
                if act in ("hen", "hẹn"):
                    when = parse_when(extra)
                    if not when:
                        zalo.send_text(cid, f"Không đọc được giờ. Ví dụ: HEN {code} 16:30 | HEN {code} 20h | "
                                            f"HEN {code} mai 8:00 | HEN {code} 21/11 9h")
                        continue
                    if when > NOW + timedelta(days=29):
                        zalo.send_text(cid, "Facebook chỉ cho hẹn trong vòng 30 ngày.")
                        continue
                elif act in ("xep", "xếp"):
                    when = next_slot(st)
                    if not when:
                        zalo.send_text(cid, "Không còn khung giờ trống trong 3 ngày tới. Anh dùng HEN để chọn giờ cụ thể.")
                        continue
                day = _vn_day(when or NOW)
                if not item.get("done_pages") and _day_count(st, day) >= config.MAX_POSTS_PER_DAY:
                    zalo.send_text(cid, f"⛔ Ngày {day[8:]}/{day[5:7]} đã đủ {config.MAX_POSTS_PER_DAY} bài (kể cả bài đã hẹn). "
                                        f"Bài #{code} vẫn được giữ – anh dùng XEP {code} hoặc HEN {code} <giờ ngày khác>.")
                    continue
                msg = item["message"]
                use_ids = item.get("photo_ids", {})
                src = item.get("src_images", [])
                is_goc = act in ("anhgoc", "ảnhgốc", "anh goc", "ảnh gốc")
                vfile = None
                if item.get("type") == "video":
                    src = []
                    aid = item.get("asset_goc") if is_goc else item.get("asset_id")
                    config.WORK_DIR.mkdir(parents=True, exist_ok=True)
                    vfile = store.get(aid, config.WORK_DIR / f"pub{code}{'_goc' if is_goc else ''}.mp4")
                age_h = (NOW - datetime.fromisoformat(item["created"])).total_seconds() / 3600
                # Ảnh ẩn trên Facebook bị xóa sau ~24h, và bài HẸN GIỜ bắt buộc ảnh temporary=true
                # -> hẹn giờ / ảnh gốc / bản nháp cũ: tải & xử lý lại ảnh ngay lúc đăng
                fresh = is_goc or when is not None or age_h > 20 or not any(use_ids.values())
                if fresh and src:
                    if is_goc:
                        files = imaging.download_original(src, config.WORK_DIR, f"g{code}")
                    else:
                        files, _ = imaging.process(src, config.WORK_DIR, f"r{code}")
                    use_ids = dict(use_ids)
                    for page in config.FB_PAGES:
                        if page["id"] in item.get("done_pages", []):
                            continue
                        use_ids[page["id"]] = [facebook.upload_unpublished_photo(page, f, temporary=when is not None)[0]
                                               for f in files]
                elif is_goc and not vfile:
                    zalo.send_text(cid, f"Bài #{code} không có ảnh gốc để dùng.")
                    continue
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
                        if vfile:
                            post_id, link, _ = facebook.publish_video(page, vfile, msg, when=when,
                                                                      as_reel=item.get("as_reel", False))
                        else:
                            ids = use_ids.get(page["id"], [])
                            post_id, link = facebook.publish(page, msg, ids, when=when)
                        item.setdefault("done_pages", []).append(page["id"])
                        item.setdefault("post_ids", {})[page["id"]] = post_id
                        lines.append(f"✅ {page['name']}: {link}")
                    except Exception as e:
                        left.append(page["name"])
                        lines.append(f"❌ {page['name']}: {e}")
                if len(lines) > len(left) and not item.get("counted"):
                    _day_inc(st, day)
                    st.setdefault("post_times", []).append((when or NOW).isoformat())
                    item["counted"] = True
                if left:
                    item["message"] = msg
                    lines.append(f"→ Nhắn lại OK {code} để thử đăng lại cho: {', '.join(left)}")
                else:
                    done_item = pending.pop(code)
                    if when:   # ghi lại để kiểm tra sau giờ hẹn bài có thực sự lên không
                        st.setdefault("scheduled", {})[code] = {
                            "when": when.isoformat(), "post_ids": done_item.get("post_ids", {}),
                            "message": msg, "src_images": item.get("src_images", []),
                            "source_url": item.get("source_url", ""),
                            "type": item.get("type", "photo"), "as_reel": item.get("as_reel", False),
                            "asset_id": item.get("asset_id"), "asset_goc": item.get("asset_goc")}
                    elif item.get("type") == "video":   # đã đăng xong -> xóa file tạm
                        store.delete(item.get("asset_id"))
                        store.delete(item.get("asset_goc"))
                head = (f"🕒 Bài #{code} đã HẸN đăng lúc {_vn_str(when)} (Facebook tự đăng, xem ở mục Đã lên lịch của page):"
                        if when else f"Bài #{code}:")
                if not when:
                    recent = [t for t in _post_times(st) if NOW - timedelta(minutes=config.MIN_GAP_MIN) < t < NOW - timedelta(seconds=30)]
                    if recent:
                        head += f"\n(Bài trước đăng cách đây {int((NOW - max(recent)).total_seconds() // 60)} phút – lần sau có thể dùng XEP để giãn lịch)"
                zalo.broadcast(head + "\n" + "\n".join(lines))
        except Exception as e:
            zalo.send_text(cid, f"❌ Lỗi khi đăng #{code}: {e}")


def check_scheduled(st):
    """Sau giờ hẹn 20 phút: hỏi Facebook bài đã lên chưa. Không lên -> báo & đưa bài về chờ duyệt."""
    sched = st.setdefault("scheduled", {})
    pages = {p["id"]: p for p in config.FB_PAGES}
    for code in list(sched):
        it = sched[code]
        when = datetime.fromisoformat(it["when"])
        if NOW < when + timedelta(minutes=20):
            continue
        ok, bad = [], []
        for pid, post_id in it.get("post_ids", {}).items():
            page = pages.get(pid)
            if not page:
                continue
            try:
                if it.get("type") == "video":
                    ok_pub = facebook.video_published(page, post_id)
                else:
                    ok_pub = facebook.post_status(page, post_id).get("is_published")
            except Exception as e:
                ok_pub = False
                print(f"[hẹn giờ] #{code} {page['name']}: {e}")
            (ok if ok_pub else bad).append(page["name"])
        sched.pop(code)
        if bad:
            st.setdefault("pending", {})[code] = {
                "message": it["message"], "src_images": it.get("src_images", []),
                "source_url": it.get("source_url", ""), "photo_ids": {}, "created": NOW.isoformat(),
                "type": it.get("type", "photo"), "as_reel": it.get("as_reel", False),
                "asset_id": it.get("asset_id"), "asset_goc": it.get("asset_goc"),
                "done_pages": [p["id"] for p in config.FB_PAGES if p["name"] in ok]}
            zalo.broadcast(f"⚠️ Bài #{code} hẹn lúc {_vn_str(when)} KHÔNG lên được trên: {', '.join(bad)}.\n"
                           f"Bài đã được đưa lại vào danh sách chờ duyệt – anh nhắn OK {code} để đăng ngay "
                           f"hoặc HEN/XEP {code} để hẹn lại.")
        else:
            zalo.broadcast(f"✅ Bài #{code} hẹn lúc {_vn_str(when)} đã lên đủ {len(ok)} page.")
            if it.get("type") == "video":
                store.delete(it.get("asset_id"))
                store.delete(it.get("asset_goc"))


def restore_drafts(st, codes):
    """Khôi phục bản nháp đã bị lấy ra (vd bài hẹn giờ lỗi) từ lịch sử file state.json trên GitHub."""
    import subprocess
    want = {c.strip().lstrip("#") for c in codes.split(",") if c.strip()}
    found = {}
    try:
        revs = subprocess.run(["git", "rev-list", "-n", "400", "HEAD", "--", "state/state.json"],
                              capture_output=True, text=True, check=True).stdout.split()
    except Exception as e:
        print("[khôi phục] không đọc được lịch sử:", e)
        revs = []
    for rev in revs:
        if want <= set(found):
            break
        try:
            old = json.loads(subprocess.run(["git", "show", f"{rev}:state/state.json"],
                                            capture_output=True, text=True, check=True).stdout)
        except Exception:
            continue
        for c in want - set(found):
            if c in old.get("pending", {}):
                found[c] = old["pending"][c]
    for c, it in found.items():
        st.setdefault("pending", {})[c] = {
            "message": it.get("message", ""), "src_images": it.get("src_images", []),
            "source_url": it.get("source_url", ""), "source_id": it.get("source_id", ""),
            "photo_ids": {}, "created": NOW.isoformat(),
            "type": it.get("type", "photo"), "as_reel": it.get("as_reel", False),
            "asset_id": it.get("asset_id"), "asset_goc": it.get("asset_goc")}
        st.get("scheduled", {}).pop(c, None)
    miss = sorted(want - set(found))
    zalo.broadcast("♻️ Đã khôi phục bản nháp: " + (", ".join(f"#{c}" for c in sorted(found)) or "không có")
                   + (f"\nKhông tìm thấy: {', '.join('#' + c for c in miss)}" if miss else "")
                   + ("\nAnh nhắn OK / HEN / XEP <số> để đăng." if found else ""))


def expire_pending(st):
    pending = st.setdefault("pending", {})
    for code in list(pending):
        created = datetime.fromisoformat(pending[code]["created"])
        if NOW - created > timedelta(hours=config.PENDING_EXPIRE_HOURS):
            it = pending.pop(code)
            if it.get("type") == "video":
                store.delete(it.get("asset_id"))
                store.delete(it.get("asset_goc"))
            zalo.broadcast(f"⌛ Bài #{code} quá {config.PENDING_EXPIRE_HOURS}h không duyệt, đã tự hủy.")


# ---------- 2. Quét bài mới ----------
def in_quiet_hours():
    q = config.QUIET_HOURS.strip()
    if not q or "-" not in q:
        return False
    a, b = (int(x) for x in q.split("-"))
    h = (NOW + VN).hour
    return (a <= h or h < b) if a > b else (a <= h < b)


def apify_ok(st):
    """Chia đều ngân sách Apify thật theo thời gian chu kỳ; vượt nhịp thì tạm hoãn lượt quét."""
    if not config.APIFY_PACING:
        return True
    try:
        used, lim, frac, reset = source.apify_usage()
    except Exception as e:
        print("[apify] không đọc được mức dùng:", str(e)[:200])
        return True
    allowed = lim * 0.92 * frac + 0.35          # dư 0,35 USD cho đầu chu kỳ / lấy theo link
    print(f"[apify] đã dùng {used:.2f}/{lim:.2f} USD, chu kỳ qua {frac * 100:.0f}% -> mức cho phép {allowed:.2f}")
    if used >= lim * 0.97:
        day = _vn_day(NOW)
        if st.get("apify_warned") != day:
            zalo.broadcast(f"💰 Apify đã dùng {used:.2f}/{lim:.2f} USD – tạm dừng quét đến "
                           f"{(reset + VN).strftime('%d/%m')} (chu kỳ mới). Lệnh duyệt trên Zalo vẫn dùng bình thường.")
            st["apify_warned"] = day
        return False
    return used <= allowed


def due_for_fetch(st):
    if in_quiet_hours():
        return False
    last = st.get("last_fetch")
    return not last or NOW - datetime.fromisoformat(last) >= timedelta(minutes=config.FETCH_INTERVAL_MIN - 10)


def _collage(paths, out_path, width=1080):
    """Ghép nhiều ảnh xem trước thành 1 ảnh (tiết kiệm hạn mức tin nhắn Zalo)."""
    from PIL import Image
    ims = [Image.open(x).convert("RGB") for x in paths[:6]]
    if len(ims) == 1:
        ims[0].save(out_path, quality=88)
        return out_path
    cols = 2 if len(ims) <= 4 else 3
    rows = -(-len(ims) // cols)
    cell = width // cols
    tiles = []
    for im in ims:
        h = int(im.height * cell / im.width)
        tiles.append(im.resize((cell, h)))
    row_h = [max(t.height for t in tiles[r * cols:(r + 1) * cols]) for r in range(rows)]
    sheet = Image.new("RGB", (cell * cols, sum(row_h)), "white")
    y = 0
    for r in range(rows):
        for c, t in enumerate(tiles[r * cols:(r + 1) * cols]):
            sheet.paste(t, (c * cell, y))
        y += row_h[r]
    sheet.save(out_path, quality=85)
    return out_path


def _cmd_line(code):
    return (f"👉 OK {code} | HUY {code} | XEP {code} | HEN {code} 16:30 | "
            f"SUA {code} <nội dung> | ANHGOC {code}  (gõ HELP để xem giải thích)")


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
        if len(files) > 1:
            try:
                col = _collage(files, config.WORK_DIR / f"p{code}_collage.jpg")
                preview_urls = [facebook.upload_unpublished_photo(config.FB_PAGES[0], col)[1]]
            except Exception as e:
                print("[zalo] không ghép được ảnh xem trước:", e)
                preview_urls = preview_urls[:1]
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
        for url in preview_urls[:1]:
            zalo.send_photo(cid, url, f"#{code} – {len(files) if post['images'] else 0} ảnh")
        zalo.send_text(cid, f"📝 BẢN NHÁP #{code}" + (f" ({post['why']})" if post.get('why') else "") + f"\nNguồn: {post['url']}\n{'🤖 ' if used_ai else '⚠️ '}{note}{logo_note}\n"
                            f"━━━━━━━━━━━━\n{message}\n━━━━━━━━━━━━\n{_cmd_line(code)}")


def make_video_draft(st, post):
    code = str(st.get("next_code", 1))
    work = config.WORK_DIR
    work.mkdir(parents=True, exist_ok=True)
    src = video.get_video(post["url"], work, f"v{code}")
    if not (post.get("text") or "").strip():
        post["text"] = getattr(video.fetch_mp4_url, "caption", "") or ""
    info = video.probe(src)
    if info["dur"] > config.VIDEO_MAX_SEC:
        zalo.broadcast(f"🎬 Bỏ qua video dài {int(info['dur'])} giây (giới hạn {config.VIDEO_MAX_SEC}s):\n{post['url']}")
        return False
    st["next_code"] = int(code) + 1
    if config.VIDEO_REPLACE_LOGO:
        res = video.process(src, work / f"v{code}_out.mp4")
    else:
        res = video.keep_original(src, work, f"v{code}")
    as_reel = res["info"]["out_h"] / res["info"]["out_w"] >= 1.7     # dọc 9:16 -> đăng Reels
    asset_id = store.put(res["path"], f"draft-{code}.mp4")
    asset_goc = store.put(src, f"draft-{code}-goc.mp4") if config.VIDEO_REPLACE_LOGO else asset_id
    page0 = config.FB_PAGES[0]
    try:
        prev = [_collage(res["previews"], config.WORK_DIR / f"v{code}_collage.jpg")] if res["previews"] else []
    except Exception as e:
        print("[zalo] không ghép được khung hình:", e)
        prev = res["previews"][:1]
    previews = [facebook.upload_unpublished_photo(page0, p)[1] for p in prev]
    recent = st.setdefault("recent_hooks", [])
    if (post.get("text") or "").strip():
        body, used_ai, note = rewrite.rewrite(post["text"], recent_hooks=recent[-8:])
    else:
        body, used_ai, note = "", False, f"Không lấy được caption gốc – gõ SUA {code} <nội dung> để tự viết caption"
    if used_ai:
        recent.append(rewrite.first_line(body))
        st["recent_hooks"] = recent[-8:]
    message = rewrite.compose(body) if body else rewrite.compose("").strip()
    st["pending"][code] = {
        "type": "video", "as_reel": as_reel, "asset_id": asset_id, "asset_goc": asset_goc,
        "source_id": post["id"], "source_url": post["url"], "message": message,
        "photo_ids": {}, "src_images": [], "created": NOW.isoformat(),
    }
    inf = res["info"]
    if res["kind"] == "goc":
        lnote = "🎞 Giữ nguyên video gốc VinFast (không thay logo)"
    elif res["kind"] == "mau" and res["presence"] >= 0.9:
        lnote = f"✅ Logo: đã thay trên toàn bộ video ({int(res['presence'] * 100)}% khung hình có logo VinFast)"
    elif res["kind"] == "mau":
        lnote = (f"⚠️ Logo VinFast chỉ có ở {int(res['presence'] * 100)}% thời lượng – đã thay ở các đoạn đó, "
                 f"anh xem kỹ ảnh xem trước")
    else:
        lnote = f"⚠️ Không khớp mẫu logo VinFast trong video – anh kiểm tra kỹ. Lỗi: ANHGOC {code} để đăng video gốc"
    for cid in config.ZALO_ADMIN_CHAT_IDS:
        for url in previews[:1]:
            zalo.send_photo(cid, url, f"🎬 #{code} – khung hình đầu / giữa / cuối")
        zalo.send_text(cid, f"🎬 BẢN NHÁP VIDEO #{code}" + (f" ({post['why']})" if post.get('why') else "")
                            + f"\nNguồn: {post['url']}\n{'🤖 ' if used_ai else '⚠️ '}{note}\n{lnote}\n"
                            f"📐 {inf['out_w']}×{inf['out_h']}, {inf['dur']:.0f} giây → đăng dạng "
                            f"{'REELS' if as_reel else 'VIDEO'}\n━━━━━━━━━━━━\n{message}\n━━━━━━━━━━━━\n{_cmd_line(code)}")
    return True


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
    if not apify_ok(st):
        st["last_fetch"] = NOW.isoformat()
        print("[apify] đang dùng nhanh hơn nhịp cho phép -> hoãn lượt quét này")
        return
    try:
        posts, raw = source.fetch_posts()
    except Exception as e:
        msg = str(e)
        print("[apify] lỗi khi quét:", msg[:500])
        st["last_fetch"] = NOW.isoformat()          # không thử lại liên tục mỗi 30 phút
        day = _vn_day(NOW)
        if st.get("apify_warned") != day:            # báo Zalo tối đa 1 lần/ngày
            hint = ""
            if "403" in msg or "402" in msg or "limit" in msg.lower():
                hint = ("\n👉 Thường do hết 5 USD miễn phí tháng này của Apify. Vào console.apify.com → "
                        "Billing để xem; tài khoản sẽ tự mở lại khi sang chu kỳ mới (hoặc nạp thêm).")
            zalo.broadcast(f"⚠️ Không quét được page VinFast (Apify lỗi).{hint}\nChi tiết: {msg[:300]}")
            st["apify_warned"] = day
        return
    st.pop("apify_warned", None)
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
                if not config.VIDEO_ENABLED:
                    zalo.broadcast(f"🎬 VinFast vừa đăng bài VIDEO (chưa bật xử lý video):\n{post['url']}")
                elif make_video_draft(st, post):
                    d["count"] += 1
                    u["usd"] = round(u["usd"] + (0 if getattr(video.get_video, "via", "") == "yt-dlp" else config.PRICE_VIDEO), 4)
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
            "HEN 12 16:30 → hẹn giờ đăng bài #12 (HEN 12 20h | HEN 12 mai 8:00 | HEN 12 21/11 9h)\n"
            "XEP 12 → tự xếp bài #12 vào khung giờ vàng trống gần nhất\n"
            "LIST → xem các bài đang chờ duyệt\n"
            "CHIPHI → xem chi phí Apify tháng này & số bản nháp hôm nay")


def fetch_link(st, link):
    """Tạo bản nháp từ đúng 1 link bài (nhập ở ô 'post_url' khi Run workflow)."""
    link = link.strip()
    print(f"[link] tạo bản nháp từ: {link}")
    post = source.fetch_single(link) or {}
    is_video = post.get("is_video") or any(k in link for k in ("/reel/", "/videos/", "/watch", "fb.watch",
                                                                "/share/v/", "/share/r/"))
    if not is_video and not post.get("images"):
        is_video = True        # không đọc được bài (vd Apify tạm dừng) -> thử tải như video
    post.setdefault("url", link)
    post["url"] = post.get("url") or link
    post.setdefault("text", "")
    post.setdefault("images", [])
    post["id"] = post.get("id") or link
    post["why"] = "lấy theo link"
    try:
        if is_video:
            ok = make_video_draft(st, post)
            u = _usage(st)
            u["usd"] = round(u["usd"] + config.PRICE_POST + (0 if getattr(video.get_video, "via", "") == "yt-dlp" else config.PRICE_VIDEO), 4)
        elif post.get("images"):
            u = _usage(st)
            u["usd"] = round(u["usd"] + config.PRICE_POST, 4)
            make_draft(st, post)
            ok = True
        else:
            ok = False
            zalo.broadcast(f"❌ Link này không có ảnh/video để tạo bản nháp:\n{link}")
        if ok and post["id"] not in st.setdefault("seen", []):
            st["seen"].append(post["id"])
    except facebook.TokenError as e:
        zalo.broadcast(f"🔑 Token Facebook lỗi, chưa tạo được bản nháp: {e}")
    except Exception as e:
        print("[link] lỗi:", repr(e))
        zalo.broadcast(f"❌ Lỗi tạo bản nháp từ link:\n{link}\n{str(e)[:400]}")


def main():
    st = load_state()
    st.setdefault("pending", {})
    old = st.get("posts_day")              # chuyển bộ đếm cũ sang bộ đếm theo ngày
    if old and old.get("day") and old["day"] not in st.setdefault("posts_by_day", {}):
        st["posts_by_day"][old["day"]] = old.get("count", 0)
    try:
        if os.environ.get("REDO_CODES", "").strip():
            restore_drafts(st, os.environ["REDO_CODES"])
        handle_zalo(st)
        if os.environ.get("POST_URL", "").strip():
            fetch_link(st, os.environ["POST_URL"])
        check_scheduled(st)
        expire_pending(st)
        if config.ZALO_ADMIN_CHAT_IDS and (due_for_fetch(st) or os.environ.get("FORCE_FETCH") == "1"):
            fetch_new(st)
        else:
            print(f"[apify] chưa đến giờ quét (lần trước: {st.get('last_fetch')}, đã khởi động: {st.get('bootstrapped')})")
    finally:
        save_state(st)


if __name__ == "__main__":
    main()
