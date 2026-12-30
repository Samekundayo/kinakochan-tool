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
  html, body { margin:0; padding:0; width:100vw; height:100vh;
               background:transparent; overflow:hidden;
               font-family:"Yu Gothic UI","Meiryo",sans-serif; }
  #opponent { position:absolute; top:0; right:0; width:7.8125vw; height:100vh;
              background:linear-gradient(180deg,#a1122c,#7d0d24); color:#fff;
              box-sizing:border-box; padding:0; }
  #opponent h1 { display:none; }
  .slot { height:16.6667vh; box-sizing:border-box; padding:1vh 0.3vw 0.4vh;
          border-bottom:2px solid rgba(255,255,255,0.35);
          display:flex; flex-direction:column; align-items:center;
          justify-content:center; }
  .slot img { max-height:11.85vh; max-width:88%; display:block;
              filter:drop-shadow(0 4px 6px rgba(0,0,0,0.45)); }
  .slot .name { text-align:center; font-size:1.76vh; font-weight:bold;
                text-shadow:0 2px 3px rgba(0,0,0,0.6); margin-top:2px; }
  .slot.active { background:rgba(255,221,0,0.38);
                 box-shadow:inset 0 0 0 4px #ffdd00; }
  .slot.fainted { opacity:0.4; filter:grayscale(80%); }
  #damage { position:absolute; left:0; bottom:0; width:92.1875vw; height:11.11vh;
            background:rgba(30,80,180,0.88); color:#fff;
            box-sizing:border-box; padding:1.5vh 1.25vw; font-size:2.96vh; }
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
    const w = state.strip_width_percent || 7.8125;
    const opp = document.getElementById('opponent');
    opp.style.width = w + 'vw';
    const ox = state.strip_offset_x || 0;
    const oy = state.strip_offset_y || 0;
    if (state.strip_side === 'left') { opp.style.left = ox + 'vw'; opp.style.right = 'auto'; }
    else { opp.style.right = ox + 'vw'; opp.style.left = 'auto'; }
    opp.style.top = oy + 'vh';
    opp.style.height = (state.strip_height_percent || 100) + 'vh';
    document.getElementById('damage').style.width = (100 - w) + 'vw';
    document.getElementById('damage').style.left = state.strip_side === 'left' ? w + 'vw' : '0';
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
                      "fainted": [], "damage_text": "",
                      "strip_width_percent": 7.8125, "strip_side": "right",
                      "strip_offset_x": 0, "strip_offset_y": 0,
                      "strip_height_percent": 100}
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
