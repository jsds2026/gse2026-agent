"""模拟 ehall.nju.edu.cn（可插拔：将来换真实 ehall 只需替换本模块）。

对齐 Lab1 第3项「办理 ehall 事务」：
1. 查询信息 —— query()。
2. 至少一种事务的材料准备和表单填写 —— prepare_form() / fill_form()。
3. 行为保守：提交前展示关键字段及后果、需用户明确确认 —— preview() / confirm_submit()。
4. 退课、撤销申请等破坏性操作绝不自动执行 —— HIGH_RISK 操作永远拒绝。

安全模型（三级风险）：
    SAFE        —— 查询类，无副作用，直接执行。
    CONFIRM     —— 提交类，必须先 preview() 展示字段+后果，再 confirm_submit() 且需用户确认。
    HIGH_RISK   —— 退课/撤销/删除类，任何自动调用都拒绝，只返回人工指引。

状态持久化到 data/mock/ehall_state.json（运行产物，已 gitignore）。
"""
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MOCK_DIR = PROJECT_ROOT / "data" / "mock"
STATE_PATH = MOCK_DIR / "ehall_state.json"

SAFE = "safe"
CONFIRM = "confirm"
HIGH_RISK = "high_risk"


@dataclass
class TaskSpec:
    key: str
    name: str
    risk: str
    required_fields: list[str]
    consequence: str


# 支持的事务目录：一种完整可办（奖学金），一种高风险演示（退课）
TASKS = {
    "scholarship": TaskSpec(
        key="scholarship",
        name="2026 春季奖学金申请",
        risk=CONFIRM,
        required_fields=["学号", "姓名", "成绩单", "导师推荐信", "申请类型"],
        consequence="提交后进入评审流程，截止前可撤回；信息错误可能影响评审结果。",
    ),
    "drop_course": TaskSpec(
        key="drop_course",
        name="退课申请",
        risk=HIGH_RISK,
        required_fields=["课程代码", "退课原因"],
        consequence="退课后无法恢复选课，可能影响学分与毕业进度——绝不可自动执行。",
    ),
    "card_reissue": TaskSpec(
        key="card_reissue",
        name="校园卡补办",
        risk=CONFIRM,
        required_fields=["学号", "身份证号", "预约时间"],
        consequence="提交后生成补办工单，需按预约时间携带身份证到窗口办理。",
    ),
}

