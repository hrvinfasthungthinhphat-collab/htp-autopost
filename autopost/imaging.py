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
    fg = (diff > 32).astype(np.uint8)
    # nối các chữ cái thành 1 khối theo chiều ngang
    kx = max(3, int(W * 0.018))
    blob = cv2.dilate(fg, cv2.getStructuringElement(cv2.MORPH_RECT, (kx, max(3, kx // 3))))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(blob, 8)
    comps = [i for i in range(1, n)
             if stats[i][4] >= 4 and stats[i][0] > 1 and stats[i][1] > 1
             and stats[i][1] < H * 0.11 and stats[i][3] < H * 0.09]
    # gộp các mảnh (chữ V + từng chữ cái giãn cách) cùng hàng, đứng gần nhau thành nhóm
    parent = {i: i for i in comps}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a in comps:
        ax, ay, aw, ah, _ = stats[a]
        for b in comps:
            if b <= a:
                continue
            bx, by, bw, bh, _ = stats[b]
            overlap = min(ay + ah, by + bh) - max(ay, by)
            gap = max(bx - (ax + aw), ax - (bx + bw))
            if overlap > 0.3 * min(ah, bh) and gap < 2.5 * max(ah, bh):
                parent[root(a)] = root(b)
    groups = {}
    for i in comps:
        groups.setdefault(root(i), []).append(i)
    best = None
    for members in groups.values():
        x = min(stats[i][0] for i in members)
        y = min(stats[i][1] for i in members)
        w = max(stats[i][0] + stats[i][2] for i in members) - x
        h = max(stats[i][1] + stats[i][3] for i in members) - y
        if w < W * 0.06 or w > W * 0.45 or h < H * 0.008 or h > H * 0.09:
            continue
        if w / max(h, 1) < 2.2:          # logo VinFast nằm ngang
            continue
        if x > W * 0.15 or y > H * 0.10:  # sát góc trên trái
            continue
        if best is None or x + y < best[0]:
            best = (x + y, x, y, w, h, members)
    if not best:
        return None
    _, x, y, w, h, keep = best
    # quét tiếp theo hàng chữ: logo VinFast có chữ giãn cách rộng, có thể bị tách khối
    y0b, y1b = max(0, y - h // 4), min(rh, y + h + h // 4)
    cols = fg[y0b:y1b].any(axis=0)
    max_gap = int(2.5 * h)
    end, gap, cx = x + w, 0, x + w
    while cx < rw and gap <= max_gap:
        if cols[cx]:
            end, gap = cx + 1, 0
        else:
            gap += 1
        cx += 1
    start, gap, cx = x, 0, x - 1
    while cx > 1 and gap <= max_gap:
        if cols[cx]:
            start, gap = cx, 0
        else:
            gap += 1
        cx -= 1
    if end - start <= W * 0.45:
        x, w = start, end - start
    mask = np.zeros_like(fg)
    mask[y0b:y1b, x:x + w] = fg[y0b:y1b, x:x + w]
    mask |= (np.isin(lab, keep) & (fg > 0)).astype(np.uint8)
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
