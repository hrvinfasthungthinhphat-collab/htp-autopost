"""Lấy bài mới từ fanpage VinFast qua Apify."""
import json
import re

import requests

from . import config

IMG_KEYS = ("viewer_image", "viewer_image_uri", "imageUrl", "image", "photo_image", "full_picture",
            "photo", "uri", "url", "src", "thumbnail")
ID_RE = re.compile(r"(?:fbid=|/photos?/(?:[^/?]+/)*?|story_fbid=|/p/)(\d{8,})")


def fetch_raw():
    url = (f"https://api.apify.com/v2/acts/{config.APIFY_ACTOR}/run-sync-get-dataset-items"
           f"?token={config.APIFY_TOKEN}&timeout=280")
    if config.APIFY_INPUT_JSON:  # cho actor khác có cấu trúc input khác
        tpl = config.APIFY_INPUT_JSON.replace("{URL}", config.SOURCE_PAGE_URL).replace("{LIMIT}", str(config.FETCH_LIMIT))
        payload = json.loads(tpl)
    else:
        payload = {"startUrls": [{"url": config.SOURCE_PAGE_URL}], "resultsLimit": config.FETCH_LIMIT}
    r = requests.post(url, json=payload, timeout=320)
    if r.status_code >= 400:
        raise RuntimeError(f"Apify HTTP {r.status_code}: {r.text[:300]}")
    data = r.json()
    return data if isinstance(data, list) else []


def _is_img_url(s):
    if not isinstance(s, str) or not s.startswith("http"):
        return False
    low = s.lower()
    return "fbcdn" in low or any(ext in low.split("?")[0] for ext in (".jpg", ".jpeg", ".png", ".webp"))


def _candidates(m, out):
    """Gom mọi URL ảnh (kèm kích thước nếu có) trong 1 phần tử media."""
    if isinstance(m, str):
        if _is_img_url(m):
            out.append((0, m))
        return
    if isinstance(m, list):
        for v in m:
            _candidates(v, out)
        return
    if not isinstance(m, dict):
        return
    uri = m.get("uri") or m.get("url") or m.get("src")
    if _is_img_url(uri):
        size = int(m.get("width") or 0) * int(m.get("height") or 0) or int(m.get("width") or 0)
        out.append((size, uri))
    for k, v in m.items():
        if k in ("uri", "url", "src"):
            continue
        if "profile" in k.lower() or "avatar" in k.lower():
            continue
        if isinstance(v, (dict, list)) or (isinstance(v, str) and _is_img_url(v)):
            _candidates(v, out)


def _img_from_media(m):
    """Lấy URL ảnh ĐỘ PHÂN GIẢI CAO NHẤT của 1 phần tử media."""
    found = []
    _candidates(m, found)
    if not found:
        return None
    # ưu tiên ảnh có kích thước lớn nhất; nếu không có kích thước thì ưu tiên photo_image/image
    found.sort(key=lambda t: t[0], reverse=True)
    if found[0][0] > 0:
        return found[0][1]
    for k in ("viewer_image_uri", "viewer_image", "imageUrl", "image", "photo_image", "full_picture"):
        v = m.get(k) if isinstance(m, dict) else None
        v = (v.get("uri") or v.get("url")) if isinstance(v, dict) else v
        if _is_img_url(v):
            return v
    return found[0][1]


def _photo_id(m):
    """Mã ảnh Facebook (fbid) của 1 phần tử media hoặc 1 dòng kết quả lấy ảnh."""
    if not isinstance(m, dict):
        return ""
    for k in ("photo_id", "photoId", "id", "fbid"):
        v = str(m.get(k) or "")
        if v.isdigit() and len(v) >= 8:
            return v
    for k in ("url", "photoUrl", "facebookUrl", "link", "permalink"):
        mm = ID_RE.search(str(m.get(k) or ""))
        if mm:
            return mm.group(1)
    return ""


def fetch_hd_map():
    """Lấy ảnh mới nhất của page bằng công cụ lấy ảnh -> {mã_ảnh: url_độ_phân_giải_cao}."""
    url = (f"https://api.apify.com/v2/acts/{config.PHOTO_ACTOR}/run-sync-get-dataset-items"
           f"?token={config.APIFY_TOKEN}&timeout=280")
    if config.PHOTO_INPUT_JSON:
        payload = json.loads(config.PHOTO_INPUT_JSON.replace("{URL}", config.SOURCE_PAGE_URL)
                             .replace("{LIMIT}", str(config.PHOTO_LIMIT)))
    else:
        payload = {"startUrls": [{"url": config.SOURCE_PAGE_URL}], "resultsLimit": config.PHOTO_LIMIT}
    r = requests.post(url, json=payload, timeout=320)
    r.raise_for_status()
    hd = {}
    for it in r.json() or []:
        if not isinstance(it, dict) or it.get("error"):
            continue
        pid, img = _photo_id(it), _img_from_media(it)
        if pid and img:
            hd[pid] = img
    print(f"[ảnh HD] lấy được {len(hd)} ảnh gốc")
    fetch_hd_map.last_count = len(r.json() or [])
    return hd


