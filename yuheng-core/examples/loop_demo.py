"""60 秒跑通一个最小治理闭环。

一个智能体小班：写工作日志、产出报告、封存成果。
日常事务自治推进；碰到敏感动作，围栏直接升级，不越权。
跑完用 verify() 验整条链，再试着改一条历史，看漂移怎么当场暴露。
"""

import tempfile
from pathlib import Path

from yuheng import audit as audit_mod
from yuheng import fence as fence_mod
from yuheng import seal as seal_mod
from yuheng.gateway import MemoryGateway
from yuheng.ledger import FACT, PLAN, TruthLedger


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="yuheng-demo-"))

    # 1) 搭四件套：围栏、账本、锁档册、审计链，网关统一收口
    fence = fence_mod.GovernanceFence(default=fence_mod.ALLOW)
    fence.add("memory.write.*secret*", fence_mod.DENY, "明令禁止外发")
    fence.add("memory.write.publish*", fence_mod.ESCALATE, "对外发布须裁决")

    ledger = TruthLedger(tmp / "ledger.jsonl")
    seals = seal_mod.SealRegistry(ledger)
    chain = audit_mod.AuditChain(tmp / "audit.log", actor="demo-agent")
    gw = MemoryGateway(ledger, fence, chain, operator="demo-agent")

    # 2) 自治区：日常写入直接放行
    print(gw.write(FACT, {"event": "晨检完成", "result": "全绿"}, topic="巡检"))
    print(gw.write(PLAN, {"plan": "下午修补缺口", "owner": "demo"}, topic="排期"))

    # 3) 红线区：外发被拦，发布被升级
    print(gw.write(FACT, {"note": "内部资料"}, topic="secret"))
    print(gw.write(FACT, {"note": "准备发出去"}, topic="publish"))

    # 4) 产出即封存：哈希入账，改动必被察觉
    report = "闭环运行日报：全绿，2 项自治，1 项升级。"
    seals.register("daily-report-1", report.encode("utf-8"), note="示例日报")
    print("原样复验：", seals.verify("daily-report-1", report.encode("utf-8")))
    print("篡改复验：", seals.verify("daily-report-1", (report + "被改").encode("utf-8")))

    # 5) 收班核对：整条账本 + 整条审计链重放
    print("账本校验：", ledger.verify())
    print("审计校验：", chain.verify())
    print("升级事件回溯：", [r["details"] for r in chain.trace(result="ESCALATED")])


if __name__ == "__main__":
    main()
