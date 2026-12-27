"""party_store の動作テスト。python test_party_store.py で実行。"""
import tempfile
from pathlib import Path

from party_store import PartyStore


def main():
    with tempfile.TemporaryDirectory() as tmp:
        store = PartyStore(Path(tmp) / "parties.json")
        assert store.list_parties() == []

        members = [{"name": n} for n in
                   ["リザードン", "ハガネール", "ゲンガー",
                    "シャンデラ", "エルフーン", "ジジーロン"]]
        p1 = store.save_party("テストパーティ1", members)
        p2 = store.save_party("テストパーティ2", members)
        assert len(store.list_parties()) == 2
        assert store.get_party(p1["id"])["name"] == "テストパーティ1"

        assert store.delete_party(p1["id"]) is True
        assert store.delete_party(p1["id"]) is False
        parties = store.list_parties()
        assert len(parties) == 1 and parties[0]["id"] == p2["id"]

        # 再読み込みしても残っていること
        store2 = PartyStore(Path(tmp) / "parties.json")
        assert len(store2.list_parties()) == 1
    print("OK: party_store テスト合格")


if __name__ == "__main__":
    main()
