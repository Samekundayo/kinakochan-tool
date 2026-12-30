"""きなこちゃんツール 試作版 v0.1

ポケモンチャンピオンズ配信補助ツールの試作版。
- キャプチャーボード映像の取り込みとプレビュー
- 静止画の読み込み（機材なしでのテスト用）
- 画面モードごとの6枠表示と切り抜き保存
- パーティの保存・削除（無制限）
- OCRが使える環境では文字読み取りを試みる（任意）
"""
from __future__ import annotations

import sys
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

try:
    import cv2
except ImportError:  # OpenCVがなくても静止画モードは動く
    cv2 = None

from PIL import Image, ImageDraw, ImageTk

from battle_state import BattleState
from party_store import PartyStore
import updater
from capture_devices import device_choices, parse_index
from obs_client import ObsClient, ObsError
from overlay import OverlayServer
from recognizer import (OPPONENT_BOXES, TemplateStore, crop_sprites,
                        crop_squares, crop_type_badges, cutout, is_selection_screen,
                        is_vs_screen, result_screen)

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CAPTURE_DIR = DATA_DIR / "captures"
OUTPUT_DIR = BASE_DIR / "output"
CROP_DIR = DATA_DIR / "crops"
for d in (CAPTURE_DIR, CROP_DIR, OUTPUT_DIR):
    d.mkdir(parents=True, exist_ok=True)

# OBS画像ソースに最初から登録できるよう、空のストリップを用意しておく
_strip_path = OUTPUT_DIR / "opponent_strip.png"
if not _strip_path.exists():
    _panel = Image.new("RGB", (150, 1080), (145, 16, 40))
    _draw = ImageDraw.Draw(_panel)
    for _i in range(6):
        _draw.line([(0, (_i + 1) * 180), (150, (_i + 1) * 180)],
                   fill=(255, 180, 190), width=2)
        _draw.ellipse([45, _i * 180 + 55, 105, _i * 180 + 115],
                      outline=(255, 255, 255), width=3)
    _panel.save(_strip_path)

# 画面モードごとの6枠（画面全体に対する相対座標 x1,y1,x2,y2）
# チーム画面は実画面のスクリーンショットから概算。相手並びは仮配置で要調整。
ABILITY_BOXES = [
    (0.060, 0.195, 0.485, 0.385),
    (0.515, 0.195, 0.940, 0.385),
    (0.060, 0.415, 0.485, 0.600),
    (0.515, 0.415, 0.940, 0.600),
    (0.060, 0.625, 0.485, 0.820),
    (0.515, 0.625, 0.940, 0.820),
]
STATS_BOXES = [
    (0.035, 0.205, 0.485, 0.455),
    (0.510, 0.205, 0.955, 0.455),
    (0.035, 0.465, 0.485, 0.695),
    (0.510, 0.465, 0.955, 0.695),
    (0.035, 0.705, 0.485, 0.935),
    (0.510, 0.705, 0.955, 0.935),
]
MODES = {
    "相手の並び（選出画面）": OPPONENT_BOXES,
    "チーム画面・能力": ABILITY_BOXES,
    "チーム画面・ステータス": STATS_BOXES,
}

PREVIEW_W, PREVIEW_H = 960, 540


def try_ocr(image: Image.Image) -> str:
    """pytesseractとTesseract本体がある場合だけOCRを試みる。"""
    try:
        import pytesseract
    except ImportError:
        return ""
    try:
        return pytesseract.image_to_string(image, lang="jpn").strip()
    except Exception:
        return ""


