"""相手ポケモンのアイコン画像照合。

選出画面の右側には名前がなくアイコンだけが表示されるため、
一度覚えたアイコン画像と見比べて名前を当てる。
覚えた画像は data/templates/ にポケモン名.png として保存される。
"""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path

from PIL import Image

# 選出画面・右側の相手6枠（実画面スクリーンショットで校正済み）
OPPONENT_BOXES = [
    (0.812, 0.142 + i * 0.117, 0.967, 0.142 + i * 0.117 + 0.105)
    for i in range(6)
]
# 枠の中でアイコンがある部分
SPRITE_BOXES = [
    (0.825, 0.150 + i * 0.117, 0.905, 0.150 + i * 0.117 + 0.090)
    for i in range(6)
]

MATCH_THRESHOLD = 0.955


def crop_sprites(image: Image.Image) -> list[Image.Image]:
    w, h = image.size
    return [
        image.crop((int(x1 * w), int(y1 * h), int(x2 * w), int(y2 * h)))
        for x1, y1, x2, y2 in SPRITE_BOXES
    ]


def _feature(image: Image.Image) -> list[int]:
    small = image.convert("RGB").resize((48, 48))
    return [v for pixel in small.getdata() for v in pixel]


def similarity(a: Image.Image, b: Image.Image) -> float:
    fa, fb = _feature(a), _feature(b)
    diff = sum(abs(x - y) for x, y in zip(fa, fb)) / len(fa) / 255
    return 1.0 - diff


class TemplateStore:
    def __init__(self, directory: Path, seed_file: Path | None = None):
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        if seed_file is not None:
            self._import_seed(seed_file)

    def _import_seed(self, seed_file: Path) -> None:
        if not seed_file.exists():
            return
        try:
            seeds = json.loads(seed_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        for name, encoded in seeds.items():
            path = self.directory / f"{name}.png"
            if not path.exists():
                try:
                    path.write_bytes(base64.b64decode(encoded))
                except Exception:
                    pass

    def learn(self, name: str, sprite: Image.Image) -> None:
        name = name.strip()
        if name:
            sprite.convert("RGB").save(self.directory / f"{name}.png")

    def known_names(self) -> list[str]:
        return sorted(p.stem for p in self.directory.glob("*.png"))

    def recognize(self, sprite: Image.Image) -> tuple[str, float]:
        """一番似ている名前と類似度を返す。自信がなければ名前は空。"""
        best_name, best_score = "", 0.0
        for path in self.directory.glob("*.png"):
            try:
                template = Image.open(path).convert("RGB")
            except OSError:
                continue
            score = similarity(sprite, template)
            if score > best_score:
                best_name, best_score = path.stem, score
        if best_score < MATCH_THRESHOLD:
            return "", best_score
        return best_name, best_score

    def recognize_team(self, image: Image.Image) -> list[tuple[str, float]]:
        return [self.recognize(sprite) for sprite in crop_sprites(image)]


def is_selection_screen(image: Image.Image) -> bool:
    """右側の赤い相手パネル6枚が見えているかで選出画面を判定する。"""
    w, h = image.size
    rgb = image.convert("RGB")
    hits = 0
    for x1, y1, x2, y2 in OPPONENT_BOXES:
        # パネル左端寄り（アイコンやタイプ表示にかからない場所）を数点見る
        for fx in (0.03, 0.08):
            for fy in (0.25, 0.75):
                r, g, b = rgb.getpixel((int((x1 + (x2 - x1) * fx) * w),
                                        int((y1 + (y2 - y1) * fy) * h)))
                if r > 80 and r > g + 35 and r > b + 25 and g < 90:
                    hits += 1
    if hits < 18:
        return False
    # 対戦中の交代画面と間違えないよう、左側の自分の青いパネルも確認する。
    # 選出画面では左に青〜紫のパネルが6枚並ぶ。
    blue_hits = 0
    for i in range(6):
        y = 0.19 + i * 0.117
        for fx in (0.06, 0.12, 0.20):
            r, g, b = rgb.getpixel((int(fx * w), int(y * h)))
            if b > 110 and b > r + 25 and g > 40:
                blue_hits += 1
    return blue_hits >= 10


# 表示用: 毎回同じ位置の正方形で切り取る（大きさと位置がそろう）
SQUARE_BOXES = [
    (0.838, 0.143 + i * 0.117, 0.900, 0.143 + i * 0.117 + 0.105)
    for i in range(6)
]


def crop_squares(image: Image.Image) -> list[Image.Image]:
    w, h = image.size
    return [
        image.crop((int(x1 * w), int(y1 * h), int(x2 * w), int(y2 * h)))
        for x1, y1, x2, y2 in SQUARE_BOXES
    ]


def cutout(sprite: Image.Image, trim: bool = True) -> Image.Image:
    """赤いパネル背景を透明にして、ポケモンだけを抜き出す。"""
    rgb = sprite.convert("RGB")
    rgba = Image.new("RGBA", rgb.size)
    pixels = []
    for r, g, b in rgb.getdata():
        if 90 < r < 210 and g < 75 and b < 95 and r > g + 45:
            pixels.append((r, g, b, 0))
        else:
            pixels.append((r, g, b, 255))
    rgba.putdata(pixels)
    if not trim:
        return rgba
    bbox = rgba.getbbox()
    return rgba.crop(bbox) if bbox else rgba


# 枠の右上にあるタイプアイコン（1匹につき最大2個を個別に切り取る）
TYPE_ICON_BOXES = [
    [(0.9115, 0.150 + i * 0.117, 0.9365, 0.150 + i * 0.117 + 0.043),
     (0.9395, 0.150 + i * 0.117, 0.9645, 0.150 + i * 0.117 + 0.043)]
    for i in range(6)
]


def crop_type_badges(image: Image.Image) -> list[list[Image.Image]]:
    """タイプアイコンを1個ずつ切り取る。単タイプの空き枠は除く。"""
    w, h = image.size
    result = []
    for boxes in TYPE_ICON_BOXES:
        icons = []
        for x1, y1, x2, y2 in boxes:
            icon = image.crop((int(x1 * w), int(y1 * h),
                               int(x2 * w), int(y2 * h)))
            # 空き枠はパネルの赤い背景だけになるので、色のばらつきで判定する
            pixels = list(icon.convert("RGB").resize((16, 16)).getdata())
            reds = sum(1 for r, g, b in pixels
                       if 90 < r < 210 and g < 75 and b < 95 and r > g + 45)
            if reds < len(pixels) * 0.50:
                icons.append(icon)
        result.append(icons)
    return result
