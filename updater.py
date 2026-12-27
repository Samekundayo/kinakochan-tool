"""きなこちゃんツール: アップデート確認と適用。

仕組み:
- 設定ファイル config.json の update_manifest_url からマニフェスト(JSON)を読む
- マニフェスト例:
  {
    "version": "0.2.0",
    "url": "https://example.com/kinako-tool-0.2.0.zip",
    "sha256": "ダウンロードしたZIPのSHA256",
    "notes": "更新内容"
  }
- 新しいバージョンがあればZIPをダウンロードし、SHA256を確認してから
  プログラムファイルを置き換える。data/ フォルダ（セーブデータ）は触らない。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
CURRENT_VERSION = "0.10.0"
# アップデートで置き換えてはいけないもの
PROTECTED = {"data", "config.json", "upgrade-kit", "output"}


def load_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def parse_version(text: str) -> tuple[int, ...]:
    parts = []
    for chunk in str(text).strip().split("."):
        digits = "".join(c for c in chunk if c.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def is_newer(remote: str, current: str = CURRENT_VERSION) -> bool:
    return parse_version(remote) > parse_version(current)


def fetch_manifest(url: str) -> dict:
    # GitHub側のキャッシュで古い情報が返らないよう、毎回違うURLで読む
    import time
    separator = "&" if "?" in url else "?"
    fresh_url = f"{url}{separator}t={int(time.time())}"
    request = urllib.request.Request(
        fresh_url, headers={"Cache-Control": "no-cache"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def check_for_update() -> dict | None:
    """新しいバージョンがあればマニフェストを、なければNoneを返す。"""
    url = load_config().get("update_manifest_url", "").strip()
    # raw.githubusercontent.com はキャッシュが長く残ることがあるため移行する
    if "raw.githubusercontent.com/Samekundayo/kinakochan-tool" in url:
        url = "https://cdn.jsdelivr.net/gh/Samekundayo/kinakochan-tool@main/update.json"
        try:
            config = load_config()
            config["update_manifest_url"] = url
            CONFIG_PATH.write_text(
                json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
    if not url:
        raise RuntimeError(
            "config.json に update_manifest_url が設定されていないよ。")
    manifest = fetch_manifest(url)
    if is_newer(manifest.get("version", "0")):
        return manifest
    return None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 256), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_and_apply(manifest: dict) -> str:
    """ZIPをダウンロードして適用し、新バージョン文字列を返す。"""
    url = manifest["url"]
    expected = manifest.get("sha256", "").lower()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        zip_path = tmp_dir / "update.zip"
        urllib.request.urlretrieve(url, zip_path)
        if expected and _sha256(zip_path) != expected:
            raise RuntimeError("ダウンロードしたファイルの確認に失敗したよ。"
                               "アップデートを中止したよ。")
        extract_dir = tmp_dir / "extracted"
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(extract_dir)
        # ZIPの中に prototype/ のようなフォルダが1つだけある場合は中身を使う
        entries = [p for p in extract_dir.iterdir() if p.name != "__MACOSX"]
        source = entries[0] if len(entries) == 1 and entries[0].is_dir() else extract_dir
        for item in source.iterdir():
            if item.name in PROTECTED:
                continue
            destination = BASE_DIR / item.name
            if item.is_dir():
                if destination.exists():
                    shutil.rmtree(destination)
                shutil.copytree(item, destination)
            else:
                shutil.copy2(item, destination)
    return manifest.get("version", "")
