"""Tải ảnh gốc, XÓA logo VinFast ở góc trên trái và đặt logo VinFast | Hưng Thịnh Phát vào đúng chỗ đó."""
from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
import requests
from PIL import Image

from . import config

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
ASSETS = config.ROOT / "assets"


def _load_logos():
    dark = Image.open(ASSETS / "logo_dark.png").convert("RGBA")    # chữ đen – nền sáng
    light = Image.open(ASSETS / "logo_light.png").convert("RGBA")  # chữ trắng – nền tối
    return dark, light


def find_vinfast_logo(rgb: np.ndarray):
    """Tìm khối logo VinFast ở góc trên trái. Trả về (x, y, w, h, mask) hoặc None."""
    H, W = rgb.shape[:2]
    rh, rw = int(H * 0.13), int(W * 0.48)
    roi = rgb[:rh, :rw].astype(np.int16)
    gray = cv2.cvtColor(rgb[:rh, :rw], cv2.COLOR_RGB2GRAY).astype(np.int16)
    # nền ước lượng bằng làm mờ rất mạnh -> điểm khác biệt rõ là chữ/biểu tượng
    k = max(31, (min(rh, rw) // 3) | 1)
    bg = cv2.medianBlur(rgb[:rh, :rw], min(k, 255) if min(k, 255) % 2 else min(k, 255) - 1).astype(np.int16)
    diff = np.abs(roi - bg).max(axis=2)
    fg = (diff > 45).astype(np.uint8)
    # nối các chữ cái thành 1 khối theo chiều ngang
    kx = max(3, int(W * 0.018))
    blob = cv2.dilate(fg, cv2.getStructuringElement(cv2.MORPH_RECT, (kx, max(3, kx // 3))))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(blob, 8)
    best = None
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if x <= 1 or y <= 1:
            continue
        if w < W * 0.06 or w > W * 0.42 or h < H * 0.008 or h > H * 0.09:
            continue
        if w / max(h, 1) < 2.2:          # logo VinFast nằm ngang: rộng gấp nhiều lần cao
            continue
        if x > W * 0.15 or y > H * 0.10:  # phải nằm sát góc trên trái
            continue
        score = x + y
        if best is None or score < best[0]:
            best = (score, x, y, w, h, i)
    if not best:
        return None
    _, x, y, w, h, i = best
    keep = [i]
    # gộp biểu tượng chữ V (và các mảnh khác) nằm cùng hàng, sát bên trái/phải khối chữ
    changed = True
    while changed:
        changed = False
        for j in range(1, n):
            if j in keep:
                continue
            jx, jy, jw, jh, ja = stats[j]
            if ja < 4 or jh > H * 0.1 or jx <= 1 or jy <= 1:   # bỏ mảnh dính mép ảnh
                continue
            overlap = min(y + h, jy + jh) - max(y, jy)
            gap = max(jx - (x + w), x - (jx + jw))
            if overlap > -0.3 * h and gap < 2.5 * max(h, jh) and jy < H * 0.11:
                keep.append(j)
                nx, ny = min(x, jx), min(y, jy)
                w, h = max(x + w, jx + jw) - nx, max(y + h, jy + jh) - ny
                x, y = nx, ny
                changed = True
    mask = (np.isin(lab, keep) & (fg > 0)).astype(np.uint8)
    full = np.zeros((H, W), np.uint8)
    full[:rh, :rw] = mask
    return x, y, w, h, full


def replace_logo(img: Image.Image, logos=None):
    """Trả về (ảnh_mới, đã_thay_logo_gốc: bool)."""
    dark, light = logos or _load_logos()
    rgb = np.asarray(img.convert("RGB")).copy()
    H, W = rgb.shape[:2]
    found = find_vinfast_logo(rgb)
    lw = int(W * config.LOGO_WIDTH_RATIO)
    if found:
        x, y, w, h, mask = found
        pad = max(2, int(W * 0.004))
        m = cv2.dilate(mask * 255, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (pad * 2 + 1, pad * 2 + 1)))
        rgb = cv2.inpaint(rgb, m, max(3, pad * 2), cv2.INPAINT_TELEA)
        lw = max(lw, int(w * 1.0))
        ax, ay = x, y
    else:
        ax = ay = int(min(W, H) * 0.04)
    lg = None
    lh = 0
    # chọn bản chữ đen/trắng theo độ sáng nền tại vị trí đặt logo
    lh = int(dark.height * lw / dark.width)
    patch = rgb[ay:ay + lh, ax:ax + lw]
    bright = float(cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY).mean()) if patch.size else 255
    lg = (dark if bright >= 140 else light).resize((lw, lh), Image.LANCZOS)
    out = Image.fromarray(rgb)
    out.paste(lg, (ax, ay), lg)
    return out, bool(found)


def process(urls, out_dir: Path, tag: str):
    """Trả về (danh_sách_file, số_ảnh_đã_thay_được_logo_gốc)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    logos = _load_logos()
    paths, replaced = [], 0
    for i, u in enumerate(urls):
        r = requests.get(u, headers=UA, timeout=60)
        r.raise_for_status()
        img, ok = replace_logo(Image.open(BytesIO(r.content)), logos)
        replaced += ok
        p = out_dir / f"{tag}_{i + 1}.jpg"
        img.save(p, "JPEG", quality=93)
        paths.append(p)
    return paths, replaced
