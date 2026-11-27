"""Đăng bài lên các fanpage của đại lý qua Meta Graph API chính thức."""
import json
import requests

from . import config


def _g(path):
    return f"https://graph.facebook.com/{config.GRAPH_VERSION}/{path}"


class TokenError(RuntimeError):
    """Token Facebook hết hạn / mất quyền -> cần cấp lại, KHÔNG phải lỗi của bài."""


def _check(r):
    data = r.json()
    if "error" in data:
        e = data["error"]
        msg = f"Facebook API: {e.get('message')}"
        low = msg.lower()
        if e.get("code") in (10, 190, 200) or "permission" in low or "access token" in low or "impersonat" in low:
            raise TokenError(msg)
        raise RuntimeError(msg)
    return data


def upload_unpublished_photo(page, path, temporary=False):
    """Upload ảnh ẩn (chưa đăng) lên 1 page. Trả về (photo_id, url_xem_trước).
    temporary=True: bắt buộc khi ảnh dùng cho bài HẸN GIỜ (theo tài liệu Meta)."""
    data = {"published": "false", "access_token": page["token"]}
    if temporary:
        data["temporary"] = "true"
    with open(path, "rb") as f:
        r = requests.post(_g(f"{page['id']}/photos"), data=data, files={"source": f}, timeout=120)
    pid = _check(r)["id"]
    info = _check(requests.get(_g(pid), params={"fields": "images", "access_token": page["token"]}, timeout=60))
    imgs = sorted(info.get("images", []), key=lambda x: x.get("width", 0), reverse=True)
    return pid, (imgs[0]["source"] if imgs else "")


def publish(page, message, photo_ids, when=None):
    """Đăng ngay, hoặc hẹn giờ (when = datetime UTC, cách hiện tại 10 phút – 30 ngày) bằng lịch của Facebook."""
    data = {"message": message, "access_token": page["token"]}
    if when is not None:
        data["published"] = "false"
        data["scheduled_publish_time"] = str(int(when.timestamp()))
        data["unpublished_content_type"] = "SCHEDULED"
    for i, pid in enumerate(photo_ids):
        data[f"attached_media[{i}]"] = json.dumps({"media_fbid": pid})
    post_id = _check(requests.post(_g(f"{page['id']}/feed"), data=data, timeout=120))["id"]
    return post_id, f"https://www.facebook.com/{post_id}"


def post_status(page, post_id):
    """Trạng thái 1 bài: {'is_published': bool} – dùng để kiểm tra bài hẹn giờ đã lên chưa."""
    r = requests.get(_g(post_id), params={"fields": "is_published,scheduled_publish_time",
                                          "access_token": page["token"]}, timeout=60)
    return _check(r)
