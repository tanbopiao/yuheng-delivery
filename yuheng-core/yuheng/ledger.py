"""真值账本：只增，不覆盖。

设计契约：
1. 追加是唯一写法 —— 账本没有修改与删除接口，写错只能写一条更正；
2. 条目分型 —— fact（事实）/ plan（计划）/ inference（推断）分开记，
   计划不是事实，推断不是事实，任何时刻可按型核查；
3. 链式防篡改 —— 每条 entry 携带前一条的哈希（prev_hash），
   改动历史中任何一条，其后全部条目的哈希校验即失败；
4. 时间即证据 —— 每条带绝对时刻（含时区），不用相对时间。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=8))

FACT = "fact"
PLAN = "plan"
INFERENCE = "inference"
KINDS = (FACT, PLAN, INFERENCE)


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def entry_hash(seq: int, ts: str, kind: str, payload: dict, prev: str) -> str:
    material = json.dumps(
        {"seq": seq, "ts": ts, "kind": kind, "payload": payload, "prev": prev},
        ensure_ascii=False, sort_keys=True,
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


class TruthLedger:
    """JSONL 追加式真值账本，天然哈希链。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._rows: list[dict] = []
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line:
                    self._rows.append(json.loads(line))

    # ---------- 读 ----------
    @property
    def entries(self) -> tuple[dict, ...]:
        return tuple(self._rows)

    def __len__(self) -> int:
        return len(self._rows)

    def last(self) -> dict | None:
        return self._rows[-1] if self._rows else None

    def facts(self) -> list[dict]:
        return [r for r in self._rows if r["kind"] == FACT]

    def query(self, **match) -> list[dict]:
        """按字段精确过滤，例如 query(kind=FACT, topic='巡检')。"""
        out = []
        for r in self._rows:
            merged = dict(r, **r["payload"])
            if all(merged.get(k) == v for k, v in match.items()):
                out.append(r)
        return out

    # ---------- 写：只有 append ----------
    def append(self, kind: str, payload: dict, corrects: int | None = None) -> dict:
        if kind not in KINDS:
            raise ValueError(f"kind 必须是 {KINDS} 之一，收到 {kind!r}")
        prev_row = self._rows[-1] if self._rows else None
        prev_hash = prev_row["hash"] if prev_row else "GENESIS"
        seq = (prev_row["seq"] + 1) if prev_row else 1
        ts = now_iso()
        h = entry_hash(seq, ts, kind, payload, prev_hash)
        row = {
            "seq": seq, "ts": ts, "kind": kind,
            "corrects": corrects, "payload": payload,
            "prev_hash": prev_hash, "hash": h,
        }
        # 追加是唯一落盘方式：open 永远是 "a" 模式
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        self._rows.append(row)
        return row

    def correct(self, seq: int, payload: dict) -> dict:
        """写错不删：追加一条指向原条目的更正。"""
        if not any(r["seq"] == seq for r in self._rows):
            raise KeyError(f"找不到 seq={seq}，无法更正")
        return self.append(FACT, payload, corrects=seq)

    # ---------- 校验 ----------
    def verify(self) -> dict:
        """重放整条哈希链；历史任何一处被改动都会在此暴露。"""
        prev = "GENESIS"
        for r in self._rows:
            expect = entry_hash(r["seq"], r["ts"], r["kind"], r["payload"], prev)
            if r["prev_hash"] != prev or r["hash"] != expect:
                return {"ok": False, "broken_at_seq": r["seq"]}
            prev = r["hash"]
        return {"ok": True, "entries": len(self._rows), "head": prev}
