"""玉衡全量用例：python -m unittest discover -s tests -v"""

import tempfile
import unittest
from pathlib import Path

from yuheng import audit as audit_mod
from yuheng import fence as fence_mod
from yuheng import seal as seal_mod
from yuheng.gateway import MemoryGateway
from yuheng.ledger import FACT, INFERENCE, PLAN, TruthLedger


def fresh():
    tmp = Path(tempfile.mkdtemp(prefix="yuheng-test-"))
    fence = fence_mod.GovernanceFence(default=fence_mod.ALLOW)
    ledger = TruthLedger(tmp / "ledger.jsonl")
    chain = audit_mod.AuditChain(tmp / "audit.log")
    return tmp, fence, ledger, chain


class TestLedger(unittest.TestCase):
    def test_append_only_and_kinds(self):
        _, _, ledger, _ = fresh()
        ledger.append(FACT, {"event": "a"})
        ledger.append(PLAN, {"plan": "b"})
        ledger.append(INFERENCE, {"guess": "c"})
        self.assertEqual(len(ledger), 3)
        with self.assertRaises(ValueError):
            ledger.append("rumor", {"x": 1})

    def test_hash_chain_detects_tampering(self):
        tmp, _, ledger, _ = fresh()
        ledger.append(FACT, {"event": "first"})
        ledger.append(FACT, {"event": "second"})
        path = tmp / "ledger.jsonl"
        # 直接改文件：模拟绕过账本篡改历史
        rows = path.read_text(encoding="utf-8").splitlines()
        import json
        row = json.loads(rows[0])
        row["payload"]["event"] = "被篡改"
        rows[0] = json.dumps(row, ensure_ascii=False)
        path.write_text("\n".join(rows) + "\n", encoding="utf-8")
        tampered = TruthLedger(path)
        self.assertFalse(tampered.verify()["ok"])

    def test_correction_keeps_history(self):
        _, _, ledger, _ = fresh()
        row = ledger.append(FACT, {"event": "写错了"})
        ledger.correct(row["seq"], {"event": "写错了，更正：实际是另一回事"})
        self.assertEqual(len(ledger.facts()), 2)
        self.assertEqual(ledger.entries[0]["payload"]["event"], "写错了")

    def test_reload_from_disk(self):
        tmp, _, ledger, _ = fresh()
        ledger.append(FACT, {"event": "持久化"})
        again = TruthLedger(tmp / "ledger.jsonl")
        self.assertEqual(len(again), 1)
        self.assertTrue(again.verify()["ok"])

    def test_seal_drift_alarm(self):
        _, _, ledger, _ = fresh()
        seals = seal_mod.SealRegistry(ledger)
        seals.register("doc", b"v1")
        self.assertTrue(seals.verify("doc", b"v1")["ok"])
        drifted = seals.verify("doc", b"v2")
        self.assertFalse(drifted["ok"])
        self.assertTrue(drifted["drifted"])
        # 漂移本身入账为事实
        self.assertTrue(any(e["payload"].get("event") == "seal.drift"
                            for e in ledger.facts()))


class TestFence(unittest.TestCase):
    def test_order_and_defaults(self):
        fence = fence_mod.GovernanceFence(default=fence_mod.ESCALATE)
        fence.add("deploy.prod*", fence_mod.ESCALATE, "生产发布须裁决")
        fence.add("deploy.*", fence_mod.ALLOW, "测试部署自治")
        self.assertEqual(fence.check("deploy.test")["verdict"], fence_mod.ALLOW)
        self.assertEqual(fence.check("deploy.prod-api")["verdict"], fence_mod.ESCALATE)
        self.assertEqual(fence.check("unknown.thing")["verdict"], fence_mod.ESCALATE)

    def test_deny_blocks(self):
        fence = fence_mod.GovernanceFence()
        fence.add("send.out*", fence_mod.DENY)
        self.assertEqual(fence.check("send.out.now")["verdict"], fence_mod.DENY)
        self.assertFalse(fence.is_autonomous("send.out.now"))


class TestGateway(unittest.TestCase):
    def test_write_path_allow_deny_escalate(self):
        _, fence, ledger, chain = fresh()
        fence.add("memory.write.outside*", fence_mod.DENY, "外发禁止")
        fence.add("memory.write.release*", fence_mod.ESCALATE, "发布须裁决")
        gw = MemoryGateway(ledger, fence, chain)

        ok = gw.write(FACT, {"event": "日常"}, topic="巡检")
        self.assertTrue(ok["ok"])

        denied = gw.write(FACT, {"x": 1}, topic="outside")
        self.assertEqual(denied["verdict"], "DENIED")
        self.assertEqual(len(ledger), 1)  # 被拦的内容不落账（账上只有那条放行的）

        esc = gw.write(FACT, {"x": 1}, topic="release")
        self.assertEqual(esc["verdict"], "ESCALATED")

        # 被拦与升级都有审计回执
        self.assertEqual(len(chain.trace(result="DENIED")), 1)
        self.assertEqual(len(chain.trace(result="ESCALATED")), 1)

    def test_health_reports_chain_status(self):
        _, fence, ledger, chain = fresh()
        gw = MemoryGateway(ledger, fence, chain)
        gw.write(FACT, {"event": "x"}, topic="t")
        self.assertTrue(gw.health()["ledger"]["ok"])
        self.assertTrue(gw.health()["audit"]["ok"])

    def test_tamper_audit_then_detect(self):
        tmp, fence, ledger, chain = fresh()
        gw = MemoryGateway(ledger, fence, chain)
        gw.write(FACT, {"event": "one"}, topic="t")
        gw.write(FACT, {"event": "two"}, topic="t")
        p = tmp / "audit.log"
        import json
        rows = p.read_text(encoding="utf-8").splitlines()
        r = json.loads(rows[0])
        r["details"]["event"] = "伪造"
        rows[0] = json.dumps(r, ensure_ascii=False)
        p.write_text("\n".join(rows) + "\n", encoding="utf-8")
        reloaded = audit_mod.AuditChain(tmp / "audit.log")
        self.assertFalse(MemoryGateway(ledger, fence, reloaded).health()["audit"]["ok"])


if __name__ == "__main__":
    unittest.main()
