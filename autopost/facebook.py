"""Đăng bài lên các fanpage của đại lý qua Meta Graph API chính thức."""
import json
import requests

from . import config


def _g(path):
    return f"https://graph.facebook.com/{config.GRAPH_VERSION}/{path}"


def _check(r):
    data = r.json()
    if "error" in data:
        raise RuntimeError(f"Facebook API: {data['error'].get('message')}")
    return data


def upload_unpublished_photo(page, path):
    """Upload ảnh ẩn (chưa đăng) lên 1 page. Trả về (photo_id, url_xem_trước)."""
    with open(path, "rb") as f:
        r = requests.post(_g(f"{page['id']}/photos"),
                          data={"published": "false", "access_token": page["token"]},
                          files={"source": f}, timeout=120)
    pid = _check(r)["id"]
    info = _check(requests.get(_g(pid), params={"fields": "images", "access_token": page["token"]}, timeout=60))
    imgs = sorted(info.get("images", []), key=lambda x: x.get("width", 0), reverse=True)
    return pid, (imgs[0]["source"] if imgs else "")


def publish(page, message, photo_ids):
    data = {"message": message, "access_token": page["token"]}
    for i, pid in enumerate(photo_ids):
        data[f"attached_media[{i}]"] = json.dumps({"media_fbid": pid})
    post_id = _check(requests.post(_g(f"{page['id']}/feed"), data=data, timeout=120))["id"]
    return post_id, f"https://www.facebook.com/{post_id}"
