"""きなこちゃんツール: OBS出力（ブラウザソース用オーバーレイ）。

アプリ内で小さなWebサーバーを起動し、OBSのブラウザソースに
http://localhost:8765/ を登録すると、配信画面に重ねて表示できる。
右側に相手6匹、下部にダメージ計算バーを出すレイアウト。
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OVERLAY_HTML = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<title>きなこちゃんツール OBS出力</title>
<style>
  html, body { margin:0; padding:0; width:1920px; height:1080px;
               background:transparent; overflow:hidden;
               font-family:"Yu Gothic UI","Meiryo",sans-serif; }
  #opponent { position:absolute; top:0; right:0; width:360px; height:900px;
              background:rgba(180,30,40,0.85); color:#fff;
              box-sizing:border-box; padding:16px; }
  #opponent h1 { font-size:28px; margin:0 0 12px; }
  .slot { background:rgba(255,255,255,0.15); border:3px solid transparent;
          border-radius:12px; padding:14px; margin-bottom:12px;
          font-size:30px; min-height:44px; }
  .slot img { height:92px; display:block; margin:0 auto; }
  .slot .name { text-align:center; font-size:26px; }
  .slot.active { border-color:#ffdd00; background:rgba(255,221,0,0.35); }
  .slot.fainted { opacity:0.45; }
  #damage { position:absolute; left:0; bottom:0; width:1920px; height:180px;
            background:rgba(30,80,180,0.88); color:#fff;
            box-sizing:border-box; padding:20px 28px; font-size:34px; }
</style>
</head>
<body>
  <div id="opponent"><h1>相手のパーティ</h1><div id="slots"></div></div>
  <div id="damage"></div>
<script>
async function refresh() {
  try {
    const res = await fetch('/state.json', {cache:'no-store'});
    const state = await res.json();
    const slots = document.getElementById('slots');
    slots.innerHTML = '';
    (state.opponent || []).forEach((name, i) => {
      const div = document.createElement('div');
      div.className = 'slot'
        + (state.active === i + 1 ? ' active' : '')
        + ((state.fainted || []).includes(i + 1) ? ' fainted' : '');
      const img = (state.opponent_images || [])[i];
      if (img) {
        const el = document.createElement('img');
        el.src = img;
        div.appendChild(el);
      }
      const label = document.createElement('div');
      label.className = 'name';
      label.textContent = name || '';
      div.appendChild(label);
      slots.appendChild(div);
    });
    document.getElementById('damage').textContent = state.damage_text || '';
  } catch (e) { /* 次の更新で再試行 */ }
}
refresh();
setInterval(refresh, 500);
</script>
</body>
</html>
"""


class OverlayServer:
    def __init__(self, port: int = 8765):
        self.port = port
        self.state = {"opponent": [""] * 6, "opponent_images": [""] * 6, "active": 0,
                      "fainted": [], "damage_text": ""}
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return f"http://localhost:{self.port}/"

    def update_state(self, **kwargs) -> None:
        self.state.update(kwargs)

    def start(self) -> str:
        if self._server is not None:
            return self.url
        overlay = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path in ("/", "/index.html"):
                    body = OVERLAY_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                elif self.path == "/state.json":
                    body = json.dumps(overlay.state, ensure_ascii=False).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                else:
                    self.send_response(404)
                    body = b"not found"
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        daemon=True)
        self._thread.start()
        return self.url

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server = None
