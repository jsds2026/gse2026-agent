"""手机端联动网关：真实局域网看板（phone_server.py）的状态层。

对齐 Lab1 第4项「手机端联动」：
- 已实现：手机发起任务、查看进度、对 ehall 提交和邮件发送分别确认/取消。
- 未实现：在手机上直接编辑邮件草稿；edit_draft_on_phone 目前只是审计占位，
  不会修改 MockSmail 中的草稿。

设计：任务状态持久化到 data/mock/phone.json，手机网页、CLI、workflow 共用；
用 SQLite 进程锁串行化读改写，每次确认绑定独立 request_id 并带过期时间。
"""
import json
import sqlite3
import time
from contextlib import contextmanager
from functools import wraps
from uuid import uuid4
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MOCK_DIR = PROJECT_ROOT / "data" / "mock"
STATE_PATH = MOCK_DIR / "phone.json"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


@contextmanager
def exclusive(name, timeout=5):
    """用 SQLite 的进程锁串行化 JSON 读改写，进程退出会自动释放。"""
    MOCK_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(MOCK_DIR / (name + ".lock"), timeout=timeout)
    try:
        db.execute("BEGIN IMMEDIATE")
        yield
    finally:
        db.close()


def latest(method):
    @wraps(method)
    def mutate(self, *args, **kwargs):
        with exclusive("phone"):
            self.state = self._read()
            return method(self, *args, **kwargs)
    return mutate


class PhoneGateway:
    def __init__(self, *, fresh: bool = False):
        with exclusive("phone"):
            if fresh or not STATE_PATH.exists():
                self._write({"tasks": [], "pending_confirm": [], "events": []})
            self.state = self._read()
            if self._expire():
                self._save()

    def _expire(self):
        changed = False
        for req in self.state["pending_confirm"]:
            if req["status"] == "waiting" and time.time() >= req.get("expires", 0):
                req.update(status="expired", answer="超时")
                for task in self.state["tasks"]:
                    if task["id"] == req["task_id"] and task["status"] == "processing":
                        task.update(status="expired", updated_at=_now())
                self._event(f"{req['task_id']} {req['question']} 超时")
                changed = True
        return changed

    @staticmethod
    def _read() -> dict:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))

    @staticmethod
    def _write(data: dict):
        temp = STATE_PATH.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(STATE_PATH)

    def _save(self):
        self._write(self.state)

    def _event(self, text: str):
        self.state["events"].append({"at": _now(), "text": text})

    # --- 从手机发起任务 ---
    @latest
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

    @latest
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
    @latest
    def request_confirm(self, task_id: str, question: str, options: list[str], *, preview="", timeout=300) -> dict:
        req = {
            "request_id": uuid4().hex,
            "preview": preview,
            "expires": time.time() + timeout,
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

    @latest
    def answer_confirm(self, task_id: str, answer: str, request_id: str) -> dict:
        if self._expire():
            self._save()
        for req in self.pending_confirms():
            if req["task_id"] == task_id and req.get("request_id") == request_id:
                if answer not in req["options"]:
                    return {"ok": False, "reason": "invalid_answer"}
                req.update(answer=answer, status="answered")
                self._event(f"{task_id} {req['question']} 答复：{answer}")
                self._save()
                return {"ok": True}
        return {"ok": False, "reason": "no_waiting_confirm"}

    # --- 手机编辑草稿（委托给调用方传入的新内容）---
    @latest
    def edit_draft_on_phone(self, task_id: str, new_body: str) -> dict:
        """占位接口：只记录事件，尚未把 new_body 写回邮件草稿或接到看板。"""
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
    req = gw.request_confirm(t["id"], "是否提交 ehall 奖学金申请？", ["确认提交", "取消"])
    gw.answer_confirm(t["id"], "确认提交", req["request_id"])
    gw.update_status(t["id"], "done")
    print("=== 手机看板：任务 ===")
    for x in gw.view_tasks():
        print(f"  {x['id']} {x['title']} —— {x['status']}")
    print("\n=== 手机看板：时间线 ===")
    for e in gw.timeline():
        print(f"  {e['at']} {e['text']}")
