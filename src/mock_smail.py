"""模拟 smail 邮箱后端（可插拔：将来换真实 smail 只需替换本模块）。

对齐 Lab1 第2项能力要求：
1. 持续获取新邮件 —— fetch_new()，只返回未处理过的。
2. 关联历史往来 —— get_thread()，按 thread_id 聚合同一会话。
3. 草稿需用户确认后才发送 —— save_draft() / approve_send()。
4. 重复检查不重复处理/发送 —— mark_processed() + sent_ids 双重幂等。

数据存储（均在 data/mock/，属运行产物，已加入 .gitignore）：
    inbox.json —— 模拟"服务器上的邮件"，含种子邮件。
    state.json —— 本地处理状态：已处理 id、草稿、已发送 id。
"""
import json
import shutil
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MOCK_DIR = PROJECT_ROOT / "data" / "mock"
INBOX_PATH = MOCK_DIR / "inbox.json"
STATE_PATH = MOCK_DIR / "state.json"


# ---------- 数据结构 ----------

@dataclass
class Message:
    id: str
    sender: str
    subject: str
    body: str
    date: str
    thread_id: str = ""

    def short(self) -> str:
        return f"[{self.id}] {self.subject}（来自 {self.sender}，{self.date}）"


def seed_messages() -> list[Message]:
    """内置种子邮件：虚构场景，两封同 thread 用于演示历史关联。"""
    return [
        Message(
            id="m001",
            sender="教务处 <jwc@smail.nju.edu.cn>",
            subject="【通知】2026 春季奖学金申请材料提交",
            body=(
                "李明同学：\n"
                "2026 春季奖学金申请现已开放，请于 2026-01-20 前提交成绩单与导师推荐信。\n"
                "活动说明会时间：2026-01-10 14:00（注意：说明会时间不是提交截止时间）。\n"
                "请将材料发送至本邮箱，或登录 ehall 填写申请表。\n"
            ),
            date="2026-01-05 09:00",
            thread_id="t_scholarship",
        ),
        Message(
            id="m002",
            sender="教务处 <jwc@smail.nju.edu.cn>",
            subject="Re:【通知】2026 春季奖学金申请材料提交",
            body=(
                "补充通知：导师推荐信需使用最新版模板，可在 ehall 下载。\n"
                "如已提交旧版，请重新上传。\n"
            ),
            date="2026-01-06 10:30",
            thread_id="t_scholarship",
        ),
        Message(
            id="m003",
            sender="校园卡服务中心 <card@smail.nju.edu.cn>",
            subject="【提醒】校园卡补办预约确认",
            body=(
                "您预约的校园卡补办时间为 2026-01-08 10:00，地点：服务中心 2 号窗口。\n"
                "请携带身份证前往。如需改期请回复本邮件。\n"
            ),
            date="2026-01-06 15:00",
            thread_id="t_card",
        ),
    ]


# ---------- 存储 ----------

