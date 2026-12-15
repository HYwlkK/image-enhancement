"""Install the pinned LivePortrait runtime and weights without replacing existing files."""

import argparse
import hashlib
import json
import os
import shutil
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "backend/models/video-manifest.json"
MODEL_ROOT = ROOT / "models"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked_path(relative):
    destination = (MODEL_ROOT / relative).resolve()
    if not destination.is_relative_to(MODEL_ROOT.resolve()):
        raise ValueError("视频模型路径越界")
    return destination


def existing_valid(destination, asset):
    if not destination.exists():
        return False
    if not destination.is_file() or destination.stat().st_size != asset["bytes"] or digest(destination) != asset["sha256"]:
        raise ValueError("已有文件校验失败，保留原文件：" + destination.name)
    return True


def download(asset, temporary):
    staging = temporary / (asset["sha256"] + ".partial")
    last_error = None
    for attempt in range(3):
        try:
            request = urllib.request.Request(asset["source"], headers={"User-Agent": "Manxiang-Video/1.0"})
            with urllib.request.urlopen(request, timeout=120) as response, staging.open("wb") as output:
                while chunk := response.read(1024 * 1024):
                    output.write(chunk)
                    if output.tell() > asset["bytes"]:
                        raise ValueError("下载内容超过预期尺寸")
            if staging.stat().st_size != asset["bytes"] or digest(staging) != asset["sha256"]:
                raise ValueError("下载的视频资源未通过 SHA-256 校验")
            return staging
        except (OSError, urllib.error.URLError, ValueError) as error:
            last_error = error
            staging.unlink(missing_ok=True)
            if attempt < 2:
                time.sleep(attempt + 1)
    raise RuntimeError("资源下载失败：" + asset["source"]) from last_error


def publish(staging, destination, asset):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if existing_valid(destination, asset):
        return
    # A unique sibling and atomic rename keep the final path complete. On Windows,
    # rename refuses an existing target so an independently installed file survives.
    sibling = destination.with_name(destination.name + ".install-" + os.urandom(8).hex())
    try:
        with sibling.open("xb") as output, staging.open("rb") as source:
            shutil.copyfileobj(source, output, length=1024 * 1024)
        if digest(sibling) != asset["sha256"]:
            raise ValueError("安装副本校验失败")
        if destination.exists():
            existing_valid(destination, asset)
        else:
            sibling.rename(destination)
    finally:
        sibling.unlink(missing_ok=True)


def install_runtime(catalog, temporary):
    assets = [asset for asset in catalog["assets"] if asset["kind"] == "runtime"]
    pending = [asset for asset in assets if not existing_valid(checked_path(asset["path"]), asset)]
    if not pending:
        print("LivePortrait 固定版本源码已就绪。", flush=True)
        return
    archive = download(catalog["source_archive"], temporary)
    with zipfile.ZipFile(archive) as bundle:
        members = {info.filename.split("/", 1)[1]: info for info in bundle.infolist() if "/" in info.filename and not info.is_dir()}
        for asset in pending:
            entry = members.get(asset["archive_member"])
            if entry is None:
                raise ValueError("官方源码归档缺少清单文件")
            payload = bundle.read(entry)
            if len(payload) != asset["bytes"] or hashlib.sha256(payload).hexdigest() != asset["sha256"]:
                raise ValueError("官方源码文件校验失败")
            staging = temporary / (asset["sha256"] + ".source")
            staging.write_bytes(payload)
            publish(staging, checked_path(asset["path"]), asset)
    print("LivePortrait 源码校验完成。", flush=True)


def install_model(asset, temporary):
    destination = checked_path(asset["path"])
    if existing_valid(destination, asset):
        print("已校验：" + asset["path"], flush=True)
        return
    print("正在下载：" + asset["path"], flush=True)
    staging = download(asset, temporary)
    publish(staging, destination, asset)
    print("已安装：" + asset["path"], flush=True)


def main():
    parser = argparse.ArgumentParser(description="安装并校验动态视频模型")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    catalog = json.loads(MANIFEST.read_text("utf-8"))
    if args.check:
        for asset in catalog["assets"]:
            if not existing_valid(checked_path(asset["path"]), asset):
                raise ValueError("视频资源尚未安装：" + asset["path"])
        print("全部视频资源校验通过。", flush=True)
        return
    with tempfile.TemporaryDirectory(prefix="manxiang-video-install-") as temporary_name:
        temporary = Path(temporary_name)
        install_runtime(catalog, temporary)
        assets = [asset for asset in catalog["assets"] if asset["kind"] != "runtime"]
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda asset: install_model(asset, temporary), assets))
    print("动态视频模型已就绪，安装临时文件已清理。", flush=True)


if __name__ == "__main__":
    main()
