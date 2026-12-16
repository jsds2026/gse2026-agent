"""Lab 1 电脑端可视化控制台（本地网站）。

启动：
    .venv/Scripts/python.exe src/lab_console.py
    # 浏览器会自动打开 http://127.0.0.1:8787

功能：
- 总览：资料库 / 邮箱 / ehall / 规则 / 手机任务的实时状态。
- 流程推演：一键运行真实 workflow（默认交互式：两次确认在网页里点）。
- 成长资料：个人资料库、成长规则、模拟邮箱与 ehall 的状态。

只监听 127.0.0.1（本机），不对外网/局域网开放；供演示与本地查看使用。
手机端看板仍是 phone_server.py（端口 8765），两者共用同一份 data/mock 状态。
"""
from __future__ import annotations

import json
import sys
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from phone_gateway import PhoneGateway
from mock_smail import MockSmail
from mock_ehall import MockEhall
from growth import load_rules
from workflow import run_workflow

UI_PATH = Path(__file__).resolve().with_name("lab_console_ui.html")
NOTES_DIR = ROOT / "data" / "notes"
ARCHIVE_PATH = NOTES_DIR / "办理归档.md"
LAST_RUN_PATH = ROOT / "data" / "mock" / "last_run.json"

JOB_LOCK = threading.Lock()
JOB = {
    "status": "idle",
    "use_llm": None,
    "started_at": None,
    "finished_at": None,
    "error": None,
    "outcome": None,
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _load_last_run() -> dict | None:
    try:
        data = json.loads(LAST_RUN_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("steps"):
            return data
    except (OSError, ValueError):
        pass
    return None


def _save_last_run(run: dict) -> None:
    LAST_RUN_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = LAST_RUN_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(LAST_RUN_PATH)


def _load_notes() -> list[dict]:
    notes = []
    if not NOTES_DIR.exists():
        return notes
    for p in sorted(NOTES_DIR.glob("*.md")):
        try:
            text = p.read_text(encoding="utf-8")
        except OSError:
            continue
        lines = text.splitlines()
        title = next((l.lstrip("# ").strip() for l in lines if l.startswith("#")), p.stem)
        notes.append({
            "name": p.name,
            "title": title,
            "chars": len(text),
            "lines": len(lines),
            "content": text,
        })
    return notes


def build_state() -> dict:
    gw = PhoneGateway()
    tasks = gw.view_tasks()
    events = gw.timeline()
    pending = gw.pending_confirms()

    mail = MockSmail()
    mail_stats = mail.stats()
    eh = MockEhall()
    submitted = eh.list_submitted()

    rules = []
    for r in load_rules():
        rules.append({
            "rid": r.rid,
            "scene": r.scene,
            "rule": r.rule,
            "source": r.source,
            "keywords": list(r.keywords),
            "success": bool(r.success),
        })

    notes = _load_notes()
    archive = {"exists": ARCHIVE_PATH.exists(), "chars": 0, "lines": 0}
    if archive["exists"]:
        text = ARCHIVE_PATH.read_text(encoding="utf-8")
        archive["chars"] = len(text)
        archive["lines"] = len(text.splitlines())

    with JOB_LOCK:
        job = dict(JOB)

    return {
        "generated_at": _now(),
        "tasks": tasks,
        "events": events,
        "pending_confirm": pending,
        "notes": notes,
        "rules": rules,
        "mail": mail_stats,
        "ehall": {"submitted": submitted, "submitted_count": len(submitted)},
        "archive": archive,
        "last_run": _load_last_run(),
        "job": job,
        "stats": {
            "notes_count": len(notes),
            "rules_count": len(rules),
            "submitted_count": len(submitted),
            "sent_count": mail_stats.get("sent", 0),
            "processed_count": mail_stats.get("processed", 0),
            "total_mail": mail_stats.get("total", 0),
            "done_tasks": sum(1 for t in tasks if t.get("status") == "done"),
            "task_count": len(tasks),
        },
    }


def _run_job(use_llm: bool) -> None:
    """后台线程：跑完整的交互式 workflow。确认请求出现在 pending_confirm。"""
    try:
        result = run_workflow(
            fresh=True,
            reset_backends=True,
            use_llm=use_llm,
            wait_phone=True,
            wait_timeout=300,
        )
        run = {
            "finished_at": _now(),
            "use_llm": use_llm,
            "mode": "真实 DeepSeek" if use_llm else "快速模式（不调用模型）",
            "status": result.status,
            "steps": result.steps,
            "plan": result.plan,
            "archived": bool(result.archived),
        }
        _save_last_run(run)
        with JOB_LOCK:
            JOB.update({
                "status": "done",
                "finished_at": _now(),
                "error": None,
                "outcome": result.status,
            })
    except Exception as e:  # 演示控制台要能把错误显示给用户，而不是静默失败
        with JOB_LOCK:
            JOB.update({
                "status": "failed",
                "finished_at": _now(),
                "error": f"{type(e).__name__}: {e}",
            })


def _start_job(use_llm: bool) -> tuple[bool, str]:
    with JOB_LOCK:
        if JOB.get("status") == "running":
            return False, "已有演示正在运行，请先完成或取消它"
        JOB.update({
            "status": "running",
            "use_llm": bool(use_llm),
            "started_at": _now(),
            "finished_at": None,
            "error": None,
            "outcome": None,
        })
    threading.Thread(target=_run_job, args=(bool(use_llm),), daemon=True).start()
    return True, "已开始演示"


class Handler(BaseHTTPRequestHandler):
    server_version = "Lab1Console/1.0"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            try:
                body = UI_PATH.read_bytes()
            except OSError:
                return self._json({"error": "ui_missing"}, 500)
            return self._send(200, body, "text/html; charset=utf-8")
        if path == "/api/state":
            try:
                return self._json(build_state())
            except Exception as e:
                return self._json({"error": f"{type(e).__name__}: {e}"}, 500)
        if path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")
        return self._json({"error": "not_found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        try:
            data = json.loads(raw or "{}")
        except json.JSONDecodeError:
            return self._json({"ok": False, "reason": "bad_json"}, 400)

        if path == "/api/run":
            ok, msg = _start_job(bool(data.get("use_llm", True)))
            return self._json({"ok": ok, "message": msg}, 200 if ok else 409)

        if path == "/api/confirm":
            task_id = (data.get("task_id") or "").strip()
            answer = (data.get("answer") or "").strip()
            request_id = data.get("request_id")
            if not task_id or not answer or not request_id:
                return self._json({"ok": False, "reason": "missing_fields"}, 400)
            try:
                gw = PhoneGateway()
                res = gw.answer_confirm(task_id, answer, request_id)
            except Exception as e:
                return self._json({"ok": False, "reason": f"{type(e).__name__}: {e}"}, 500)
            return self._json(res, 200 if res.get("ok") else 409)

        return self._json({"error": "not_found"}, 404)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    port = 8787
    if "--port" in sys.argv:
        try:
            port = int(sys.argv[sys.argv.index("--port") + 1])
        except (IndexError, ValueError):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}"
    print("=" * 60)
    print("  Lab 1 可视化控制台已启动")
    print(f"  在电脑浏览器打开：{url}")
    print("  手机看板另见 test_phone / phone_server.py（端口 8765）")
    print("  按 Ctrl + C 停止")
    print("=" * 60)
    if "--no-browser" not in sys.argv:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