def _ensure_dir():
    MOCK_DIR.mkdir(parents=True, exist_ok=True)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class MockSmail:
    """模拟邮箱后端。所有状态持久化到 JSON，便于观察与重置。"""

    def __init__(self, *, fresh: bool = False):
        _ensure_dir()
        if fresh or not INBOX_PATH.exists():
            self._write(INBOX_PATH, [asdict(m) for m in seed_messages()])
        if fresh or not STATE_PATH.exists():
            self._reset_state()
        self.inbox = self._read(INBOX_PATH)
        self.state = self._read(STATE_PATH)

    # --- 底层 JSON 读写 ---
    @staticmethod
    def _read(path: Path):
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _write(path: Path, data):
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _reset_state(self):
        self._write(STATE_PATH, {
            "processed_ids": [],
            "drafts": {},
            "sent_ids": [],
            "log": [],
        })

    def reset(self):
        """重置邮箱到初始状态（演示用）。"""
        self._write(INBOX_PATH, [asdict(m) for m in seed_messages()])
        self._reset_state()
        self.inbox = self._read(INBOX_PATH)
        self.state = self._read(STATE_PATH)

    def _save_state(self):
        self._write(STATE_PATH, self.state)

    def _log(self, action: str, detail: str):
        self.state["log"].append({"at": _now(), "action": action, "detail": detail})

    # --- 收件箱 ---
    def all_messages(self) -> list[Message]:
        return [Message(**m) for m in self.inbox]

    def get_message(self, msg_id: str) -> Message | None:
        for m in self.inbox:
            if m["id"] == msg_id:
                return Message(**m)
        return None

    def fetch_new(self) -> list[Message]:
        """持续获取新邮件：只返回未标记处理过的邮件（核心幂等点）。"""
        processed = set(self.state["processed_ids"])
        return [Message(**m) for m in self.inbox if m["id"] not in processed]

    def get_thread(self, msg_id: str) -> list[Message]:
        """关联历史往来：返回同一 thread_id 的全部邮件（按日期）。"""
        msg = self.get_message(msg_id)
        if not msg or not msg.thread_id:
            return [msg] if msg else []
        thread = [Message(**m) for m in self.inbox if m["thread_id"] == msg.thread_id]
        return sorted(thread, key=lambda x: x.date)

    # --- 处理状态 ---
    def is_processed(self, msg_id: str) -> bool:
        return msg_id in self.state["processed_ids"]

    def mark_processed(self, msg_id: str):
        """标记已处理。重复调用不会重复写入（幂等）。"""
        if msg_id not in self.state["processed_ids"]:
            self.state["processed_ids"].append(msg_id)
            self._log("mark_processed", msg_id)
            self._save_state()

    # --- 草稿 ---
    def save_draft(self, msg_id: str, subject: str, body: str) -> dict:
        """为某封邮件保存草稿。草稿状态为 draft，绝不自动发送。"""
        draft = {
            "msg_id": msg_id,
            "subject": subject,
            "body": body,
            "status": "draft",
            "created_at": _now(),
        }
        self.state["drafts"][msg_id] = draft
        self._log("save_draft", msg_id)
        self._save_state()
        return draft

    def edit_draft(self, msg_id: str, *, subject: str = None, body: str = None) -> dict | None:
        """用户编辑草稿：只改草稿内容，不改状态。"""
        draft = self.state["drafts"].get(msg_id)
        if not draft:
            return None
        if subject is not None:
            draft["subject"] = subject
        if body is not None:
            draft["body"] = body
        draft["edited_at"] = _now()
        self._log("edit_draft", msg_id)
        self._save_state()
        return draft

    def get_draft(self, msg_id: str) -> dict | None:
        return self.state["drafts"].get(msg_id)

    def list_drafts(self, only_pending: bool = False) -> list[dict]:
        drafts = list(self.state["drafts"].values())
        if only_pending:
            drafts = [d for d in drafts if d["status"] == "draft"]
        return drafts

    def approve_send(self, msg_id: str) -> dict:
        """用户确认后发送：同一封邮件只能发送一次（核心幂等点）。"""
        if msg_id in self.state["sent_ids"]:
            return {"ok": False, "reason": "already_sent", "msg_id": msg_id}
        draft = self.state["drafts"].get(msg_id)
        if not draft:
            return {"ok": False, "reason": "no_draft", "msg_id": msg_id}
        if draft["status"] == "sent":
            return {"ok": False, "reason": "already_sent", "msg_id": msg_id}

        draft["status"] = "sent"
        draft["sent_at"] = _now()
        self.state["sent_ids"].append(msg_id)
        self._log("approve_send", msg_id)
        self._save_state()
        return {
            "ok": True,
            "msg_id": msg_id,
            "to": self.get_message(msg_id).sender if self.get_message(msg_id) else "",
            "subject": draft["subject"],
            "body": draft["body"],
        }

    def list_sent(self) -> list[dict]:
        return [self.state["drafts"][mid] for mid in self.state["sent_ids"] if mid in self.state["drafts"]]

    def stats(self) -> dict:
        return {
            "total": len(self.inbox),
            "processed": len(self.state["processed_ids"]),
            "unprocessed": len(self.fetch_new()),
            "drafts": len(self.state["drafts"]),
            "sent": len(self.state["sent_ids"]),
        }


if __name__ == "__main__":
    import sys
    box = MockSmail(fresh="--fresh" in sys.argv)
    print("邮箱状态：", box.stats())
    print("\n新邮件：")
    for m in box.fetch_new():
        print("  ", m.short())
        print("     线程邮件数：", len(box.get_thread(m.id)))