class KinakoTool(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"きなこちゃんツール 試作版 v{updater.CURRENT_VERSION}")
        # タスクバーとウィンドウのアイコンをきなこちゃんにする
        # GitHub経由の更新ではアイコンをテキスト(base64)で配るため、なければ復元する
        icon_path = BASE_DIR / "assets" / "kinako.ico"
        if not icon_path.exists():
            b64_path = BASE_DIR / "assets" / "kinako.ico.b64"
            if b64_path.exists():
                try:
                    import base64
                    icon_path.parent.mkdir(parents=True, exist_ok=True)
                    icon_path.write_bytes(
                        base64.b64decode(b64_path.read_text(encoding="ascii")))
                except Exception:
                    pass
        if icon_path.exists():
            try:
                self.iconbitmap(default=str(icon_path))
            except tk.TclError:
                pass
        if sys.platform.startswith("win"):
            try:
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                    "kinako.tool")
            except Exception:
                pass
        self.geometry("1280x760")
        self.store = PartyStore(DATA_DIR / "parties.json")
        self.overlay = OverlayServer()
        self.templates = TemplateStore(DATA_DIR / "templates", BASE_DIR / "seed_templates.json")
        self.opponent_images = [""] * 6
        self._last_selection_hash = None
        self.obs_client = None
        self._obs_running = False
        self._obs_pending_image = None
        self._scene_state = "unknown"
        self.battle = BattleState()
        self._selection_gone_since = None
        self.capture = None
        self.current_image: Image.Image | None = None
        self.photo = None
        self._build_ui()
        self.refresh_party_list()
        self.after(1000, self._watch_selection_screen)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---------- UI ----------
    def _apply_theme(self):
        """近未来感のあるダークテーマ（深い紺＋シアン＋きなこ色）。"""
        bg = "#0b1026"
        panel = "#141b3d"
        accent = "#22d3ee"
        kinako = "#f5c86b"
        text = "#e6f4ff"
        muted = "#8fb8d8"
        self.configure(bg=bg)
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", background=bg, foreground=text,
                        font=("Yu Gothic UI", 10))
        style.configure("TFrame", background=bg)
        style.configure("TLabel", background=bg, foreground=text)
        style.configure("Header.TLabel", background=bg, foreground=accent,
                        font=("Yu Gothic UI", 16, "bold"))
        style.configure("Sub.TLabel", background=bg, foreground=muted,
                        font=("Yu Gothic UI", 9))
        style.configure("TButton", background=panel, foreground=text,
                        bordercolor=accent, lightcolor=panel,
                        darkcolor=panel, padding=(8, 4))
        style.map("TButton",
                  background=[("active", "#1d2a5e"), ("pressed", "#0e3a4d")],
                  foreground=[("active", kinako)])
        style.configure("TEntry", fieldbackground=panel, foreground=text,
                        insertcolor=accent, bordercolor=accent)
        style.configure("TCombobox", fieldbackground=panel, foreground=text,
                        background=panel, arrowcolor=accent,
                        bordercolor=accent)
        style.map("TCombobox", fieldbackground=[("readonly", panel)],
                  foreground=[("readonly", text)])
        style.configure("TCheckbutton", background=bg, foreground=text,
                        indicatorbackground=panel, indicatorforeground=accent)
        style.map("TCheckbutton", background=[("active", bg)])
        style.configure("TListbox", background=panel, foreground=text,
                        selectbackground="#0e3a4d", selectforeground=kinako)
        style.configure("Horizontal.TScale", background=bg,
                        troughcolor=panel)
        self._theme = {"bg": bg, "panel": panel, "accent": accent,
                       "kinako": kinako, "text": text, "muted": muted}

    def _build_ui(self):
        self._apply_theme()
        header = ttk.Frame(self)
        header.pack(fill=tk.X, padx=12, pady=(10, 2))
        ttk.Label(header, text="きなこちゃんツール",
                  style="Header.TLabel").pack(side=tk.LEFT)
        ttk.Label(header,
                  text=f"  KINAKO CHAN TOOL  v{updater.CURRENT_VERSION}",
                  style="Sub.TLabel").pack(side=tk.LEFT, pady=(6, 0))
        body = ttk.Frame(self)
        body.pack(fill=tk.BOTH, expand=True)
        left = ttk.Frame(body)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=8, pady=8)
        right = ttk.Frame(body, width=300)
        right.pack(side=tk.RIGHT, fill=tk.Y, padx=8, pady=8)

        self.canvas = tk.Canvas(left, width=PREVIEW_W, height=PREVIEW_H, bg="#070b1d", highlightthickness=1,
                               highlightbackground="#22d3ee")
        self.canvas.pack()
        self.canvas.create_text(
            PREVIEW_W // 2, PREVIEW_H // 2,
            text="キャプチャーボードを開始するか、静止画を読み込んでね",
            fill="#8fb8d8", font=("Yu Gothic UI", 16),
        )

        controls = ttk.Frame(left)
        controls.pack(fill=tk.X, pady=6)
        ttk.Label(controls, text="キャプチャーボード").pack(side=tk.LEFT)
        self.camera_choice = tk.StringVar()
        self.camera_box = ttk.Combobox(controls, textvariable=self.camera_choice,
                                       state="readonly", width=28)
        self.camera_box.pack(side=tk.LEFT, padx=4)
        ttk.Button(controls, text="再検索",
                   command=self.refresh_cameras).pack(side=tk.LEFT, padx=2)
        self.refresh_cameras()
        ttk.Button(controls, text="キャプチャ開始",
                   command=self.start_capture).pack(side=tk.LEFT, padx=4)
        ttk.Button(controls, text="停止",
                   command=self.stop_capture).pack(side=tk.LEFT, padx=4)
        ttk.Button(controls, text="静止画を読み込む",
                   command=self.load_image).pack(side=tk.LEFT, padx=4)
        ttk.Button(controls, text="スナップショット保存",
                   command=self.save_snapshot).pack(side=tk.LEFT, padx=4)
        ttk.Button(controls, text="アップデート確認",
                   command=self.check_update).pack(side=tk.LEFT, padx=4)
        ttk.Button(controls, text="OBS出力を開始",
                   command=self.start_overlay).pack(side=tk.LEFT, padx=4)
        ttk.Button(controls, text="ブラウザソースURLをコピー",
                   command=self.copy_overlay_url).pack(side=tk.LEFT, padx=4)
        ttk.Button(controls, text="帯画像の場所をコピー",
                   command=self.copy_strip_path).pack(side=tk.LEFT, padx=4)
        ttk.Label(controls, text="ハイライト").pack(side=tk.LEFT, padx=(8, 0))
        self.active_slot = tk.IntVar(value=0)
        ttk.Spinbox(controls, from_=0, to=6, width=4,
                    textvariable=self.active_slot).pack(side=tk.LEFT, padx=4)

        strip_frame = ttk.Frame(left)
        strip_frame.pack(fill=tk.X, pady=2)
        ttk.Label(strip_frame, text="相手帯の幅（画面の%）").pack(side=tk.LEFT)
        self.strip_width = tk.DoubleVar(value=7.8)
        ttk.Spinbox(strip_frame, from_=4.0, to=20.0, increment=0.1, width=6,
                    textvariable=self.strip_width,
                    command=self._apply_strip_settings).pack(side=tk.LEFT, padx=4)
        ttk.Label(strip_frame, text="位置").pack(side=tk.LEFT)
        self.strip_side = tk.StringVar(value="右")
        side_box = ttk.Combobox(strip_frame, textvariable=self.strip_side,
                                values=["右", "左"], state="readonly", width=4)
        side_box.pack(side=tk.LEFT, padx=4)
        side_box.bind("<<ComboboxSelected>>",
                      lambda _e: self._apply_strip_settings())
        ttk.Label(strip_frame, text="横ずれ%").pack(side=tk.LEFT, padx=(8, 0))
        self.strip_offset_x = tk.DoubleVar(value=0.0)
        ttk.Spinbox(strip_frame, from_=-20.0, to=20.0, increment=0.1, width=6,
                    textvariable=self.strip_offset_x,
                    command=self._apply_strip_settings).pack(side=tk.LEFT, padx=4)
        ttk.Label(strip_frame, text="縦ずれ%").pack(side=tk.LEFT)
        self.strip_offset_y = tk.DoubleVar(value=0.0)
        ttk.Spinbox(strip_frame, from_=-20.0, to=20.0, increment=0.1, width=6,
                    textvariable=self.strip_offset_y,
                    command=self._apply_strip_settings).pack(side=tk.LEFT, padx=4)
        ttk.Label(strip_frame, text="高さ%").pack(side=tk.LEFT)
        self.strip_height = tk.DoubleVar(value=100.0)
        ttk.Spinbox(strip_frame, from_=30.0, to=100.0, increment=1.0, width=6,
                    textvariable=self.strip_height,
                    command=self._apply_strip_settings).pack(side=tk.LEFT, padx=4)
        saved_strip = self._load_settings()
        if saved_strip.get("strip_width_percent"):
            self.strip_width.set(float(saved_strip["strip_width_percent"]))
        if saved_strip.get("strip_side") == "left":
            self.strip_side.set("左")
        self.strip_offset_x.set(float(saved_strip.get("strip_offset_x", 0)))
        self.strip_offset_y.set(float(saved_strip.get("strip_offset_y", 0)))
        self.strip_height.set(float(saved_strip.get("strip_height_percent", 100)))
        self._apply_strip_settings(save=False)

        obs_frame = ttk.Frame(left)
        obs_frame.pack(fill=tk.X, pady=2)
        ttk.Label(obs_frame, text="OBSポート").pack(side=tk.LEFT)
        self.obs_port = tk.StringVar(value="4455")
        ttk.Entry(obs_frame, textvariable=self.obs_port, width=7).pack(side=tk.LEFT, padx=4)
        ttk.Label(obs_frame, text="パスワード").pack(side=tk.LEFT)
        self.obs_password = tk.StringVar()
        ttk.Entry(obs_frame, textvariable=self.obs_password, width=14,
                  show="*").pack(side=tk.LEFT, padx=4)
        ttk.Label(obs_frame, text="映像ソース名").pack(side=tk.LEFT)
        self.obs_source = tk.StringVar()
        ttk.Entry(obs_frame, textvariable=self.obs_source, width=22).pack(side=tk.LEFT, padx=4)
        ttk.Button(obs_frame, text="OBSから映像取得",
                   command=self.start_obs_capture).pack(side=tk.LEFT, padx=4)
        ttk.Button(obs_frame, text="OBS取得停止",
                   command=self.stop_obs_capture).pack(side=tk.LEFT, padx=4)
        saved = self._load_settings()
        if saved.get("obs_port"):
            self.obs_port.set(str(saved["obs_port"]))
        if saved.get("obs_source"):
            self.obs_source.set(saved["obs_source"])
        if saved.get("obs_password"):
            self.obs_password.set(saved["obs_password"])

        scene_frame = ttk.Frame(left)
        scene_frame.pack(fill=tk.X, pady=2)
        ttk.Label(scene_frame, text="選出シーン").pack(side=tk.LEFT)
        self.scene_selection = tk.StringVar()
        ttk.Entry(scene_frame, textvariable=self.scene_selection,
                  width=18).pack(side=tk.LEFT, padx=4)
        ttk.Label(scene_frame, text="対戦シーン").pack(side=tk.LEFT)
        self.scene_battle = tk.StringVar()
        ttk.Entry(scene_frame, textvariable=self.scene_battle,
                  width=18).pack(side=tk.LEFT, padx=4)
        self.auto_scene = tk.BooleanVar(value=False)
        ttk.Checkbutton(scene_frame, text="シーンを自動で切り替える",
                        variable=self.auto_scene).pack(side=tk.LEFT, padx=8)
        saved = self._load_settings()
        self.scene_selection.set(saved.get("scene_selection", ""))
        self.scene_battle.set(saved.get("scene_battle", ""))

        mode_frame = ttk.Frame(left)
        mode_frame.pack(fill=tk.X, pady=2)
        ttk.Label(mode_frame, text="画面モード").pack(side=tk.LEFT)
        self.mode = tk.StringVar(value="チーム画面・能力")
        ttk.Combobox(mode_frame, textvariable=self.mode, values=list(MODES),
                     state="readonly", width=24).pack(side=tk.LEFT, padx=4)
        ttk.Button(mode_frame, text="6枠を切り抜いて読み取る",
                   command=self.crop_and_read).pack(side=tk.LEFT, padx=4)
        ttk.Button(mode_frame, text="相手6匹を認識する",
                   command=self.recognize_opponent).pack(side=tk.LEFT, padx=4)
        ttk.Button(mode_frame, text="この6匹を覚える",
                   command=self.learn_opponent).pack(side=tk.LEFT, padx=4)
        self.auto_watch = tk.BooleanVar(value=True)
        ttk.Checkbutton(mode_frame, text="選出画面を自動で見張る",
                        variable=self.auto_watch).pack(side=tk.LEFT, padx=8)
        ttk.Button(mode_frame, text="次の対戦用にリセット",
                   command=self._reset_capture_lock).pack(side=tk.LEFT, padx=4)

        self.status = tk.StringVar(value="待機中")
        ttk.Label(left, textvariable=self.status).pack(anchor=tk.W, pady=4)

        ttk.Label(right, text="読み取り結果（直して保存できるよ）",
                  font=("", 11, "bold")).pack(anchor=tk.W)
        self.member_vars = []
        for i in range(6):
            row = ttk.Frame(right)
            row.pack(fill=tk.X, pady=2)
            ttk.Label(row, text=f"{i + 1}", width=2).pack(side=tk.LEFT)
            var = tk.StringVar()
            ttk.Entry(row, textvariable=var).pack(side=tk.LEFT, fill=tk.X, expand=True)
            self.member_vars.append(var)

        ttk.Label(right, text="パーティ名").pack(anchor=tk.W, pady=(10, 0))
        self.party_name = tk.StringVar()
        ttk.Entry(right, textvariable=self.party_name).pack(fill=tk.X)
        ttk.Button(right, text="パーティをセーブ",
                   command=self.save_party).pack(fill=tk.X, pady=6)

        ttk.Label(right, text="セーブ済みパーティ（無制限）",
                  font=("", 11, "bold")).pack(anchor=tk.W, pady=(8, 0))
        self.party_list = tk.Listbox(right, height=10)
        self.party_list.pack(fill=tk.BOTH, expand=True)
        self.party_list.bind("<<ListboxSelect>>", self.on_party_selected)
        ttk.Button(right, text="選択したパーティを削除",
                   command=self.delete_party).pack(fill=tk.X, pady=6)

    def refresh_cameras(self):
        choices = device_choices()
        self.camera_box["values"] = choices
        saved = self._load_settings().get("camera_index", 0)
        for choice in choices:
            if parse_index(choice) == saved:
                self.camera_choice.set(choice)
                break
        else:
            if choices:
                self.camera_choice.set(choices[0])
        if hasattr(self, "status"):
            self.status.set(f"キャプチャーボード候補を{len(choices)}件見つけたよ")

    def _settings_path(self):
        return DATA_DIR / "settings.json"

    def _apply_strip_settings(self, save=True):
        try:
            width = float(self.strip_width.get())
        except (tk.TclError, ValueError):
            width = 7.8
        width = max(4.0, min(20.0, width))
        side = "left" if self.strip_side.get() == "左" else "right"
        def _num(var, default):
            try:
                return float(var.get())
            except (tk.TclError, ValueError):
                return default
        ox = max(-20.0, min(20.0, _num(self.strip_offset_x, 0.0)))
        oy = max(-20.0, min(20.0, _num(self.strip_offset_y, 0.0)))
        height = max(30.0, min(100.0, _num(self.strip_height, 100.0)))
        self.overlay.update_state(strip_width_percent=width, strip_side=side,
                                  strip_offset_x=ox, strip_offset_y=oy,
                                  strip_height_percent=height)
        if save:
            self._save_settings(strip_width_percent=width, strip_side=side,
                                strip_offset_x=ox, strip_offset_y=oy,
                                strip_height_percent=height)


    def _load_settings(self):
        import json
        try:
            return json.loads(self._settings_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_settings(self, **kwargs):
        import json
        settings = self._load_settings()
        settings.update(kwargs)
        self._settings_path().write_text(
            json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------- 映像 ----------
    def start_capture(self):
        if cv2 is None:
            messagebox.showerror("きなこちゃんツール",
                                 "OpenCVが入っていないよ。requirements.txtを見てね。")
            return
        self.stop_capture()
        backend = cv2.CAP_DSHOW if sys.platform.startswith("win") else cv2.CAP_ANY
        self.capture = cv2.VideoCapture(parse_index(self.camera_choice.get()), backend)
        self.capture.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        self.capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
        if not self.capture.isOpened():
            messagebox.showerror("きなこちゃんツール",
                                 "キャプチャーボードを開けなかったよ。カメラ番号を変えてみてね。")
            self.capture = None
            return
        self._save_settings(camera_index=parse_index(self.camera_choice.get()))
        self.status.set(f"キャプチャ中: {self.camera_choice.get()}（1920x1080を要求）")
        self._update_frame()

    def stop_capture(self):
        if self.capture is not None:
            self.capture.release()
            self.capture = None
            self.status.set("キャプチャ停止")

    def _update_frame(self):
        if self.capture is None:
            return
        ok, frame = self.capture.read()
        if ok:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            self.current_image = Image.fromarray(rgb)
            self._draw_preview()
        self.after(33, self._update_frame)

    def load_image(self):
        path = filedialog.askopenfilename(
            filetypes=[("画像", "*.png *.jpg *.jpeg *.bmp *.webp")])
        if not path:
            return
        self.stop_capture()
        self.current_image = Image.open(path).convert("RGB")
        self._draw_preview()
        self.status.set(f"静止画を読み込んだよ: {Path(path).name} "
                        f"({self.current_image.width}x{self.current_image.height})")

    def _draw_preview(self):
        if self.current_image is None:
            return
        preview = self.current_image.copy()
        preview.thumbnail((PREVIEW_W, PREVIEW_H))
        draw = ImageDraw.Draw(preview)
        sx = preview.width / self.current_image.width
        sy = preview.height / self.current_image.height
        for i, (x1, y1, x2, y2) in enumerate(MODES[self.mode.get()], 1):
            box = (x1 * self.current_image.width * sx,
                   y1 * self.current_image.height * sy,
                   x2 * self.current_image.width * sx,
                   y2 * self.current_image.height * sy)
            draw.rectangle(box, outline="#ffdd00", width=3)
            draw.text((box[0] + 6, box[1] + 4), str(i), fill="#ffdd00")
        self.photo = ImageTk.PhotoImage(preview)
        self.canvas.delete("all")
        self.canvas.create_image(PREVIEW_W // 2, PREVIEW_H // 2, image=self.photo)

    def save_snapshot(self):
        if self.current_image is None:
            messagebox.showinfo("きなこちゃんツール", "まだ映像がないよ。")
            return
        name = datetime.now().strftime("snapshot_%Y%m%d_%H%M%S.png")
        self.current_image.save(CAPTURE_DIR / name)
        self.status.set(f"スナップショットを保存したよ: data/captures/{name}")

    # ---------- OBS経由の映像取得 ----------
    def start_obs_capture(self):
        settings = self._load_settings()
        self._save_settings(
            obs_port=self.obs_port.get(),
            obs_source=self.obs_source.get(),
            obs_password=self.obs_password.get(),
        )
        try:
            port = int(self.obs_port.get())
        except ValueError:
            messagebox.showerror("きなこちゃんツール", "OBSポートは数字で入れてね")
            return
        client = ObsClient(port=port, password=self.obs_password.get())
        try:
            client.connect()
            inputs = client.list_inputs()
        except (ObsError, OSError) as error:
            messagebox.showerror(
                "きなこちゃんツール",
                f"OBSに接続できなかったよ: {error}\n"
                "OBSの「ツール > obs-websocket設定」でサーバーを有効にして、"
                "ポートとパスワードを確認してね。")
            return
        if not self.obs_source.get().strip() and inputs:
            self.obs_source.set(inputs[0])
        self.obs_client = client
        self._obs_running = True
        self.status.set(
            f"OBSから映像取得中: {self.obs_source.get()}"
            f"（ソース候補: {', '.join(inputs)}）")
        import threading
        threading.Thread(target=self._obs_capture_loop, daemon=True).start()
        self.after(80, self._apply_obs_image)

    def _obs_capture_loop(self):
        import io as _io
        while self._obs_running and self.obs_client is not None:
            try:
                png = self.obs_client.get_source_screenshot(
                    self.obs_source.get().strip())
                self._obs_pending_image = Image.open(_io.BytesIO(png)).convert("RGB")
            except Exception:
                break
            import time
            time.sleep(0.12)

    def _apply_obs_image(self):
        if not self._obs_running:
            return
        if self._obs_pending_image is not None:
            self.current_image = self._obs_pending_image
            self._obs_pending_image = None
            self._draw_preview()
        self.after(80, self._apply_obs_image)

    def stop_obs_capture(self):
        self._obs_running = False
        if self.obs_client is not None:
            self.obs_client.close()
            self.obs_client = None
        self.status.set("OBSからの映像取得を停止したよ")

    # ---------- 読み取り ----------
    def crop_and_read(self):
        if self.current_image is None:
            messagebox.showinfo("きなこちゃんツール", "まず映像か静止画を用意してね。")
            return
        self._draw_preview()
        w, h = self.current_image.size
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        mode_label = self.mode.get()
        for i, (x1, y1, x2, y2) in enumerate(MODES[mode_label], 1):
            crop = self.current_image.crop(
                (int(x1 * w), int(y1 * h), int(x2 * w), int(y2 * h)))
            crop.save(CROP_DIR / f"{stamp}_{i}.png")
            text = try_ocr(crop)
            first_line = text.splitlines()[0] if text else ""
            if first_line:
                self.member_vars[i - 1].set(first_line)
        self.status.set(f"6枠を切り抜いて data/crops/ に保存したよ（{mode_label}）。"
                        "OCR結果は右側で直せるよ。")

    def recognize_opponent(self):
        if self.current_image is None:
            messagebox.showinfo("きなこちゃんツール", "まず映像か静止画を用意してね。")
            return
        results = self.templates.recognize_team(self.current_image)
        unknown = 0
        for var, (name, score) in zip(self.member_vars, results):
            if name:
                var.set(name)
            else:
                unknown += 1
        known = len(self.templates.known_names())
        if unknown:
            self.status.set(
                f"{6 - unknown}匹を認識したよ。分からない{unknown}匹は右側に名前を入れて"
                f"「この6匹を覚える」を押してね（覚えているポケモン: {known}匹）")
        else:
            self.status.set(f"相手6匹を全部認識したよ（覚えているポケモン: {known}匹）")

    def _log_state(self, message):
        try:
            with open(DATA_DIR / "state_log.txt", "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")
        except OSError:
            pass

    def _reset_capture_lock(self):
        # ゲーム落ち・エラー用: ロックも勝敗の記録待ちも初期状態へ
        self.battle.reset()
        self._scene_state = "idle"
        self._log_state("reset button -> idle")
        self.status.set("リセットしたよ。次の選出画面で相手6匹を撮り直すよ")

    def _watch_selection_screen(self):
        """選出で撮影 -> VSでロック -> 勝敗で解除。

        選出画面はVS表示より前にある（さめくん確認済み）。
        ロック中は交換画面が選出画面に似て見えても絶対に撮らない。
        時間では解除しない。解除は勝敗画面（2回連続確認）か
        リセットボタンだけ。
        """
        try:
            if self.auto_watch.get() and self.current_image is not None:
                outcome = result_screen(self.current_image)
                selection = is_selection_screen(self.current_image)
                vs = (not selection) and is_vs_screen(self.current_image)
                action = self.battle.observe(
                    selection=selection, vs=vs, result=outcome)
                if action == "capture":
                    self._scene_state = "selection"
                    self._switch_scene(self.scene_selection.get())
                    self._log_state("selection -> captured (capture once)")
                    self._show_opponent_sprites(
                        crop_sprites(self.current_image))
                elif action == "lock":
                    self._scene_state = "battle"
                    self._switch_scene(self.scene_battle.get())
                    self._log_state("VS -> locked (no capture until result)")
                    self.status.set("VS画面でロックしたよ。対戦中は相手表示を変えないよ")
                elif action in ("win", "lose"):
                    self._scene_state = "idle"
                    self._log_state(f"result {action} -> idle (unlocked)")
                    counts = self._load_settings()
                    key = "wins" if action == "win" else "losses"
                    counts[key] = int(counts.get(key, 0)) + 1
                    self._save_settings(**{key: counts[key]})
                    try:
                        (OUTPUT_DIR / "win.txt").write_text(
                            str(counts.get("wins", 0)), encoding="utf-8")
                        (OUTPUT_DIR / "lose.txt").write_text(
                            str(counts.get("losses", 0)), encoding="utf-8")
                    except OSError:
                        pass
                    self.status.set(
                        f"{'勝ち' if action == 'win' else '負け'}を記録したよ"
                        f"（{counts.get('wins', 0)}勝{counts.get('losses', 0)}敗）。"
                        "次の選出画面で撮り直せるよ")
        except Exception:
            pass
        self.after(700, self._watch_selection_screen)

    def _switch_scene(self, scene_name):
        scene_name = scene_name.strip()
        if not scene_name or not self.auto_scene.get():
            return
        self._save_settings(
            scene_selection=self.scene_selection.get(),
            scene_battle=self.scene_battle.get(),
        )
        try:
            client = ObsClient(port=int(self.obs_port.get()),
                               password=self.obs_password.get())
            client.connect()
            client.set_current_scene(scene_name)
            client.close()
            self.status.set(f"OBSシーンを「{scene_name}」に切り替えたよ")
        except Exception as error:
            self.status.set(f"シーン切り替えに失敗したよ: {error}")

    def _show_opponent_sprites(self, sprites):
        import base64
        import io
        # 名前が分かるポケモンは、アップグレードキットの画像があればそれを使う。
        # なければ赤背景を抜いた切り抜き画像を使う。
        names = [self.templates.recognize(sprite)[0] for sprite in sprites]
        squares = (crop_squares(self.current_image)
                   if self.current_image is not None else sprites)
        display = []
        for name, sprite in zip(names, squares):
            kit_image = BASE_DIR / "upgrade-kit" / "pokemon" / f"{name}.png"
            if name and kit_image.exists():
                try:
                    display.append(Image.open(kit_image).convert("RGBA"))
                    continue
                except OSError:
                    pass
            display.append(cutout(sprite, trim=False))
        images = []
        for image in display:
            buf = io.BytesIO()
            image.save(buf, format="PNG")
            images.append("data:image/png;base64,"
                          + base64.b64encode(buf.getvalue()).decode())
        self.opponent_images = images
        # パニパニツール方式: outputフォルダにも画像を書き出す。
        # OBSに画像ソースとして置くと自動で更新される。
        try:
            for i, image in enumerate(display, 1):
                image.save(OUTPUT_DIR / f"opponent_{i}.png")
            cell_w = max(image.width for image in display)
            cell_h = max(image.height for image in display)
            strip = Image.new("RGBA", (cell_w, cell_h * 6))
            for i, image in enumerate(display):
                strip.paste(image, ((cell_w - image.width) // 2,
                                    i * cell_h + (cell_h - image.height) // 2), image)
            strip.save(OUTPUT_DIR / "opponent_party.png")
            # OBS画像ソース用の固定サイズ右端ストリップ
            strip_w = int(1920 * float(self.strip_width.get()) / 100)
            panel = Image.new("RGB", (strip_w, 1080), (145, 16, 40))
            draw = ImageDraw.Draw(panel)
            badges = (crop_type_badges(self.current_image)
                      if self.current_image is not None else [[]] * 6)
            for i, image in enumerate(display):
                # 固定の正方形切り抜きを、全員同じ大きさで置く
                icon = image.copy().resize((strip_w, strip_w), Image.LANCZOS)
                panel.paste(icon, (0, i * 180 + 6), icon)
                # タイプアイコンを同じ大きさで右下に並べる
                for j, badge_image in enumerate(reversed(badges[i])):
                    badge = badge_image.convert("RGBA").resize(
                        (36, 36), Image.LANCZOS)
                    panel.paste(badge, (strip_w - 40 - j * 40,
                                        i * 180 + 180 - 40), badge)
                draw.line([(0, (i + 1) * 180), (strip_w, (i + 1) * 180)],
                          fill=(255, 180, 190), width=2)
            panel.save(OUTPUT_DIR / "opponent_strip.png")
            if self.current_image is not None:
                w, h = self.current_image.size
                own = self.current_image.crop(
                    (int(0.040 * w), int(0.140 * h), int(0.318 * w), int(0.835 * h)))
                own.save(OUTPUT_DIR / "own_party.png")
        except OSError:
            pass
        # 覚えているポケモンは名前も添える
        for var, sprite in zip(self.member_vars, sprites):
            name, _score = self.templates.recognize(sprite)
            if name:
                var.set(name)
        self.status.set("選出画面を見つけたよ。相手6匹を切り取ってOBS表示に送ったよ。")

    def learn_opponent(self):
        if self.current_image is None:
            messagebox.showinfo("きなこちゃんツール", "まず映像か静止画を用意してね。")
            return
        learned = 0
        for var, sprite in zip(self.member_vars, crop_sprites(self.current_image)):
            if var.get().strip():
                self.templates.learn(var.get(), sprite)
                learned += 1
        self.status.set(
            f"{learned}匹のアイコンを覚えたよ。"
            f"次から同じポケモンは自動で名前が出るよ"
            f"（覚えているポケモン: {len(self.templates.known_names())}匹）")

    # ---------- パーティ ----------
    def save_party(self):
        members = [{"name": v.get().strip()} for v in self.member_vars]
        party = self.store.save_party(self.party_name.get(), members)
        self.refresh_party_list()
        self.status.set(f"パーティ「{party['name']}」をセーブしたよ。")

    def refresh_party_list(self):
        self.parties = self.store.list_parties()
        self.party_list.delete(0, tk.END)
        for party in self.parties:
            names = "、".join(m.get("name", "") for m in party["members"] if m.get("name"))
            self.party_list.insert(tk.END, f"{party['name']}（{names}）")

    def _selected_party(self):
        selection = self.party_list.curselection()
        if not selection:
            return None
        return self.parties[selection[0]]

    def on_party_selected(self, _event=None):
        party = self._selected_party()
        if not party:
            return
        self.party_name.set(party["name"])
        for var, member in zip(self.member_vars, party["members"]):
            var.set(member.get("name", ""))

    def delete_party(self):
        party = self._selected_party()
        if not party:
            messagebox.showinfo("きなこちゃんツール", "削除するパーティを選んでね。")
            return
        if messagebox.askyesno("きなこちゃんツール",
                               f"パーティ「{party['name']}」を削除する？"):
            self.store.delete_party(party["id"])
            self.refresh_party_list()
            self.status.set(f"パーティ「{party['name']}」を削除したよ。")

    # ---------- OBS出力 ----------
    def _copy_text(self, text, label):
        self.clipboard_clear()
        self.clipboard_append(text)
        self.update()
        if hasattr(self, "status"):
            self.status.set(f"{label}をコピーしたよ: {text}")

    def copy_overlay_url(self):
        # OBSのブラウザソースにそのまま貼れるURL（http固定）
        self._copy_text("http://localhost:8765/", "ブラウザソースURL")

    def copy_strip_path(self):
        self._copy_text(str(OUTPUT_DIR / "opponent_strip.png"),
                        "帯画像の場所")

    def start_overlay(self):
        try:
            url = self.overlay.start()
        except OSError as error:
            messagebox.showerror("きなこちゃんツール",
                                 f"OBS出力を開始できなかったよ: {error}")
            return
        if not getattr(self, "_overlay_syncing", False):
            self._overlay_syncing = True
            self._sync_overlay()
        self.status.set(f"OBS出力中: {url} をOBSのブラウザソースに登録してね"
                        "（幅1920・高さ1080）")
        messagebox.showinfo(
            "きなこちゃんツール",
            f"OBS出力を開始したよ。\n\nOBSで「ブラウザ」ソースを追加して、"
            f"URLに {url} 、幅1920、高さ1080を設定してね。")

    def _sync_overlay(self):
        self.overlay.update_state(
            opponent=[v.get().strip() for v in self.member_vars],
            opponent_images=self.opponent_images,
            active=self.active_slot.get(),
        )
        self.after(500, self._sync_overlay)

    # ---------- アップデート ----------
    def check_update(self):
        try:
            manifest = updater.check_for_update()
        except Exception as error:
            messagebox.showinfo("きなこちゃんツール", str(error))
            return
        if manifest is None:
            messagebox.showinfo("きなこちゃんツール",
                                f"今のバージョン v{updater.CURRENT_VERSION} が最新だよ。")
            return
        notes = manifest.get("notes", "")
        if not messagebox.askyesno(
                "きなこちゃんツール",
                f"新しいバージョン v{manifest.get('version')} があるよ。\n{notes}\n\n"
                "アップデートする？（セーブデータはそのまま残るよ）"):
            return
        try:
            new_version = updater.download_and_apply(manifest)
        except Exception as error:
            messagebox.showerror("きなこちゃんツール", str(error))
            return
        messagebox.showinfo(
            "きなこちゃんツール",
            f"v{new_version} にアップデートしたよ。アプリを再起動してね。")
        self.on_close()

    def on_close(self):
        self.stop_capture()
        self.destroy()


if __name__ == "__main__":
    KinakoTool().mainloop()
