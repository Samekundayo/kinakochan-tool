"""キャプチャーボード（カメラデバイス）の名前一覧を取得する。

WindowsではPowerShell経由でデバイス名を取る。
取れない環境では番号だけの一覧を返す。
"""
from __future__ import annotations

import subprocess
import sys


def list_device_names() -> list[str]:
    if not sys.platform.startswith("win"):
        return []
    command = (
        "Get-PnpDevice -PresentOnly | "
        "Where-Object { $_.PNPClass -in @('Camera','Image') } | "
        "Select-Object -ExpandProperty FriendlyName"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            capture_output=True, text=True, timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    names = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    return names


def device_choices() -> list[str]:
    """コンボボックス用の表示文字列一覧。先頭の数字がカメラ番号。"""
    names = list_device_names()
    if names:
        return [f"{i}: {name}" for i, name in enumerate(names)]
    return [f"{i}: カメラ{i}" for i in range(10)]


def parse_index(choice: str) -> int:
    try:
        return int(choice.split(":", 1)[0].strip())
    except (ValueError, IndexError):
        return 0
