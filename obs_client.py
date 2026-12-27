"""obs-websocket v5 の最小クライアント。

OBS内の映像ソースのスクリーンショット取得とシーン切り替えに使う。
追加ライブラリなしで動くよう、WebSocketの通信を自前で実装している。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct


class ObsError(RuntimeError):
    pass


class ObsClient:
    def __init__(self, host: str = "127.0.0.1", port: int = 4455,
                 password: str = ""):
        self.host = host
        self.port = port
        self.password = password
        self.sock: socket.socket | None = None
        self._request_id = 0
        self._buffer = b""

    # ---------- 接続 ----------
    def connect(self) -> None:
        self.sock = socket.create_connection((self.host, self.port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        handshake = (
            f"GET / HTTP/1.1\r\nHost: {self.host}:{self.port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
            "Sec-WebSocket-Protocol: obswebsocket.json\r\n\r\n"
        )
        self.sock.sendall(handshake.encode())
        response = b""
        while b"\r\n\r\n" not in response:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ObsError("OBSとの接続が切れたよ")
            response += chunk
        if b"101" not in response.split(b"\r\n", 1)[0]:
            raise ObsError("OBSに接続できなかったよ。ポートを確認してね")
        self._buffer = response.split(b"\r\n\r\n", 1)[1]

        hello = self._receive_message()
        if hello.get("op") != 0:
            raise ObsError("OBSからの挨拶が想定と違ったよ")
        data = hello.get("d", {})
        identify = {"rpcVersion": 1}
        auth = data.get("authentication")
        if auth:
            if not self.password:
                raise ObsError("OBSのパスワードが必要だよ")
            secret = base64.b64encode(hashlib.sha256(
                (self.password + auth["salt"]).encode()).digest()).decode()
            identify["authentication"] = base64.b64encode(hashlib.sha256(
                (secret + auth["challenge"]).encode()).digest()).decode()
        self._send_message({"op": 1, "d": identify})
        identified = self._receive_message()
        if identified.get("op") != 2:
            raise ObsError("OBSの認証に失敗したよ。パスワードを確認してね")

    def close(self) -> None:
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    # ---------- リクエスト ----------
    def request(self, request_type: str, request_data: dict | None = None) -> dict:
        if self.sock is None:
            raise ObsError("OBSに接続していないよ")
        self._request_id += 1
        request_id = str(self._request_id)
        self._send_message({"op": 6, "d": {
            "requestType": request_type,
            "requestId": request_id,
            "requestData": request_data or {},
        }})
        while True:
            message = self._receive_message()
            if message.get("op") != 7:
                continue  # イベントなどは読み飛ばす
            data = message.get("d", {})
            if data.get("requestId") != request_id:
                continue
            status = data.get("requestStatus", {})
            if not status.get("result"):
                raise ObsError(
                    f"OBSリクエストに失敗したよ: {status.get('comment', request_type)}")
            return data.get("responseData", {})

    def get_source_screenshot(self, source_name: str,
                              width: int = 1920, height: int = 1080) -> bytes:
        """映像ソースのスクリーンショットをJPEGバイト列で返す（高速化のため）。"""
        data = self.request("GetSourceScreenshot", {
            "sourceName": source_name,
            "imageFormat": "jpg",
            "imageWidth": width,
            "imageHeight": height,
            "imageCompressionQuality": 80,
        })
        image_data = data.get("imageData", "")
        if "," in image_data:
            image_data = image_data.split(",", 1)[1]
        return base64.b64decode(image_data)

    def list_inputs(self) -> list[str]:
        data = self.request("GetInputList")
        return [item.get("inputName", "") for item in data.get("inputs", [])]

    def set_current_scene(self, scene_name: str) -> None:
        self.request("SetCurrentProgramScene", {"sceneName": scene_name})

    # ---------- WebSocketフレーム ----------
    def _send_message(self, payload: dict) -> None:
        data = json.dumps(payload).encode("utf-8")
        mask = os.urandom(4)
        header = bytearray([0x81])
        length = len(data)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", length)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", length)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.sock.sendall(bytes(header) + masked)

    def _read_exact(self, count: int) -> bytes:
        while len(self._buffer) < count:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ObsError("OBSとの接続が切れたよ")
            self._buffer += chunk
        result, self._buffer = self._buffer[:count], self._buffer[count:]
        return result

    def _receive_message(self) -> dict:
        payload = b""
        while True:
            first, second = self._read_exact(2)
            fin = first & 0x80
            opcode = first & 0x0F
            length = second & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read_exact(8))[0]
            if second & 0x80:
                mask = self._read_exact(4)
            else:
                mask = None
            data = self._read_exact(length) if length else b""
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if opcode == 8:
                raise ObsError("OBSとの接続が閉じられたよ")
            if opcode in (9, 10):
                continue
            payload += data
            if fin:
                return json.loads(payload.decode("utf-8"))
