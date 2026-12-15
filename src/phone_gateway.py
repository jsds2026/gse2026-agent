"""手机端联动网关（可插拔：将来换成真实 App/网页/微信通知只需替换本模块）。

对齐 Lab1 第4项「手机端联动」：
- 方便地从手机发起任务、查看进度、编辑草稿、确认操作。
- 任务不能依赖桌面端某个始终开着的对话窗口。

设计：用一个持久化的「任务看板」模拟手机端界面——所有交互都是读写 JSON，
手机 App / 网页只是这个看板的前端。Agent 运行时不需要保持对话窗口，
随时可以从"手机"发起任务、查看进度、编辑草稿、确认操作。
状态存 data/mock/phone.json（运行产物，已 gitignore）。
"""
import json
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MOCK_DIR = PROJECT_ROOT / "data" / "mock"
STATE_PATH = MOCK_DIR / "phone.json"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class PhoneGateway:
    def __init__(self, *, fresh: bool = False):
        MOCK_DIR.mkdir(parents=True, exist_ok=True)
        if fresh or not STATE_PATH.exists():
            self._write({"tasks": [], "pending_confirm": [], "events": []})
        self.state = self._read()

    @staticmethod
    def _read() -> dict:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))

    @staticmethod
    def _write(data: dict):
        STATE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _save(self):
        self._write(self.state)

    def _event(self, text: str):
        self.state["events"].append({"at": _now(), "text": text})

    # --- 从手机发起任务 ---
    def submit_task(self, title: str, detail: str = "") -> dict:
        task = {
            "id": f"p{len(self.state['tasks']) + 1:03d}",
            "title": title,
            "detail": detail,
            "status": "submitted",
            "created_at": _now(),
        }
        self.state["tasks"].append(task)
        self._event(f"手机发起任务：{title}")
        self._save()
        return task

    def update_status(self, task_id: str, status: str):
        for t in self.state["tasks"]:
            if t["id"] == task_id:
                t["status"] = status
                t["updated_at"] = _now()
        self._event(f"任务 {task_id} 状态更新：{status}")
        self._save()

    # --- 手机查看进度 ---
    def view_tasks(self) -> list[dict]:
        return list(self.state["tasks"])

    def timeline(self) -> list[dict]:
        return list(self.state["events"])

    # --- 手机确认操作 ---
    def request_confirm(self, task_id: str, question: str, options: list[str]) -> dict:
        req = {
            "task_id": task_id,
            "question": question,
            "options": options,
            "answer": None,
            "status": "waiting",
        }
        self.state["pending_confirm"].append(req)
        self._event(f"请求手机确认：{question}")
        self._save()
        return req

    def answer_confirm(self, task_id: str, answer: str) -> dict:
        for req in reversed(self.state["pending_confirm"]):
            if req["task_id"] == task_id and req["status"] == "waiting":
                req["answer"] = answer
                req["status"] = "answered"
                self._event(f"手机确认答复：{answer}")
                self._save()
                return req
        return {"ok": False, "reason": "no_waiting_confirm"}

    # --- 手机编辑草稿（委托给调用方传入的新内容）---
    def edit_draft_on_phone(self, task_id: str, new_body: str) -> dict:
        self._event(f"手机编辑草稿：{task_id}（{len(new_body)} 字）")
        self._save()
        return {"ok": True, "task_id": task_id, "body": new_body}

    def pending_confirms(self) -> list[dict]:
        return [r for r in self.state["pending_confirm"] if r["status"] == "waiting"]


if __name__ == "__main__":
    import sys
    gw = PhoneGateway(fresh="--fresh" in sys.argv)
    t = gw.submit_task("办理 2026 春季奖学金申请", "收到教务处通知，需准备材料")
    gw.update_status(t["id"], "processing")
    gw.request_confirm(t["id"], "是否提交 ehall 奖学金申请？", ["确认提交", "取消"])
    gw.answer_confirm(t["id"], "确认提交")
    gw.update_status(t["id"], "done")
    print("=== 手机看板：任务 ===")
    for x in gw.view_tasks():
        print(f"  {x['id']} {x['title']} —— {x['status']}")
    print("\n=== 手机看板：时间线 ===")
    for e in gw.timeline():
        print(f"  {e['at']} {e['text']}")
