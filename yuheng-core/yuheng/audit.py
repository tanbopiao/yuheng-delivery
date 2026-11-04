"""审计链：谁、何时、依据什么、做了什么——每一步可回溯。

系统行为没有玄学，只有可查的因果。审计事件与真值账本同构（哈希链），
但关注点不同：账本记「世界发生了什么」，审计链记「体系做了什么」。
"""

from __future__ import annotations

import json
from pathlib import Path

from .ledger import entry_hash, now_iso

ACTION_WRITE = "write"
ACTION_SEAL = "seal"
ACTION_PUBLISH = "publish"
ACTION_ESCALATE = "escalate"
ACTION_OVERRIDE = "override"


class AuditChain:
    """链式审计日志：事件逐条追加，任何中间改动会破坏整条链。"""

    def __init__(self, path: str | Path, actor: str = "system"):
        self.path = Path(path)
        self.actor = actor
        self._rows: list[dict] = []
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self._rows.append(json.loads(line))

    def record(self, action: str, details: dict) -> dict:
        prev = self._rows[-1]["hash"] if self._rows else "GENESIS"
        seq = (self._rows[-1]["seq"] + 1) if self._rows else 1
        ts = now_iso()
        h = entry_hash(seq, ts, action, details, prev)
        row = {
            "seq": seq, "ts": ts, "actor": self.actor,
            "action": action, "details": details,
            "prev_hash": prev, "hash": h,
        }
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        self._rows.append(row)
        return row

    def trace(self, **match) -> list[dict]:
        """回溯：按 actor/action/details 字段过滤审计事件。"""
        out = []
        for r in self._rows:
            merged = dict(r, **r["details"])
            if all(merged.get(k) == v for k, v in match.items()):
                out.append(r)
        return out

    def verify(self) -> dict:
        prev = "GENESIS"
        for r in self._rows:
            expect = entry_hash(r["seq"], r["ts"], r["action"], r["details"], prev)
            if r["prev_hash"] != prev or r["hash"] != expect:
                return {"ok": False, "broken_at_seq": r["seq"]}
            prev = r["hash"]
        return {"ok": True, "events": len(self._rows), "head": prev}