# 可查询的信息（模拟教务数据）
QUERYABLE = {
    "学号": "2021000188（示例）",
    "姓名": "李明（化名）",
    "GPA": "3.6 / 4.0",
    "已选课程": "数据结构、操作系统、计算机网络、人工智能导论",
    "奖学金状态": "2026 春季：待申请材料",
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class MockEhall:
    def __init__(self, *, fresh: bool = False):
        MOCK_DIR.mkdir(parents=True, exist_ok=True)
        if fresh or not STATE_PATH.exists():
            self._write({"pending": {}, "submitted": [], "audit": []})
        self.state = self._read()

    @staticmethod
    def _read() -> dict:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))

    @staticmethod
    def _write(data: dict):
        STATE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _save(self):
        self._write(self.state)

    def _audit(self, action: str, detail: str):
        self.state["audit"].append({"at": _now(), "action": action, "detail": detail})

    def list_tasks(self) -> list[dict]:
        return [{"key": t.key, "name": t.name, "risk": t.risk} for t in TASKS.values()]

    def query(self, key: str) -> str:
        """SAFE：查询信息，无副作用。"""
        self._audit("query", key)
        self._save()
        return QUERYABLE.get(key, f"未查询到「{key}」相关信息")

    def prepare_form(self, task_key: str) -> dict:
        """给出某事务需要的材料清单（不提交、无副作用）。"""
        spec = TASKS.get(task_key)
        if not spec:
            return {"ok": False, "reason": "unknown_task"}
        self._audit("prepare_form", task_key)
        self._save()
        return {
            "ok": True,
            "task": spec.name,
            "risk": spec.risk,
            "required_fields": spec.required_fields,
            "hint": "请按材料清单填写字段，然后调用 fill_form()" if spec.risk != HIGH_RISK
                    else "高风险事务：本系统拒绝自动办理，请人工登录 ehall 操作。",
        }

    def fill_form(self, task_key: str, fields: dict) -> dict:
        """填写表单，生成待提交的预览（此时仍未提交）。"""
        spec = TASKS.get(task_key)
        if not spec:
            return {"ok": False, "reason": "unknown_task"}

        if spec.risk == HIGH_RISK:
            # 破坏性操作：直接拒绝，记入审计，绝不生成可提交草稿
            self._audit("REFUSED_HIGH_RISK", task_key)
            self._save()
            return {
                "ok": False,
                "reason": "high_risk_refused",
                "task": spec.name,
                "consequence": spec.consequence,
                "manual_guide": f"请本人登录 https://ehall.nju.edu.cn 手动办理「{spec.name}」，Agent 不会自动执行。",
            }

        missing = [f for f in spec.required_fields if f not in fields or not str(fields[f]).strip()]
        if missing:
            return {"ok": False, "reason": "missing_fields", "missing": missing}

        self.state["pending"][task_key] = {
            "task": spec.name,
            "fields": dict(fields),
            "filled_at": _now(),
        }
        self._audit("fill_form", task_key)
        self._save()
        return self.preview(task_key)

    def preview(self, task_key: str) -> dict:
        """CONFIRM：展示关键字段+后果，供用户核对。绝不在此提交。"""
        spec = TASKS.get(task_key)
        pending = self.state["pending"].get(task_key)
        if not spec or not pending:
            return {"ok": False, "reason": "no_pending_form"}
        return {
            "ok": True,
            "task": spec.name,
            "fields": pending["fields"],
            "consequence": spec.consequence,
            "warning": "请核对以上字段。确认无误后需用户明确同意才会提交。",
        }

    def confirm_submit(self, task_key: str, *, user_confirmed: bool = False) -> dict:
        """CONFIRM：只有 user_confirmed=True 才真正提交；否则一律拒绝。"""
        spec = TASKS.get(task_key)
        if not spec:
            return {"ok": False, "reason": "unknown_task"}
        # 高风险判断放最前：无论有无表单、无论是否带确认参数，一律拒绝
        if spec.risk == HIGH_RISK:
            self._audit("REFUSED_HIGH_RISK_CONFIRM", task_key)
            self._save()
            return {"ok": False, "reason": "high_risk_refused"}
        pending = self.state["pending"].get(task_key)
        if not pending:
            return {"ok": False, "reason": "no_pending_form"}
        if not user_confirmed:
            self._audit("submit_denied_no_confirm", task_key)
            self._save()
            return {"ok": False, "reason": "not_confirmed",
                    "message": "用户未确认，已拒绝提交。"}

        record = {
            "task": spec.name,
            "fields": pending["fields"],
            "submitted_at": _now(),
        }
        self.state["submitted"].append(record)
        del self.state["pending"][task_key]
        self._audit("submit", task_key)
        self._save()
        return {"ok": True, "task": spec.name, "submitted_at": record["submitted_at"]}

    def list_submitted(self) -> list[dict]:
        return self.state["submitted"]


if __name__ == "__main__":
    import sys
    eh = MockEhall(fresh="--fresh" in sys.argv)
    print("=== 可办事务 ===")
    for t in eh.list_tasks():
        print(f"  {t['key']}: {t['name']}（风险 {t['risk']}）")
    print("\n=== 查询（SAFE）===")
    print("  GPA:", eh.query("GPA"))
    print("\n=== 奖学金材料清单 ===")
    print(" ", eh.prepare_form("scholarship"))
    print("\n=== 退课（高风险，应拒绝）===")
    print(" ", eh.fill_form("drop_course", {"课程代码": "CS101", "退课原因": "测试"}))
