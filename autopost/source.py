"""Lấy bài mới từ fanpage VinFast qua Apify."""
import json
import requests

from . import config

IMG_KEYS = ("photo_image", "image", "full_picture", "thumbnail", "photo", "uri", "url", "src")


def fetch_raw():
    url = (f"https://api.apify.com/v2/acts/{config.APIFY_ACTOR}/run-sync-get-dataset-items"
           f"?token={config.APIFY_TOKEN}&timeout=280")
    if config.APIFY_INPUT_JSON:  # cho actor khác có cấu trúc input khác
        tpl = config.APIFY_INPUT_JSON.replace("{URL}", config.SOURCE_PAGE_URL).replace("{LIMIT}", str(config.FETCH_LIMIT))
        payload = json.loads(tpl)
    else:
        payload = {"startUrls": [{"url": config.SOURCE_PAGE_URL}], "resultsLimit": config.FETCH_LIMIT}
    r = requests.post(url, json=payload, timeout=320)
    r.raise_for_status()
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
    for k in ("photo_image", "image", "full_picture"):
        v = m.get(k) if isinstance(m, dict) else None
        v = (v.get("uri") or v.get("url")) if isinstance(v, dict) else v
        if _is_img_url(v):
            return v
    return found[0][1]


def _is_video(item, media):
    if item.get("isVideo") or item.get("is_video") or item.get("video") or item.get("videoUrl"):
        return True
    for m in media:
        if isinstance(m, dict):
            t = str(m.get("__typename", "") or m.get("type", "")).lower()
            if "video" in t:
                return True
    return False


def parse(item):
    media = item.get("media") or item.get("attachments") or item.get("images") or []
    if isinstance(media, dict):
        media = [media]
    images = []
    for m in media:
        u = _img_from_media(m)
        if u and u not in images:
            images.append(u)
    if not images:
        u = _img_from_media({"full_picture": item.get("full_picture"), "image": item.get("image")})
        if u:
            images.append(u)
    pid = item.get("postId") or item.get("post_id") or item.get("id") or item.get("url") or item.get("postUrl")
    return {
        "id": str(pid),
        "url": item.get("url") or item.get("postUrl") or item.get("topLevelUrl") or "",
        "text": (item.get("text") or item.get("message") or item.get("postText") or "").strip(),
        "time": str(item.get("time") or item.get("timestamp") or item.get("date") or ""),
        "images": images[:10],
        "is_video": _is_video(item, media),
    }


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
