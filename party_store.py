"""きなこちゃんツール: パーティの保存・読み込み・削除。

パーティは無制限に保存でき、JSONファイルに残る。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path


class PartyStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write([])

    def _read(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (json.JSONDecodeError, OSError):
            return []

    def _write(self, parties: list[dict]) -> None:
        self.path.write_text(
            json.dumps(parties, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def list_parties(self) -> list[dict]:
        return self._read()

    def save_party(self, name: str, members: list[dict]) -> dict:
        parties = self._read()
        party = {
            "id": uuid.uuid4().hex,
            "name": name.strip() or "名前なしパーティ",
            "members": members,
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        parties.append(party)
        self._write(parties)
        return party

    def delete_party(self, party_id: str) -> bool:
        parties = self._read()
        kept = [p for p in parties if p.get("id") != party_id]
        if len(kept) == len(parties):
            return False
        self._write(kept)
        return True

    def get_party(self, party_id: str) -> dict | None:
        for party in self._read():
            if party.get("id") == party_id:
                return party
        return None
