"""哈希锁档：资产入账即封存，漂移必被察觉。

信任不建立在「假设没人改」上，而建立在可复算的一致性上：
  register  把资产的 SHA-256 写入锁档册；
  verify    重新计算并与锁档册比对，不一致即为「漂移」——系统自己报警。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .ledger import TruthLedger, FACT


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class SealRegistry:
    """哈希锁档册。封存记录同步落一条真值账本事实。"""

    def __init__(self, ledger: TruthLedger):
        self.ledger = ledger
        self._sealed: dict[str, dict] = {}

    def register(self, asset_id: str, data: bytes, note: str = "") -> dict:
        rec = {
            "asset_id": asset_id,
            "alg": "sha256",
            "hash": sha256_bytes(data),
            "size": len(data),
            "note": note,
        }
        self._sealed[asset_id] = rec
        self.ledger.append(FACT, {"event": "seal.register", **rec})
        return dict(rec)

    def register_file(self, asset_id: str, path: str | Path, note: str = "") -> dict:
        p = Path(path)
        return self.register(asset_id, p.read_bytes(), note or str(p))

    def verify(self, asset_id: str, data: bytes) -> dict:
        """比对新内容与锁档哈希；无记录视为未封存。"""
        rec = self._sealed.get(asset_id)
        if rec is None:
            return {"ok": False, "reason": "NOT_SEALED", "asset_id": asset_id}
        current = sha256_bytes(data)
        drifted = current != rec["hash"]
        if drifted:
            self.ledger.append(FACT, {
                "event": "seal.drift", "asset_id": asset_id,
                "sealed_hash": rec["hash"], "current_hash": current,
            })
        return {"ok": not drifted, "asset_id": asset_id, "drifted": drifted}

    def snapshot(self) -> str:
        """锁档册自身的可验证快照（供冷备/对外出示）。"""
        return sha256_bytes(
            json.dumps(self._sealed, ensure_ascii=False, sort_keys=True).encode("utf-8")
        )
