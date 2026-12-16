"""能力组合流程测试：纯状态机（use_llm=False，不花 Token）。

覆盖：两次独立审批、手机 request_id 绑定、取消/超时分支、任务状态。
"""
import atexit
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from workflow import run_workflow, ARCHIVE_PATH
from phone_gateway import PhoneGateway
from mock_ehall import MockEhall
from mock_smail import MockSmail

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


# 备份归档文件，脚本无论成功/失败退出都恢复
had_archive = ARCHIVE_PATH.exists()
original = ARCHIVE_PATH.read_text(encoding="utf-8") if had_archive else None


def _restore_archive():
    if had_archive:
        ARCHIVE_PATH.write_text(original, encoding="utf-8")
    else:
        ARCHIVE_PATH.unlink(missing_ok=True)


atexit.register(_restore_archive)


def _approvals(task_id):
    return [
        req for req in PhoneGateway().state.get("pending_confirm", [])
        if req.get("task_id") == task_id
    ]


def _task_status(task_id):
    return next(t["status"] for t in PhoneGateway().view_tasks() if t["id"] == task_id)


def _phone_enacts(answers):
    """模拟手机依次点按钮：每出现一张新审批卡片，取一个答复点掉。"""
    seen = set()
    picked = []

    def run():
        for answer in answers:
            deadline = time.time() + 8
            while time.time() < deadline:
                gw = PhoneGateway()
                fresh = [r for r in gw.pending_confirms() if r["request_id"] not in seen]
                if fresh:
                    req = fresh[0]
                    seen.add(req["request_id"])
                    res = gw.answer_confirm(req["task_id"], answer, req["request_id"])
                    if res.get("ok"):
                        picked.append((req["task_id"], answer))
                        break
                time.sleep(0.02)

    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th, picked


print("=== 测试 1：全部确认 → 两次独立审批，完整流程走通 ===")
r = run_workflow(fresh=True, user_confirm_submit=True, user_confirm_send=True, use_llm=False)
check("共 8 个步骤", len(r.steps) == 8)
check("最终状态为 done", r.status == "done")
check("ehall 已提交", any("已提交" in s["detail"] for s in r.steps))
check("邮件已发送", any("已发送" in s["detail"] for s in r.steps))
check("结果已归档", r.archived is True)
detail = "\n".join(s["detail"] for s in r.steps)
check("注入了成长规则", "成长规则" in detail or "规则" in detail)
task1 = PhoneGateway().view_tasks()[0]["id"]
reqs1 = _approvals(task1)
check("确认请求恰好 2 次", len(reqs1) == 2)
check("两次审批都已被答复", all(x["status"] == "answered" for x in reqs1))
check("两次审批的 request_id 不同", len({x["request_id"] for x in reqs1}) == 2 and all(x.get("request_id") for x in reqs1))
check("审批内容分别是 ehall 与邮件", "ehall" in reqs1[0]["question"] and "邮件" in reqs1[1]["question"])
check("第一次预览含关键字段与后果", "学号" in reqs1[0]["preview"] and "后果：" in reqs1[0]["preview"])
check("第二次预览含收件人、主题和正文", all(k in reqs1[1]["preview"] for k in ("收件人：", "主题：", "正文：", "教务处")))
check("两次答复都是确认", [x["answer"] for x in reqs1] == ["确认", "确认"])
check("看板任务状态为 done", _task_status(task1) == "done")
check("ehall 确实只有一条提交记录", len(MockEhall().list_submitted()) == 1)
check("邮件确实只有一封已发送", len(MockSmail().list_sent()) == 1)

print("\n=== 测试 2：拒绝第一次审批 → ehall 不提交，不再发第二次审批 ===")
r2 = run_workflow(fresh=True, user_confirm_submit=False, user_confirm_send=False, use_llm=False)
d2 = "\n".join(s["detail"] for s in r2.steps)
check("最终状态为 cancelled", r2.status == "cancelled")
check("ehall 未提交", "已拒绝提交" in d2 or "未确认" in d2)
check("邮件未发送", "未发送" in d2 or "未确认" in d2)
check("未归档", r2.archived is False)
task2 = PhoneGateway().view_tasks()[0]["id"]
reqs2 = _approvals(task2)
check("只发起了一次审批", len(reqs2) == 1)
check("一次审批的答复是取消", reqs2[0]["answer"] == "取消")
check("看板任务状态为 cancelled", _task_status(task2) == "cancelled")
check("ehall 没有提交记录", len(MockEhall().list_submitted()) == 0)
check("邮箱没有已发送记录", len(MockSmail().list_sent()) == 0)

print("\n=== 测试 3：确认提交 ehall，但拒绝发送邮件 → partial，不归档 ===")
r3 = run_workflow(fresh=True, user_confirm_submit=True, user_confirm_send=False, use_llm=False)
check("最终状态为 partial", r3.status == "partial")
check("ehall 已提交", len(MockEhall().list_submitted()) == 1)
check("邮件未发送", len(MockSmail().list_sent()) == 0)
check("未归档", r3.archived is False)
task3 = PhoneGateway().view_tasks()[0]["id"]
reqs3 = _approvals(task3)
check("仍为两次独立审批", len(reqs3) == 2)
check("第一次确认、第二次取消", [x["answer"] for x in reqs3] == ["确认", "取消"])
check("看板任务状态为 partial", _task_status(task3) == "partial")

print("\n=== 测试 4：--wait-phone 真实轮询 → 手机确认提交、取消发邮件 ===")
phone_answers = []
th, phone_answers = _phone_enacts(["确认", "取消"])
r4 = run_workflow(fresh=True, use_llm=False, wait_phone=True, wait_timeout=10)
th.join(timeout=5)
check("手机模拟点了两次按钮", len(phone_answers) == 2)
check("真实等待路径最终为 partial", r4.status == "partial")
check("真实等待路径已提交 ehall", len(MockEhall().list_submitted()) == 1)
check("真实等待路径未发送邮件", len(MockSmail().list_sent()) == 0)
task4 = PhoneGateway().view_tasks()[0]["id"]
reqs4 = _approvals(task4)
check("两次审批都收到手机答复", len(reqs4) == 2 and all(x["status"] == "answered" for x in reqs4))
check("答复依次是确认、取消", [x["answer"] for x in reqs4] == ["确认", "取消"])

print("\n=== 测试 5：--wait-phone 超时 → 不提交、不发送，状态 expired ===")
r5 = run_workflow(fresh=True, use_llm=False, wait_phone=True, wait_timeout=1)
check("最终状态为 expired", r5.status == "expired")
check("超时后未提交 ehall", len(MockEhall().list_submitted()) == 0)
check("超时后未发送邮件", len(MockSmail().list_sent()) == 0)
check("超时后未归档", r5.archived is False)
task5 = PhoneGateway().view_tasks()[0]["id"]
reqs5 = _approvals(task5)
check("超时请求被标记为 expired", len(reqs5) == 1 and reqs5[0]["status"] == "expired")
check("看板任务状态为 expired", _task_status(task5) == "expired")
timeline5 = "\n".join(e["text"] for e in PhoneGateway().timeline())
check("时间线记录了超时", "超时" in timeline5)

print(f"\n结果：{passed} 通过，{failed} 失败")
sys.exit(1 if failed else 0)
