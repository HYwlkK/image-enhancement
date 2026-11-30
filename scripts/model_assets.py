"""Fetch pinned model assets into the repository with resumable, checked downloads."""

import argparse
import hashlib
import json
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "backend/models/advanced-manifest.json"
MODEL_ROOT = ROOT / "models"
DOWNLOAD_LOCKS = {}
LOCKS_GUARD = threading.Lock()


def prepare(asset, group):
    # Tokenizer files can share a digest; avoid concurrent writes to their
    # shared staging filename when installing on a new computer.
    with LOCKS_GUARD:
        lock = DOWNLOAD_LOCKS.setdefault(asset["sha256"], threading.Lock())
    with lock:
        return prepare_locked(asset, group)


def prepare_locked(asset, group):
    destination = (MODEL_ROOT / asset["path"]).resolve()
    if not destination.is_relative_to(MODEL_ROOT.resolve()):
        raise ValueError("模型路径越界")
    if destination.exists():
        with destination.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != asset["sha256"]:
            raise ValueError("已有模型文件校验失败，保留原文件：" + destination.name)
        print("模型已就绪：" + asset["path"], flush=True)
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging_root = MODEL_ROOT / ".downloads"
    staging_root.mkdir(exist_ok=True)
    partial = staging_root / (asset["sha256"] + ".download")
    offset = partial.stat().st_size if partial.exists() else 0
    headers = {"User-Agent": "Manxiang/3.0"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    request = urllib.request.Request(asset["source"], headers=headers)
    if offset < asset["bytes"]:
        with urllib.request.urlopen(request, timeout=90) as response:
            if offset and response.status != 206:
                raise ValueError("服务器未支持续传，请核对本项目临时下载文件后重试")
            if offset and not response.headers.get("Content-Range", "").startswith(
                f"bytes {offset}-"
            ):
                raise ValueError("服务器续传起点不正确，已保留临时下载文件")
            print("正在下载：" + asset["path"], flush=True)
            with partial.open("ab" if offset else "xb") as output:
                while chunk := response.read(1024 * 1024):
                    output.write(chunk)
                    if output.tell() > asset["bytes"]:
                        raise ValueError("下载内容超过预期尺寸")
    with partial.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if partial.stat().st_size != asset["bytes"] or digest != asset["sha256"]:
        raise ValueError("下载的模型未通过校验")
    with destination.open("xb") as output, partial.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            output.write(chunk)
    # This is our verified download staging file, not an existing user model.
    partial.unlink()
    print("模型校验通过：" + asset["path"], flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--group", choices=["advanced", "restoration"], default="advanced"
    )
    args = parser.parse_args()
    catalog = json.loads(CATALOG.read_text("utf-8"))
    assets = [asset for asset in catalog["assets"] if asset["group"] == args.group]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for result in pool.map(lambda asset: prepare(asset, args.group), assets):
            del result
    print("模型准备完成，已清理本次成功下载的临时副本。")


if __name__ == "__main__":
    main()
