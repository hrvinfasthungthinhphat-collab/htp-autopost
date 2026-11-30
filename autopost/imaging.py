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


_TPL = None


def _templates():
    """Mẫu logo VinFast (bản đồ tương phản, không phụ thuộc màu chữ trắng/đen)."""
    global _TPL
    if _TPL is None:
        _TPL = []
        for p in sorted(ASSETS.glob("vf_tpl_*.png")):
            _TPL.append(np.asarray(Image.open(p).convert("L")).astype(np.float32))
    return _TPL


def _contrast(rgb):
    k = min(255, (min(rgb.shape[:2]) // 2) | 1)
    bg = cv2.medianBlur(np.ascontiguousarray(rgb), k).astype(np.int16)
    return np.abs(rgb.astype(np.int16) - bg).max(axis=2).astype(np.float32)


def match_vinfast(rgb, min_score=0.6):
    """So khớp đa tỉ lệ logo 'V  VINFAST' ở góc trên trái. Trả về dict hoặc None."""
    H, W = rgb.shape[:2]
    top = rgb[:int(H * 0.22), :int(W * 0.6)]
    c = cv2.GaussianBlur(_contrast(top), (3, 3), 0)
    best = (0.0, None)
    for t in _templates():
        for tw in np.linspace(W * 0.10, W * 0.42, 40):
            k = tw / t.shape[1]
            th, tw = int(t.shape[0] * k), int(tw)
            if th < 8 or th >= c.shape[0] or tw >= c.shape[1]:
                continue
            tt = cv2.resize(t, (tw, th), interpolation=cv2.INTER_AREA)
            r = cv2.matchTemplate(c, tt, cv2.TM_CCOEFF_NORMED)
            _, mv, _, ml = cv2.minMaxLoc(r)
            if mv > best[0]:
                best = (float(mv), (ml[0], ml[1], tw, th))
    if best[0] < min_score:
        return None
    x, y, w, h = best[1]
    return {"x": x, "y": y, "w": w, "h": h, "score": best[0], "kind": "mau"}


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


def _logo_box(rgb, box):
    """Khung bao trọn logo VinFast (có lề cho viền mờ / bóng đổ)."""
    H, W = rgb.shape[:2]
    x, y, w, h = box
    px, py = int(h * 0.35) + 4, int(h * 0.35) + 4
    return max(0, x - px), max(0, y - py), min(W, x + w + px), min(H, y + h + py)


def _logo_mask(rgb, box):
    x0, y0, x1, y1 = _logo_box(rgb, box)
    m = np.zeros(rgb.shape[:2], np.uint8)
    m[y0:y1, x0:x1] = 1
    return m, (x0, y0, x1, y1)


def _coons_fill(rgb, x0, y0, x1, y1):
    """Lấp khung bằng nội suy 4 cạnh (giữ đúng màu & chuyển màu của nền xung quanh)."""
    H, W = rgb.shape[:2]
    b = 6
    f = rgb.astype(np.float32)
    top = np.median(f[max(0, y0 - b):max(1, y0), x0:x1], axis=0) if y0 > 0 else None
    bot = np.median(f[y1:min(H, y1 + b), x0:x1], axis=0) if y1 < H else None
    lef = np.median(f[y0:y1, max(0, x0 - b):max(1, x0)], axis=1) if x0 > 0 else None
    rig = np.median(f[y0:y1, x1:min(W, x1 + b)], axis=1) if x1 < W else None
    top = top if top is not None else bot
    bot = bot if bot is not None else top
    lef = lef if lef is not None else rig
    rig = rig if rig is not None else lef
    h, w = y1 - y0, x1 - x0
    v = np.linspace(0, 1, h)[:, None, None]
    u = np.linspace(0, 1, w)[None, :, None]
    horiz = lef[:, None, :] * (1 - u) + rig[:, None, :] * u
    vert = top[None, :, :] * (1 - v) + bot[None, :, :] * v
    c00, c01 = (top[0] + lef[0]) / 2, (top[-1] + rig[0]) / 2
    c10, c11 = (bot[0] + lef[-1]) / 2, (bot[-1] + rig[-1]) / 2
    bil = (c00 * (1 - u) * (1 - v) + c01 * u * (1 - v) + c10 * (1 - u) * v + c11 * u * v)
    return (horiz + vert - bil).clip(0, 255)


def _smooth_fill(rgb, x0, y0, x1, y1):
    """Lấp khung bằng nền mượt nối liền mọi điểm viền (bỏ qua chữ nằm sát viền để không kéo vệt)."""
    H, W = rgb.shape[:2]
    bh, bw = y1 - y0, x1 - x0
    pad = max(12, int(bh * 0.6))
    X0, Y0, X1, Y1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
    reg = np.ascontiguousarray(rgb[Y0:Y1, X0:X1])
    m = np.zeros(reg.shape[:2], np.uint8)
    m[y0 - Y0:y1 - Y0, x0 - X0:x1 - X0] = 1
    txt = (_contrast(reg) > 50).astype(np.uint8) & (1 - m)
    M = m | cv2.dilate(txt, np.ones((7, 7), np.uint8))
    k = max(1.0, bw / 140.0)                        # làm nhỏ để nội suy mượt & nhanh
    sw, sh = max(8, int(reg.shape[1] / k)), max(8, int(reg.shape[0] / k))
    small = cv2.resize(reg, (sw, sh), interpolation=cv2.INTER_AREA)
    sm = (cv2.resize(M * 255, (sw, sh), interpolation=cv2.INTER_NEAREST) > 0).astype(np.uint8)
    sm = cv2.dilate(sm, np.ones((3, 3), np.uint8))
    filled = cv2.inpaint(small, sm * 255, 7, cv2.INPAINT_NS)
    filled = cv2.GaussianBlur(filled, (0, 0), 1.5)
    big = cv2.resize(filled, (reg.shape[1], reg.shape[0]), interpolation=cv2.INTER_CUBIC).astype(np.float32)
    return big[y0 - Y0:y1 - Y0, x0 - X0:x1 - X0]


def _erase(rgb, mask, h, force=None, info=None):
    """Xóa logo VinFast.
    - Nền phẳng / chuyển màu: lấp cả khung bằng nội suy 4 cạnh (sạch, không vệt).
    - Nền nhiều chi tiết: chỉ vá các nét logo (giữ họa tiết nền xung quanh)."""
    ys, xs = np.where(mask > 0)
    if not len(ys):
        return rgb
    H, W = rgb.shape[:2]
    x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    bh, bw = y1 - y0, x1 - x0
    # đo độ chi tiết của nền xung quanh khung (bỏ qua chính khung logo)
    g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    hp = np.abs(g - cv2.GaussianBlur(g, (0, 0), 3))
    ring = (cv2.dilate(mask, np.ones((31, 31), np.uint8)) - mask) > 0
    texture = float(np.percentile(hp[ring], 75)) if ring.any() else 0.0
    out = rgb.copy()
    f = np.zeros((bh, bw), np.float32)
    e = max(3, int(min(bh, bw) * 0.04))
    f[e:-e, e:-e] = 1
    a = cv2.GaussianBlur(f, (0, 0), e / 1.5)[..., None]
    reg = rgb[y0:y1, x0:x1].astype(np.float32)
    coons = _smooth_fill(rgb, x0, y0, x1, y1)
    fill = coons
    if force is not None:                      # video: dùng cùng 1 cách lấp cho mọi khung hình (không nhấp nháy)
        if force.get("stroke") is not None:
            return cv2.inpaint(rgb, force["stroke"], max(3, int(h * 0.15)), cv2.INPAINT_TELEA)
        if force.get("sy0") is not None:
            strip = rgb[force["sy0"]:force["sy0"] + bh, x0:x1][::-1].astype(np.float32)
            fill = strip + (coons - cv2.GaussianBlur(strip, (0, 0), max(4, bh / 3)))
        out[y0:y1, x0:x1] = (reg * (1 - a) + fill.clip(0, 255) * a).astype(np.uint8)
        return out
    chosen = None
    if texture >= 1.0:
        # nền nhiều chi tiết: mượn họa tiết từ dải bên dưới/bên trên — chỉ khi dải đó KHÔNG có chữ
        cmap = _contrast(rgb)
        best = None
        for sy0 in (y1, y1 + bh // 2, y0 - bh, y0 - bh - bh // 2):
            sy0 = int(sy0)
            if sy0 < 0 or sy0 + bh > H:
                continue
            txt = float((cmap[sy0:sy0 + bh, x0:x1] > 60).mean())
            if best is None or txt < best[0]:
                best = (txt, sy0)
        if best and best[0] < 0.01:
            chosen = best[1]
            strip = rgb[best[1]:best[1] + bh, x0:x1][::-1].astype(np.float32)
            fill = strip + (coons - cv2.GaussianBlur(strip, (0, 0), max(4, bh / 3)))
        else:
            # không có dải nền sạch: chỉ vá đúng nét logo, giữ nguyên họa tiết cây/nhà xung quanh
            # chỉ lấy nét cùng "chiều sáng" với logo (chữ trắng trên nền tối hoặc ngược lại), bỏ lá cây/vân nền
            top = rgb[: min(H, y1 + 2 * bh), :]
            k = min(255, (min(top.shape[:2]) // 2) | 1)
            bg = cv2.medianBlur(np.ascontiguousarray(top), k).astype(np.int16)
            sd = (top.astype(np.int16) - bg).mean(axis=2)[y0:y1, x0:x1]
            pol = 1 if np.percentile(sd, 97) > -np.percentile(sd, 3) else -1
            sm = np.zeros(mask.shape, np.uint8)
            sm[y0:y1, x0:x1] = (sd * pol > 45).astype(np.uint8)
            n, lab, stt, _ = cv2.connectedComponentsWithStats(sm, 8)
            for j in range(1, n):                      # bỏ chấm nhiễu li ti
                if stt[j][4] < max(4, (h * h) // 400):
                    sm[lab == j] = 0
            d = max(3, int(h * 0.07)) | 1
            sm = cv2.dilate(sm, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d))) * 255
            if info is not None:
                info["sy0"], info["stroke"] = None, sm
            return cv2.inpaint(rgb, sm, max(3, int(h * 0.15)), cv2.INPAINT_TELEA)
    out[y0:y1, x0:x1] = (reg * (1 - a) + fill.clip(0, 255) * a).astype(np.uint8)
    if info is not None:
        info["sy0"] = chosen
    return out


def _busy(fg, x0, y0, x1, y1, margin=0):
    reg = fg[max(0, y0 - margin):y1 + margin, max(0, x0 - margin):x1 + margin]
    return reg.size and reg.mean() > 0.002


def replace_logo(img: Image.Image, logos=None, plan=None):
    """Trả về (ảnh_mới, mức_tin_cậy): 'mau' | 'hinh' | 'khong_thay'.

    Tầng 1: so khớp mẫu logo VinFast thật (chính xác nhất).
    Tầng 2: dò theo hình dạng (dự phòng).
    Tầng 3: không thấy -> đặt logo góc trên trái + cảnh báo.
    Sau khi xóa: kiểm tra còn sót nét logo cũ không -> xóa lần 2.
    """
    dark, light = logos or _load_logos()
    rgb = np.asarray(img.convert("RGB")).copy()
    H, W = rgb.shape[:2]
    ratio = dark.width / dark.height
    found = match_vinfast(rgb)
    if not found:
        f2 = find_vinfast_logo(rgb)
        if f2:
            found = {**f2, "shape": f2["kind"], "kind": "hinh"}
    if found:
        x, y, w, h = found["x"], found["y"], found["w"], found["h"]
        mask, (bx0, by0, bx1, by1) = _logo_mask(rgb, (x, y, w, h))
        if found["kind"] == "hinh" and found.get("mask") is not None:
            mask |= cv2.dilate(found["mask"], np.ones((5, 5), np.uint8))
        einfo = {}
        clean = _erase(rgb, mask, h, info=einfo)
        # kiểm tra sót: còn khớp logo VinFast ở gần chỗ cũ -> xóa thêm lần 2
        again = match_vinfast(clean, min_score=0.55)
        if again and abs(again["x"] - x) < w and abs(again["y"] - y) < 2 * h:
            m2, _ = _logo_mask(clean, (again["x"], again["y"], again["w"], again["h"]))
            clean = _erase(clean, m2, again["h"])
            mask |= m2
        rgb = clean
        # cỡ logo mới: cao ~ 2 lần chiều cao logo VinFast, không vượt quá khoảng trống
        if found["kind"] == "mau":
            lh = int(h * 2.0)
        else:
            lh = int(w * (1.0 if found.get("shape") == "ngang" else 1.7) / ratio)
        ax, ay = x, max(int(H * 0.015), y - int((lh - h) * 0.25))
    else:
        lh = int(W * 0.20 / ratio)
        ax = ay = int(min(W, H) * 0.04)
        mask = np.zeros((H, W), np.uint8)
    # tránh đè nội dung khác (tiêu đề bên dưới / chữ bên phải)
    fg = np.zeros((H, W), np.uint8)
    rows = int(H * 0.45)
    fg[:rows] = (_contrast(rgb[:rows]) > 60).astype(np.uint8)
    fg &= (1 - mask)
    min_h = int(H * 0.04)
    while lh > min_h:
        lw = int(lh * ratio)
        if ax + lw < W and not _busy(fg, ax, ay, ax + lw, ay + lh, margin=int(W * 0.012)):
            break
        lh = int(lh * 0.92)
    lw = int(lh * ratio)
    patch = rgb[ay:ay + lh, ax:ax + lw]
    bright = float(cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY).mean()) if patch.size else 255
    lg = (dark if bright >= 140 else light).resize((lw, lh), Image.LANCZOS)
    out = Image.fromarray(rgb)
    out.paste(lg, (ax, ay), lg)
    if plan is not None:
        plan.update({"found": bool(found), "kind": found["kind"] if found else "khong_thay",
                     "mask": mask if found else None, "h": found["h"] if found else 0,
                     "erase": einfo if found else None, "logo": lg, "ax": ax, "ay": ay,
                     "box": (found["x"], found["y"], found["w"], found["h"]) if found else None})
    return out, (found["kind"] if found else "khong_thay")


def apply_plan(rgb, plan, erase=True):
    """Áp dụng kế hoạch thay logo (tính từ 1 khung hình) cho khung hình khác của video."""
    if erase and plan.get("mask") is not None:
        rgb = _erase(rgb, plan["mask"], plan["h"], force=plan["erase"])
    out = Image.fromarray(rgb)
    out.paste(plan["logo"], (plan["ax"], plan["ay"]), plan["logo"])
    return np.asarray(out)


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
    paths, replaced, sizes, kinds = [], 0, [], []
    for i, u in enumerate(urls):
        r = requests.get(u, headers=UA, timeout=60)
        r.raise_for_status()
        src = Image.open(BytesIO(r.content))
        sizes.append(f"{src.width}×{src.height}")
        print(f"[ảnh] {i + 1}: {src.width}×{src.height}px")
        img, kind = replace_logo(upscale(src), logos)
        print(f"[logo] ảnh {i + 1}: {kind}")
        replaced += kind == "mau"
        kinds.append(kind)
        p = out_dir / f"{tag}_{i + 1}.jpg"
        # chất lượng cao nhất, giữ trọn màu (4:4:4) để chữ trên poster không nhòe
        img.save(p, "JPEG", quality=97, subsampling=0, optimize=True)
        paths.append(p)
    process.last_sizes = sizes
    process.last_kinds = kinds
    return paths, replaced


def download_original(urls, out_dir: Path, tag: str):
    """Tải ảnh gốc (chỉ phóng lên 2048px, KHÔNG thay logo) – phương án dự phòng ANHGOC."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, u in enumerate(urls):
        r = requests.get(u, headers=UA, timeout=60)
        r.raise_for_status()
        p = out_dir / f"{tag}_{i + 1}.jpg"
        upscale(Image.open(BytesIO(r.content))).save(p, "JPEG", quality=97, subsampling=0, optimize=True)
        paths.append(p)
    return paths
