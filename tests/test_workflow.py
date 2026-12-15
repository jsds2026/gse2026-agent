"""能力组合流程测试：纯状态机（use_llm=False，不花 Token）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from workflow import run_workflow, ARCHIVE_PATH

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


# 备份归档文件
had_archive = ARCHIVE_PATH.exists()
original = ARCHIVE_PATH.read_text(encoding="utf-8") if had_archive else None

print("=== 测试 1：全部确认，完整流程走通 ===")
r = run_workflow(fresh=True, user_confirm_submit=True, user_confirm_send=True, use_llm=False)
check("共 8 个步骤", len(r.steps) == 8)
check("ehall 已提交", any("已提交" in s["detail"] for s in r.steps))
check("邮件已发送", any("已发送" in s["detail"] for s in r.steps))
check("结果已归档", r.archived is True)
detail = "\n".join(s["detail"] for s in r.steps)
check("注入了成长规则", "成长规则" in detail or "规则" in detail)

print("\n=== 测试 2：用户不确认，拒绝提交/发送 ===")
r2 = run_workflow(fresh=True, user_confirm_submit=False, user_confirm_send=False, use_llm=False)
d2 = "\n".join(s["detail"] for s in r2.steps)
check("ehall 未提交", "已拒绝提交" in d2 or "未确认" in d2)
check("邮件未发送", "未发送" in d2 or "未确认" in d2)
check("未归档", r2.archived is False)

print("\n=== 测试 3：手机看板有任务与时间线 ===")
from phone_gateway import PhoneGateway
gw = PhoneGateway()
tasks = gw.view_tasks()
check("有发起的任务", len(tasks) >= 1 and tasks[-1]["status"] == "done")
check("时间线有确认记录", any("确认" in e["text"] for e in gw.timeline()))

# 恢复归档文件
if had_archive:
    ARCHIVE_PATH.write_text(original, encoding="utf-8")
else:
    ARCHIVE_PATH.unlink(missing_ok=True)

print(f"\n结果：{passed} 通过，{failed} 失败")
sys.exit(1 if failed else 0)