def upgrade_images(posts):
    """Trả về số ảnh đã gọi công cụ lấy ảnh (để tính chi phí)."""
    """Thay ảnh thu nhỏ bằng ảnh gốc độ phân giải cao (nếu tìm được)."""
    need = [p for p in posts if p["images"] and not p["is_video"]]
    if not need:
        return 0
    try:
        hd = fetch_hd_map()
    except Exception as e:
        print("[ảnh HD] lỗi, dùng ảnh thường:", e)
        return config.PHOTO_LIMIT
    for p in need:
        n = 0
        for i, pid in enumerate(p.get("photo_ids", [])):
            if pid and pid in hd:
                p["images"][i] = hd[pid]
                n += 1
        p["hd"] = f"{n}/{len(p['images'])}"
        print(f"[ảnh HD] bài {p['id']}: đổi được {p['hd']} ảnh")
    return getattr(fetch_hd_map, "last_count", config.PHOTO_LIMIT)


def _is_video(item, media):
    if item.get("isVideo") or item.get("is_video") or item.get("video") or item.get("videoUrl"):
        return True
    for m in media:
        if isinstance(m, dict):
            t = str(m.get("__typename", "") or m.get("type", "")).lower()
            if "video" in t:
                return True
    return False


def _as_text(v):
    """Nội dung bài có thể là chuỗi hoặc object {text: ...} tùy công cụ."""
    if isinstance(v, dict):
        v = v.get("text") or v.get("message") or ""
    return v.strip() if isinstance(v, str) else ""


def parse(item):
    media = item.get("media") or item.get("attachments") or item.get("images") or []
    if isinstance(media, dict):
        media = [media]
    images, photo_ids = [], []
    for m in media:
        u = _img_from_media(m)
        if u and u not in images:
            images.append(u)
            photo_ids.append(_photo_id(m))
    if not images:
        u = _img_from_media({"full_picture": item.get("full_picture"), "image": item.get("image")})
        if u:
            images.append(u)
    pid = item.get("postId") or item.get("post_id") or item.get("id") or item.get("url") or item.get("postUrl")
    return {
        "id": str(pid),
        "url": item.get("url") or item.get("postUrl") or item.get("topLevelUrl") or "",
        "text": _as_text(item.get("text") or item.get("message") or item.get("postText")),
        "time": str(item.get("time") or item.get("timestamp") or item.get("date") or ""),
        "images": images[:10],
        "photo_ids": photo_ids[:10],
        "is_video": _is_video(item, media),
    }


def apify_usage():
    """Mức dùng thật của Apify trong chu kỳ: (đã dùng USD, giới hạn USD, % thời gian chu kỳ đã qua, ngày reset)."""
    r = requests.get("https://api.apify.com/v2/users/me/limits", params={"token": config.APIFY_TOKEN}, timeout=30)
    r.raise_for_status()
    d = r.json().get("data", {})
    used = float(d.get("current", {}).get("monthlyUsageUsd") or 0)
    lim = float(d.get("limits", {}).get("maxMonthlyUsageUsd") or 5)
    cyc = d.get("monthlyUsageCycle", {})
    from datetime import datetime, timezone
    a = datetime.fromisoformat(cyc["startAt"].replace("Z", "+00:00"))
    b = datetime.fromisoformat(cyc["endAt"].replace("Z", "+00:00"))
    now = datetime.now(timezone.utc)
    frac = min(1.0, max(0.0, (now - a) / (b - a)))
    return used, lim, frac, b


def fetch_single(post_url):
    """Lấy nội dung 1 bài cụ thể theo link (dùng khi chạy thủ công với ô post_url)."""
    url = (f"https://api.apify.com/v2/acts/{config.APIFY_ACTOR}/run-sync-get-dataset-items"
           f"?token={config.APIFY_TOKEN}&timeout=200")
    try:
        r = requests.post(url, json={"startUrls": [{"url": post_url}], "resultsLimit": 1}, timeout=240)
        r.raise_for_status()
        for it in r.json() or []:
            if isinstance(it, dict) and not it.get("error"):
                p = parse(it)
                if not p["url"]:
                    p["url"] = post_url
                return p
    except Exception as e:
        print("[link] không đọc được nội dung bài:", e)
    return None


def fetch_posts():
    raw = fetch_raw()
    posts = [parse(it) for it in raw if isinstance(it, dict) and not it.get("error")]
    posts = [p for p in posts if p["id"] and p["id"] != "None"]
    # Cũ trước, mới sau
    if all(p["time"] for p in posts):
        posts.sort(key=lambda p: p["time"])
    else:
        posts.reverse()
    return posts, raw


if __name__ == "__main__":
    ps, raw = fetch_posts()
    print(json.dumps(ps, ensure_ascii=False, indent=2))
