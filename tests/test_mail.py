"""Mail 模块测试：不调用真实模型，只验证状态机与幂等性（用人工草稿）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from mock_smail import MockSmail, Message

passed = 0
failed = 0


def check(name, cond):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}")


print("=== 测试 1：收新邮件 + 历史关联 ===")
box = MockSmail(fresh=True)
new = box.fetch_new()
check("初始有 3 封新邮件", len(new) == 3)
thread = box.get_thread("m001")
check("m001 线程含 2 封（历史关联）", len(thread) == 2 and thread[0].id == "m001")

print("\n=== 测试 2：草稿未确认不发送 ===")
box.save_draft("m001", "Re: 奖学金通知", "【草稿正文】请补充材料")
check("草稿状态为 draft", box.get_draft("m001")["status"] == "draft")
check("尚未发送", len(box.list_sent()) == 0)

print("\n=== 测试 3：幂等——重复检查不重复处理 ===")
box.mark_processed("m001")
box.mark_processed("m001")  # 重复调用
check("m001 标记为已处理", box.is_processed("m001"))
check("processed_ids 无重复", box.state["processed_ids"].count("m001") == 1)
check("再取新邮件只剩 2 封", len(box.fetch_new()) == 2)

print("\n=== 测试 4：幂等——同一封只能发送一次 ===")
r1 = box.approve_send("m001")
r2 = box.approve_send("m001")
check("首次发送成功", r1["ok"] is True)
check("二次发送被拒（already_sent）", r2["ok"] is False and r2["reason"] == "already_sent")
check("sent_ids 只有一条", len(box.state["sent_ids"]) == 1)
check("草稿状态变为 sent", box.get_draft("m001")["status"] == "sent")

print("\n=== 测试 5：用户编辑草稿生效 ===")
box.save_draft("m002", "Re: 补充通知", "原文草稿")
box.edit_draft("m002", body="用户修改后的正文")
check("编辑后正文更新", box.get_draft("m002")["body"] == "用户修改后的正文")
check("编辑不改状态", box.get_draft("m002")["status"] == "draft")

print("\n=== 测试 6：无草稿不能发送 ===")
r3 = box.approve_send("m003")
check("无草稿发送被拒", r3["ok"] is False and r3["reason"] == "no_draft")

print(f"\n结果：{passed} 通过，{failed} 失败")
sys.exit(1 if failed else 0)
