"""Tải ảnh gốc, XÓA logo VinFast ở góc trên trái và đặt logo VinFast | Hưng Thịnh Phát vào đúng chỗ đó.

Nhận được 2 kiểu logo VinFast:
- Dạng NGANG:  [V] V I N F A S T          (thường gặp trên poster dọc)
- Dạng ĐỨNG :   [V]
                VINFAST                    (thường gặp trên ảnh ngang)
Logo mới được co theo cỡ logo gốc và không lấn sang nội dung bên cạnh.
"""
from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
import requests
from PIL import Image, ImageFilter

from . import config

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
ASSETS = config.ROOT / "assets"


def _load_logos():
    dark = Image.open(ASSETS / "logo_dark.png").convert("RGBA")    # chữ đen – nền sáng
    light = Image.open(ASSETS / "logo_light.png").convert("RGBA")  # chữ trắng – nền tối
    return dark, light


def _foreground(rgb, rows):
    """Mặt nạ các điểm nổi bật (chữ/biểu tượng) so với nền ở vùng phía trên ảnh."""
    top = rgb[:rows]
    k = max(31, min(rows, rgb.shape[1]) // 3)
    k = min(k, 255)
    k = k if k % 2 else k - 1
    bg = cv2.medianBlur(top, k).astype(np.int16)
    diff = np.abs(top.astype(np.int16) - bg).max(axis=2)
    return (diff > 32).astype(np.uint8)


def _row_runs(mask_rows):
    runs, on = 0, False
    for v in mask_rows:
        if v and not on:
            runs += 1
        on = bool(v)
    return runs


def find_vinfast_logo(rgb: np.ndarray, fg=None):
    """Trả về dict {x,y,w,h,kind,mask} hoặc None."""
    H, W = rgb.shape[:2]
    rows = int(H * 0.35)
    fg = _foreground(rgb, rows) if fg is None else fg
    kx = max(3, int(W * 0.012))
    blob = cv2.dilate(fg, cv2.getStructuringElement(cv2.MORPH_RECT, (kx, max(3, kx // 2))))
    n, lab, st, _ = cv2.connectedComponentsWithStats(blob, 8)
    comps = [i for i in range(1, n)
             if st[i][4] >= 4 and st[i][0] > 1 and st[i][1] > 1
             and st[i][0] < W * 0.40 and st[i][1] < H * 0.30 and st[i][3] < H * 0.22]
    parent = {i: i for i in comps}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a in comps:
        ax, ay, aw, ah, _ = st[a]
        for b in comps:
            if b <= a:
                continue
            bx, by, bw, bh, _ = st[b]
            v_overlap = min(ay + ah, by + bh) - max(ay, by)
            h_gap = max(bx - (ax + aw), ax - (bx + bw))
            h_overlap = min(ax + aw, bx + bw) - max(ax, bx)
            v_gap = max(by - (ay + ah), ay - (by + bh))
            small = max(ah, bh) <= H * 0.09          # chỉ gộp ngang các chữ/biểu tượng nhỏ
            same_row = v_overlap > 0.3 * min(ah, bh) and (
                (small and h_gap < 2.5 * max(ah, bh)) or h_gap < 0.1 * min(ah, bh))
            stacked = h_overlap > 0.8 * min(aw, bw) and v_gap < 0.4 * max(ah, bh)
            if same_row or stacked:
                parent[root(a)] = root(b)
    groups = {}
    for i in comps:
        groups.setdefault(root(i), []).append(i)

    best = None
    for members in groups.values():
        x = min(st[i][0] for i in members)
        y = min(st[i][1] for i in members)
        w = max(st[i][0] + st[i][2] for i in members) - x
        h = max(st[i][1] + st[i][3] for i in members) - y
        if x > W * 0.15 or y > H * 0.12 or w < W * 0.05 or w > W * 0.45:
            continue
        gm = np.isin(lab[y:y + h, x:x + w], members) & (fg[y:y + h, x:x + w] > 0)
        ratio = w / max(h, 1)
        if ratio >= 2.2 and H * 0.008 <= h <= H * 0.09:
            kind = "ngang"
        elif 0.6 <= ratio < 2.2 and H * 0.05 <= h <= H * 0.32 and _row_runs(gm.any(axis=1)) >= 2:
            kind = "dung"
        else:
            continue
        if best is None or x + y < best[0]:
            best = (x + y, x, y, w, h, members, kind)
    if not best:
        return None
    _, x, y, w, h, keep, kind = best

    y0b, y1b = max(0, y - h // 6), min(rows, y + h + h // 6)
    if kind == "ngang":   # quét tiếp theo hàng chữ (chữ giãn cách rộng)
        cols = fg[y0b:y1b].any(axis=0)
        max_gap = int(2.5 * h)
        end, gap, cx = x + w, 0, x + w
        while cx < W and gap <= max_gap:
            if cols[cx]:
                end, gap = cx + 1, 0
            else:
                gap += 1
            cx += 1
        if end - x <= W * 0.45:
            w = end - x
    mask = np.zeros((H, W), np.uint8)
    mask[y0b:y1b, x:x + w] = fg[y0b:y1b, x:x + w]
    return {"x": x, "y": y, "w": w, "h": h, "kind": kind, "mask": mask}


def _free_width(fg, ax, ay, lh, W, ignore):
    """Bề rộng trống từ ax sang phải (không đụng chữ/hình khác) trong dải [ay, ay+lh]."""
    band = fg[max(0, ay):ay + lh].copy()
    if ignore is not None:
        band &= (1 - ignore[max(0, ay):ay + lh])
    cols = band[:, ax:].any(axis=0)
    hit = np.argmax(cols) if cols.any() else len(cols)
    return int(hit - W * 0.015)


def replace_logo(img: Image.Image, logos=None):
    """Trả về (ảnh_mới, đã_thay_logo_gốc: bool)."""
    dark, light = logos or _load_logos()
    rgb = np.asarray(img.convert("RGB")).copy()
    H, W = rgb.shape[:2]
    rows = int(H * 0.35)
    fg_top = _foreground(rgb, rows)
    fg = np.zeros((H, W), np.uint8)
    fg[:rows] = fg_top
    found = find_vinfast_logo(rgb, fg_top)
    ratio = dark.width / dark.height
    logo_mask = None
    if found:
        x, y, w, h, kind = found["x"], found["y"], found["w"], found["h"], found["kind"]
        logo_mask = found["mask"]
        pad = max(2, int(W * 0.004))
        m = cv2.dilate(logo_mask * 255, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (pad * 2 + 1, pad * 2 + 1)))
        rgb = cv2.inpaint(rgb, m, max(3, pad * 2), cv2.INPAINT_TELEA)
        logo_mask = (m > 0).astype(np.uint8)
        lw = int(w * (1.0 if kind == "ngang" else 1.7))
        ax = x
        lh = int(lw / ratio)
        ay = y if kind == "ngang" else max(int(H * 0.02), y + (h - lh) // 2)
    else:
        lw = int(W * 0.20)
        ax = ay = int(min(W, H) * 0.04)
        lh = int(lw / ratio)
    # không lấn sang tiêu đề / nội dung bên phải
    free = _free_width(fg, ax, ay, lh, W, logo_mask)
    lw = max(int(W * 0.12), min(lw, free))
    lh = int(lw / ratio)
    patch = rgb[ay:ay + lh, ax:ax + lw]
    bright = float(cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY).mean()) if patch.size else 255
    lg = (dark if bright >= 140 else light).resize((lw, lh), Image.LANCZOS)
    out = Image.fromarray(rgb)
    out.paste(lg, (ax, ay), lg)
    return out, bool(found)


TARGET = 2048  # Facebook giữ chất lượng tốt nhất với ảnh cạnh dài 2048px


def upscale(img: Image.Image) -> Image.Image:
    """Phóng ảnh nhỏ lên 2048px + làm nét nhẹ để Facebook nén ít vỡ hơn."""
    img = img.convert("RGB")
    long_side = max(img.size)
    if long_side >= TARGET:
        return img
    k = TARGET / long_side
    big = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS)
    return big.filter(ImageFilter.UnsharpMask(radius=1.6, percent=70, threshold=2))


def process(urls, out_dir: Path, tag: str):
    """Trả về (danh_sách_file, số_ảnh_đã_thay_được_logo_gốc)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    logos = _load_logos()
    paths, replaced, sizes = [], 0, []
    for i, u in enumerate(urls):
        r = requests.get(u, headers=UA, timeout=60)
        r.raise_for_status()
        src = Image.open(BytesIO(r.content))
        sizes.append(f"{src.width}×{src.height}")
        print(f"[ảnh] {i + 1}: {src.width}×{src.height}px")
        img, ok = replace_logo(upscale(src), logos)
        replaced += ok
        p = out_dir / f"{tag}_{i + 1}.jpg"
        # chất lượng cao nhất, giữ trọn màu (4:4:4) để chữ trên poster không nhòe
        img.save(p, "JPEG", quality=97, subsampling=0, optimize=True)
        paths.append(p)
    process.last_sizes = sizes
    return paths, replaced
