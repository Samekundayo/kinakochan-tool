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
        "Where-Object { $_.PNPClass -in @('Camera','Image','MEDIA') -or "
        "$_.FriendlyName -match 'capture|video|camera|hdmi|usb3|uvc' } | "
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
    choices = [f"{i}: {name}" for i, name in enumerate(names)]
    # 名前で見つからなくても番号で選べるよう、残りの番号も出す
    for i in range(len(names), 10):
        choices.append(f"{i}: カメラ{i}（番号で指定）")
    return choices


def parse_index(choice: str) -> int:
    try:
        return int(choice.split(":", 1)[0].strip())
    except (ValueError, IndexError):
        return 0
