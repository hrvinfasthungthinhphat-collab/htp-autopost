"""Đăng bài lên các fanpage của đại lý qua Meta Graph API chính thức."""
import json
from pathlib import Path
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


def _gv(path):
    return f"https://graph-video.facebook.com/{config.GRAPH_VERSION}/{path}"


def publish_video(page, path, message, when=None, as_reel=False):
    """Đăng video lên page. as_reel=True: đăng dạng Reels (video dọc 9:16); ngược lại: video thường.
    when: datetime UTC để hẹn giờ. Trả về (id, link, loại)."""
    if as_reel:
        st = _check(requests.post(_g(f"{page['id']}/video_reels"),
                                  data={"upload_phase": "start", "access_token": page["token"]}, timeout=60))
        vid = st["video_id"]
        size = Path(path).stat().st_size
        with open(path, "rb") as f:
            up = requests.post(st.get("upload_url") or f"https://rupload.facebook.com/video-upload/{config.GRAPH_VERSION}/{vid}",
                               headers={"Authorization": f"OAuth {page['token']}", "offset": "0",
                                        "file_size": str(size)}, data=f, timeout=600)
        _check(up)
        data = {"access_token": page["token"], "video_id": vid, "upload_phase": "finish",
                "description": message, "video_state": "PUBLISHED"}
        if when is not None:
            data["video_state"] = "SCHEDULED"
            data["scheduled_publish_time"] = str(int(when.timestamp()))
        _check(requests.post(_g(f"{page['id']}/video_reels"), data=data, timeout=120))
        return vid, f"https://www.facebook.com/reel/{vid}", "reel"
    data = {"description": message, "access_token": page["token"]}
    if when is not None:
        data["published"] = "false"
        data["scheduled_publish_time"] = str(int(when.timestamp()))
        data["unpublished_content_type"] = "SCHEDULED"
    with open(path, "rb") as f:
        r = requests.post(_gv(f"{page['id']}/videos"), data=data, files={"source": f}, timeout=900)
    vid = _check(r)["id"]
    return vid, f"https://www.facebook.com/{page['id']}/videos/{vid}", "video"


def video_published(page, video_id):
    r = requests.get(_g(video_id), params={"fields": "published", "access_token": page["token"]}, timeout=60)
    return bool(_check(r).get("published"))
