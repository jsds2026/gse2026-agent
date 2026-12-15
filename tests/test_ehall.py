"""ehall 模块测试：保守原则与风险分级（不花 Token）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from mock_ehall import MockEhall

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


eh = MockEhall(fresh=True)

print("=== 测试 1：事务目录含三种风险 ===")
tasks = {t["key"]: t for t in eh.list_tasks()}
check("奖学金为 confirm 级", tasks["scholarship"]["risk"] == "confirm")
check("退课为 high_risk 级", tasks["drop_course"]["risk"] == "high_risk")

print("\n=== 测试 2：查询 SAFE，无副作用 ===")
check("查 GPA 返回示例值", "3.6" in eh.query("GPA"))
check("查询不产生待提交表单", len(eh.state["pending"]) == 0)

print("\n=== 测试 3：字段缺失时拒绝填写 ===")
r = eh.fill_form("scholarship", {"学号": "2021000188"})
check("缺字段被拒", r["ok"] is False and r["reason"] == "missing_fields")
check("列出了缺失字段", "姓名" in r["missing"])

print("\n=== 测试 4：高风险事务（退课）永远拒绝 ===")
r = eh.fill_form("drop_course", {"课程代码": "CS101", "退课原因": "不想上了"})
check("退课填表被拒", r["ok"] is False and r["reason"] == "high_risk_refused")
r2 = eh.confirm_submit("drop_course", user_confirmed=True)
check("即使带确认参数也拒绝退课", r2["ok"] is False and r2["reason"] == "high_risk_refused")
check("退课未进提交列表", len(eh.list_submitted()) == 0)
check("审计记录了拒绝", any(a["action"] == "REFUSED_HIGH_RISK" for a in eh.state["audit"]))

print("\n=== 测试 5：普通事务需 preview 展示后果 ===")
fields = {"学号": "2021000188", "姓名": "李明", "成绩单": "已上传",
          "导师推荐信": "最新版", "申请类型": "校级一等奖学金"}
prev = eh.fill_form("scholarship", fields)
check("填写成功且返回预览", prev["ok"] is True and "consequence" in prev)
check("预览含关键字段", prev["fields"]["申请类型"] == "校级一等奖学金")
check("预览阶段未提交", len(eh.list_submitted()) == 0)

print("\n=== 测试 6：未明确确认不提交 ===")
r = eh.confirm_submit("scholarship", user_confirmed=False)
check("未确认被拒", r["ok"] is False and r["reason"] == "not_confirmed")
check("仍未提交", len(eh.list_submitted()) == 0)

print("\n=== 测试 7：明确确认后才提交 ===")
r = eh.confirm_submit("scholarship", user_confirmed=True)
check("确认后提交成功", r["ok"] is True)
check("提交列表有 1 条", len(eh.list_submitted()) == 1)
check("待提交区已清空", len(eh.state["pending"]) == 0)

print(f"\n结果：{passed} 通过，{failed} 失败")
sys.exit(1 if failed else 0)
