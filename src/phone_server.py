"""手机端 Web 看板：让手机浏览器真正连上助手（Lab1 第4项「手机端联动」）。

对齐官方要求：能从手机发起任务、查看进度、确认操作；且不依赖桌面端某个一直开着的对话窗口。
实现：纯标准库 http.server 起一个局域网 Web 服务，手机连同一 WiFi 后用浏览器打开即可。
数据复用 PhoneGateway（data/mock/phone.json），与命令行/流程共用同一份状态。

用法：
    .venv/Scripts/python.exe src/phone_server.py            # 默认端口 8765
    .venv/Scripts/python.exe src/phone_server.py --port 9000

安全提醒：服务监听局域网，仅在可信网络下使用；确认操作只对高风险动作有意义。
"""
import json
import socket
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

from phone_gateway import PhoneGateway

HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<title>个人助手 · 手机看板</title>
<style>
  :root { --bg:#f5f6f8; --card:#fff; --ink:#1c2530; --sub:#6b7785; --line:#e3e7ec;
          --brand:#2563eb; --ok:#16a34a; --warn:#ea580c; --done:#94a3b8; }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  body { margin:0; padding:16px 14px 40px; background:var(--bg); color:var(--ink);
         font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; }
  h1 { font-size:19px; margin:4px 0 2px; }
  .sub { color:var(--sub); font-size:12.5px; margin-bottom:14px; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:14px;
          padding:14px; margin-bottom:12px; box-shadow:0 1px 2px rgba(16,24,40,.04); }
  .card h2 { font-size:14px; margin:0 0 10px; display:flex; align-items:center; gap:6px; }
  .dot { width:8px; height:8px; border-radius:50%; background:var(--brand); display:inline-block; }
  .task { padding:10px 0; border-top:1px solid var(--line); }
  .task:first-of-type { border-top:0; padding-top:2px; }
  .task .t { font-weight:600; }
  .task .m { color:var(--sub); font-size:12.5px; margin-top:2px; }
  .badge { display:inline-block; padding:1px 8px; border-radius:999px; font-size:12px; font-weight:600; }
  .s-submitted { background:#dbeafe; color:#1d4ed8; }
  .s-processing { background:#fef3c7; color:#b45309; }
  .s-done { background:#dcfce7; color:#15803d; }
  .ev { font-size:12.5px; color:var(--sub); padding:5px 0; border-top:1px dashed var(--line); }
  .ev:first-of-type { border-top:0; }
  .ev .at { color:var(--done); margin-right:6px; }
  .confirm { border-color:#fdba74; background:#fff7ed; }
  .confirm .q { font-weight:600; margin-bottom:10px; }
  .row { display:flex; gap:8px; }
  button { flex:1; padding:11px 10px; border:0; border-radius:10px; font-size:15px; font-weight:600;
           color:#fff; background:var(--brand); cursor:pointer; }
  button.ghost { background:#eef2f7; color:var(--ink); }
  button.ok { background:var(--ok); }
  button:active { opacity:.85; }
  input { width:100%; padding:11px; border:1px solid var(--line); border-radius:10px; font-size:15px;
          margin-bottom:8px; }
  .empty { color:var(--sub); font-size:13px; }
  .toast { position:fixed; left:50%; bottom:22px; transform:translateX(-50%); background:#111827; color:#fff;
           padding:9px 16px; border-radius:999px; font-size:13px; opacity:0; transition:opacity .25s; pointer-events:none; }
  .toast.on { opacity:.92; }
  .foot { text-align:center; color:var(--done); font-size:12px; margin-top:16px; }
</style>
</head>
<body>
  <h1>个人助手 · 手机看板</h1>
  <div class="sub">Lab1 模拟办事 · 分步审批 · 每 4 秒自动刷新</div>

  <div id="confirmBox"></div>

  <div class="card">
    <h2><span class="dot"></span>发起任务</h2>
    <input id="title" placeholder="要办什么事？例如：办理奖学金申请" />
    <div class="row">
      <button class="ok" onclick="submitTask()">发起</button>
      <button class="ghost" onclick="refresh()">刷新</button>
    </div>
  </div>

  <div class="card">
    <h2><span class="dot"></span>任务</h2>
    <div id="tasks"></div>
  </div>

  <div class="card">
    <h2><span class="dot"></span>时间线</h2>
    <div id="events"></div>
  </div>

  <div class="foot">数据与电脑端助手实时共用 · 仅限可信局域网</div>
  <div id="toast" class="toast"></div>

<script>
const STATUS = {submitted:"待处理", processing:"处理中", done:"已归档", cancelled:"已取消", expired:"已超时", partial:"已提交，未发送", failed:"办理失败", duplicate:"重复办理已拦截"};

function toast(msg){
  const el = document.getElementById("toast");
  el.textContent = msg; el.classList.add("on");
  setTimeout(()=>el.classList.remove("on"), 1600);
}

function esc(s){ return String(s).replace(/[&<>"']/g, c => (
  {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])); }

async function refresh(){
  try {
    const r = await fetch("/api/state");
    const d = await r.json();
    renderConfirm(d.pending_confirm || []);
    renderTasks(d.tasks || []);
    renderEvents(d.events || []);
  } catch(e) { toast("连接失败，检查是否同一 WiFi"); }
}

function renderConfirm(list){
  const box = document.getElementById("confirmBox");
  if(!list.length){ box.innerHTML = ""; return; }
  box.innerHTML = list.map(c => `
    <div class="card confirm">
      <div class="q">⚠️ ${esc(c.task_id)} · ${esc(c.question)}</div>
      <div style="white-space:pre-wrap;overflow-wrap:anywhere;margin:10px 0">${esc(c.preview||"")}</div>
      <div class="row">
        ${(c.options||["确认","取消"]).map(o =>
          `<button class="${o.indexOf("确认")>=0||o.indexOf("同意")>=0 ? "ok":"ghost"}"
             onclick="answer('${esc(c.task_id)}','${esc(c.request_id)}','${esc(o)}')">${esc(o)}</button>`).join("")}
      </div>
    </div>`).join("");
}

function renderTasks(list){
  const el = document.getElementById("tasks");
  if(!list.length){ el.innerHTML = '<div class="empty">还没有任务，在上面发起一个</div>'; return; }
  el.innerHTML = list.slice().reverse().map(t => `
    <div class="task">
      <div class="t">${esc(t.id)} ${esc(t.title)}
        <span class="badge s-${esc(t.status)}">${esc(STATUS[t.status]||t.status)}</span></div>
      <div class="m">${esc(t.detail||"")}${t.created_at?" · "+esc(t.created_at.replace("T"," ")):""}</div>
    </div>`).join("");
}

function renderEvents(list){
  const el = document.getElementById("events");
  if(!list.length){ el.innerHTML = '<div class="empty">暂无记录</div>'; return; }
  el.innerHTML = list.slice(-12).reverse().map(e =>
    `<div class="ev"><span class="at">${esc((e.at||"").replace("T"," ").slice(11))}</span>${esc(e.text)}</div>`
  ).join("");
}

async function submitTask(){
  const title = document.getElementById("title").value.trim();
  if(!title){ toast("先填一下要办什么"); return; }
  await fetch("/api/task", {method:"POST", headers:{"Content-Type":"application/json"},
                           body:JSON.stringify({title})});
  document.getElementById("title").value = "";
  toast("已发起"); refresh();
}

async function answer(taskId, requestId, opt){
  try {
    const r = await fetch("/api/confirm", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({task_id:taskId, request_id:requestId, answer:opt})});
    toast(r.ok ? "已答复：" + opt : "审批已失效，请重新核对");
  } catch(e) { toast("未能核实答复，请检查时间线"); }
  await refresh();
}

refresh();
setInterval(refresh, 4000);
</script>
</body>
</html>
"""


def lan_ip() -> str:
    """取本机局域网 IP（UDP 连一下外部地址拿出口 IP，不实际发包）。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # 安静一点，只在出错时看
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _html(self, text):
        body = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            return self._html(HTML)
        if path == "/api/state":
            gw = PhoneGateway()
            return self._json({
                "tasks": gw.view_tasks(),
                "events": gw.timeline(),
                "pending_confirm": gw.pending_confirms(),
            })
        return self._json({"error": "not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        try:
            data = json.loads(raw or "{}")
        except json.JSONDecodeError:
            return self._json({"ok": False, "reason": "bad_json"}, 400)

        gw = PhoneGateway()
        if path == "/api/task":
            title = (data.get("title") or "").strip()
            if not title:
                return self._json({"ok": False, "reason": "empty_title"}, 400)
            task = gw.submit_task(title, data.get("detail", ""))
            return self._json({"ok": True, "task": task})
        if path == "/api/confirm":
            task_id = (data.get("task_id") or "").strip()
            answer = (data.get("answer") or "").strip()
            request_id = data.get("request_id")
            if not task_id or not answer or not request_id:
                return self._json({"ok": False, "reason": "missing_fields"}, 400)
            res = gw.answer_confirm(task_id, answer, request_id)
            return self._json(res, 200 if res["ok"] else 409)
        return self._json({"error": "not found"}, 404)


def main():
    port = 8765
    if "--port" in sys.argv:
        try:
            port = int(sys.argv[sys.argv.index("--port") + 1])
        except (IndexError, ValueError):
            pass

    ip = lan_ip()
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print("=" * 56)
    print("  手机看板已启动")
    print(f"  电脑本机访问：http://127.0.0.1:{port}")
    print(f"  手机访问：    http://{ip}:{port}   ← 手机连同一 WiFi 后用浏览器打开")
    print("  按 Ctrl + C 停止")
    print("=" * 56)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
