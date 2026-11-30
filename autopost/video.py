"""Xử lý video/Reels: tải MP4, thay logo VinFast -> VinFast | Hưng Thịnh Phát trên MỌI khung hình, giữ nguyên tiếng."""
import json
import subprocess
from pathlib import Path

import numpy as np
import requests
from PIL import Image

from . import config, imaging

UA = imaging.UA


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    d = json.loads(out)
    st = d["streams"][0]
    num, den = st["r_frame_rate"].split("/")
    fps = float(num) / float(den or 1)
    has_audio = bool(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                                     "stream=index", "-of", "csv=p=0", str(path)],
                                    capture_output=True, text=True).stdout.strip())
    return {"w": st["width"], "h": st["height"], "fps": fps if fps > 0 else 30.0,
            "dur": float(d["format"].get("duration", 0)), "audio": has_audio}


def _frame_at(path, t, width):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1",
                          "-vf", f"scale={width}:-2:flags=lanczos", "-f", "image2pipe", "-vcodec", "png", "-"],
                         capture_output=True, check=True).stdout
    from io import BytesIO
    return np.asarray(Image.open(BytesIO(raw)).convert("RGB"))


def target_width(info):
    """Phóng video nhỏ lên tối thiểu 1080px chiều ngang (logo đại lý sắc nét, Facebook nén ít vỡ hơn)."""
    w = info["w"]
    return max(w, 1080) // 2 * 2


def process(src, out_path: Path):
    """Trả về dict: {path, kind, presence, previews:[png paths], info}."""
    info = probe(src)
    W = target_width(info)
    dur = max(info["dur"], 0.5)
    # 1) lập kế hoạch thay logo từ khung hình đầu có logo rõ
    plan, t_plan, H = None, 0.0, None
    for t in (0.5, 1.5, 3.0, dur * 0.5):
        if t >= dur:
            continue
        fr = _frame_at(src, t, W)
        H = fr.shape[0]
        p = {}
        _, kind = imaging.replace_logo(Image.fromarray(fr), plan=p)
        if kind == "mau" or plan is None:
            plan, t_plan = p, t
        if kind == "mau":
            break
    # 2) logo VinFast có mặt ở những đoạn nào (mẫu 2 khung/giây) – đoạn nào không có logo thì không xóa
    presence = []
    if plan["box"]:
        bx, by, bw, bh = plan["box"]
        step = 0.5
        t = 0.0
        while t < dur:
            fr = _frame_at(src, t, W)
            m = imaging.match_vinfast(fr, min_score=0.5)
            ok = bool(m and abs(m["x"] - bx) < bw * 0.3 and abs(m["y"] - by) < bh)
            presence.append((t, ok))
            t += step
    def logo_on(t):
        if not presence:
            return False
        return min(presence, key=lambda p: abs(p[0] - t))[1]

    # 3) xử lý từng khung hình qua ffmpeg (đọc -> sửa -> ghi), giữ nguyên tiếng
    fps = info["fps"]
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(src), "-vf", f"scale={W}:{H}:flags=lanczos",
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    enc_cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
               "-r", f"{fps:.3f}", "-i", "-", "-i", str(src), "-map", "0:v:0"]
    if info["audio"]:
        enc_cmd += ["-map", "1:a:0", "-c:a", "aac", "-b:a", "192k"]
    enc_cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart", "-shortest", str(out_path)]
    enc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE)
    size = W * H * 3
    i, previews, marks = 0, [], {0.15, 0.5, 0.85}
    total = int(dur * fps) or 1
    while True:
        buf = dec.stdout.read(size)
        if len(buf) < size:
            break
        fr = np.frombuffer(buf, np.uint8).reshape(H, W, 3).copy()
        t = i / fps
        fr = imaging.apply_plan(fr, plan, erase=logo_on(t))
        enc.stdin.write(fr.tobytes())
        for mk in list(marks):
            if i >= int(total * mk):
                pp = out_path.with_name(f"{out_path.stem}_prev{len(previews) + 1}.jpg")
                Image.fromarray(fr).save(pp, quality=90)
                previews.append(pp)
                marks.discard(mk)
        i += 1
    dec.wait()
    enc.stdin.close()
    enc.wait()
    if enc.returncode != 0:
        raise RuntimeError("Lỗi khi ghi video (ffmpeg)")
    share = (sum(ok for _, ok in presence) / len(presence)) if presence else 0.0
    return {"path": out_path, "kind": plan["kind"], "presence": share, "previews": previews,
            "info": {**info, "out_w": W, "out_h": H, "frames": i}}


def download(url, path: Path):
    with requests.get(url, headers=UA, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(path, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    return path


def fetch_mp4_url(post_url):
    """Lấy link MP4 (có tiếng, chất lượng cao nhất) của 1 bài video/Reels qua Apify."""
    url = (f"https://api.apify.com/v2/acts/{config.VIDEO_ACTOR}/run-sync-get-dataset-items"
           f"?token={config.APIFY_TOKEN}&timeout=240")
    payload = json.loads(config.VIDEO_INPUT_JSON.replace("{URL}", post_url))
    r = requests.post(url, json=payload, timeout=300)
    r.raise_for_status()
    best = None
    fetch_mp4_url.caption = ""
    for it in r.json() or []:
        if isinstance(it, dict) and not fetch_mp4_url.caption:
            for k in ("description", "caption", "text", "title"):
                v = it.get(k)
                if isinstance(v, str) and len(v.strip()) > 15:
                    fetch_mp4_url.caption = v.strip()
                    break
        for f in (it.get("formats") or []):
            u = f.get("url")
            if not u or str(f.get("ext", "mp4")) != "mp4":
                continue
            score = (bool(f.get("has_audio")), int(f.get("height") or 0))
            if best is None or score > best[0]:
                best = (score, u, it.get("audio_url"))
        for k in ("video_url", "videoUrl", "hd", "hd_url", "playable_url_quality_hd", "playable_url", "sd"):
            u = it.get(k)
            if isinstance(u, str) and u.startswith("http") and best is None:
                best = ((True, 0), u, None)
    if not best:
        raise RuntimeError("Không lấy được link MP4 của video")
    return best[1], (None if best[0][0] else best[2])


def get_video(post_url, out_dir: Path, tag: str):
    """Tải video gốc về máy chạy (ghép tiếng nếu nguồn tách riêng hình/tiếng)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    vurl, aurl = fetch_mp4_url(post_url)
    v = download(vurl, out_dir / f"{tag}_v.mp4")
    if not aurl:
        return v
    a = download(aurl, out_dir / f"{tag}_a.m4a")
    m = out_dir / f"{tag}_src.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(v), "-i", str(a), "-c", "copy",
                    "-map", "0:v:0", "-map", "1:a:0", str(m)], check=True)
    return m
