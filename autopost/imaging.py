"""Tải ảnh gốc và chèn logo VinFast | Hưng Thịnh Phát."""
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image

from . import config

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}


def add_logo(img: Image.Image, logo: Image.Image, position=None, ratio=None) -> Image.Image:
    position = position or config.LOGO_POSITION
    ratio = ratio or config.LOGO_WIDTH_RATIO
    img = img.convert("RGB")
    W, H = img.size
    lw = max(120, int(W * ratio))
    lh = int(logo.height * lw / logo.width)
    lg = logo.resize((lw, lh), Image.LANCZOS)
    m = int(min(W, H) * 0.03)
    x = m if "left" in position else W - lw - m
    y = m if "top" in position else H - lh - m
    img.paste(lg, (x, y), lg)
    return img


def process(urls, out_dir: Path, tag: str):
    out_dir.mkdir(parents=True, exist_ok=True)
    logo = Image.open(config.LOGO_PATH).convert("RGBA")
    paths = []
    for i, u in enumerate(urls):
        r = requests.get(u, headers=UA, timeout=60)
        r.raise_for_status()
        img = add_logo(Image.open(BytesIO(r.content)), logo)
        p = out_dir / f"{tag}_{i + 1}.jpg"
        img.save(p, "JPEG", quality=92)
        paths.append(p)
    return paths
