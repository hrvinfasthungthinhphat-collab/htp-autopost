"""Lưu tạm file video của bản nháp trên GitHub Releases (repo riêng tư) để đăng sau, kể cả ngày hôm sau.

Máy chạy GitHub Actions bị xóa sạch sau mỗi lần chạy, và link video gốc của Facebook hết hạn sau vài giờ,
nên video đã thay logo được cất vào 1 release tên "video-drafts" và xóa khi đã đăng xong / hết hạn.
"""
import os
from pathlib import Path

import requests

API = "https://api.github.com"
TAG = "video-drafts"


def _h(extra=None):
    h = {"Authorization": f"Bearer {os.environ.get('GH_TOKEN', '')}", "Accept": "application/vnd.github+json"}
    if extra:
        h.update(extra)
    return h


def _repo():
    return os.environ.get("GITHUB_REPOSITORY", "")


def _release():
    r = requests.get(f"{API}/repos/{_repo()}/releases/tags/{TAG}", headers=_h(), timeout=60)
    if r.status_code == 404:
        r = requests.post(f"{API}/repos/{_repo()}/releases", headers=_h(), timeout=60,
                          json={"tag_name": TAG, "name": "Video bản nháp (tự động)", "draft": False,
                                "prerelease": True, "body": "Kho tạm của hệ thống HTP AutoPost – không xóa."})
    r.raise_for_status()
    return r.json()


def put(path: Path, name: str):
    rel = _release()
    for a in rel.get("assets", []):
        if a["name"] == name:
            requests.delete(f"{API}/repos/{_repo()}/releases/assets/{a['id']}", headers=_h(), timeout=60)
    up = rel["upload_url"].split("{")[0]
    with open(path, "rb") as f:
        r = requests.post(f"{up}?name={name}", headers=_h({"Content-Type": "video/mp4"}), data=f, timeout=600)
    r.raise_for_status()
    return r.json()["id"]


def get(asset_id, path: Path):
    with requests.get(f"{API}/repos/{_repo()}/releases/assets/{asset_id}", stream=True, timeout=600,
                      headers=_h({"Accept": "application/octet-stream"})) as r:
        r.raise_for_status()
        with open(path, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    return path


def delete(asset_id):
    if asset_id:
        try:
            requests.delete(f"{API}/repos/{_repo()}/releases/assets/{asset_id}", headers=_h(), timeout=60)
        except Exception as e:
            print("[kho video] không xóa được:", e)
