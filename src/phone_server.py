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

HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#1d4ed8">
<title>个人助手 · 手机看板</title>
<style>
  :root{
    --bg:#eef3fb; --bg2:#e7eef9; --card:#ffffff; --ink:#16233c; --ink2:#61708a;
    --line:#e7edf7; --brand:#2f6bff; --brand-deep:#1d4ed8; --brand-soft:#eaf0ff;
    --ok:#0e9f6e; --ok-soft:#e6f7f0; --warn:#f59e0b; --warn-soft:#fff4e0;
    --danger:#e11d48; --danger-soft:#fee7ed; --muted:#9aa7bb;
    --radius:22px; --shadow:0 12px 32px rgba(30,50,90,.08);
  }
  *{ box-sizing:border-box; -webkit-tap-highlight-color:transparent; }
  html,body{ margin:0; padding:0; }
  body{
    background:
      radial-gradient(1000px 420px at 100% -8%, #dfe9ff 0%, rgba(223,233,255,0) 60%),
      radial-gradient(700px 340px at -10% 4%, #e6f0ff 0%, rgba(230,240,255,0) 55%),
      var(--bg);
    color:var(--ink);
    font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
    padding:0 16px 56px;
  }
  .wrap{ max-width:520px; margin:0 auto; }

  /* 顶部 */
  .hero{ display:flex; align-items:center; justify-content:space-between; padding:22px 2px 14px; }
  .brand{ display:flex; align-items:center; gap:12px; }
  .logo{
    width:46px; height:46px; border-radius:14px; flex:none;
    background:linear-gradient(135deg,#3b82f6,#6366f1 60%,#8b5cf6);
    box-shadow:0 8px 20px rgba(59,130,246,.32);
    display:grid; place-items:center; color:#fff;
  }
  .logo svg{ width:24px; height:24px; }
  .brand h1{ margin:0; font-size:20px; letter-spacing:.2px; }
  .brand p{ margin:1px 0 0; font-size:12px; color:var(--ink2); }
  .live{ display:flex; align-items:center; gap:7px; padding:7px 11px; border-radius:999px;
         background:rgba(255,255,255,.7); border:1px solid var(--line); font-size:12px; color:var(--ink2); }
  .pulse{ width:8px; height:8px; border-radius:50%; background:var(--ok); position:relative; }
  .pulse::after{ content:""; position:absolute; inset:-4px; border-radius:50%; border:2px solid rgba(14,159,110,.35); animation:ping 1.8s infinite; }
  @keyframes ping{ 0%{ transform:scale(.6); opacity:1 } 80%,100%{ transform:scale(1.5); opacity:0 } }

  .subline{ margin:-2px 2px 14px; font-size:12.5px; color:var(--ink2); display:flex; align-items:center; gap:8px; }
  .subline .sep{ color:var(--muted); }
  .updated{ margin-left:auto; color:var(--muted); font-variant-numeric:tabular-nums; }

  /* 统计 */
  .stats{ display:grid; grid-template-columns:repeat(3,1fr); gap:10px; margin:4px 0 14px; }
  .stat{ background:var(--card); border:1px solid var(--line); border-radius:18px; padding:12px 8px 11px;
         text-align:center; box-shadow:0 6px 18px rgba(30,50,90,.05); }
  .stat b{ display:block; font-size:22px; font-weight:700; line-height:1; }
  .stat span{ font-size:11.5px; color:var(--ink2); }
  .stat.warn b{ color:var(--warn); } .stat.proc b{ color:var(--brand); } .stat.done b{ color:var(--ok); }

  /* 卡片 */
  .card{ background:var(--card); border:1px solid var(--line); border-radius:var(--radius);
         padding:16px 16px 14px; margin-bottom:14px; box-shadow:var(--shadow); }
  .card-head{ display:flex; align-items:center; gap:9px; margin-bottom:12px; }
  .card-head h2{ margin:0; font-size:15px; }
  .ic{ width:26px; height:26px; border-radius:9px; display:grid; place-items:center; flex:none;
       background:var(--brand-soft); color:var(--brand-deep); font-weight:700; }

  /* 待确认 */
  #confirmBox:empty{ display:none; }
  .confirm-card{ background:linear-gradient(180deg,#fffdf8,#fff); border:1px solid #f3d9b8; border-radius:var(--radius);
         padding:15px; margin-bottom:14px; box-shadow:0 14px 34px rgba(245,158,11,.16); }
  .confirm-top{ display:flex; align-items:center; justify-content:space-between; margin-bottom:11px; }
  .confirm-step{ display:inline-flex; align-items:center; gap:7px; font-size:12px; font-weight:700; color:#b45309; }
  .confirm-step .n{ width:20px; height:20px; border-radius:50%; background:#f59e0b; color:#fff; display:grid; place-items:center; font-size:11px; }
  .confirm-kind{ font-size:11px; color:#c4770f; background:var(--warn-soft); padding:3px 9px; border-radius:999px; }
  .confirm-q{ font-size:16px; font-weight:700; line-height:1.4; margin-bottom:12px; }
  .preview{ background:#fff; border:1px dashed #f0d4ac; border-radius:16px; padding:12px 13px; font-size:13.5px;
            color:#4a4f5c; max-height:280px; overflow:auto; margin-bottom:13px; }
  .pv-head{ color:#b45309; font-weight:700; margin:4px 0 8px; }
  .pv-row{ display:flex; gap:8px; padding:3px 0; }
  .pv-k{ flex:none; color:var(--ink2); font-weight:600; }
  .pv-v{ color:var(--ink); overflow-wrap:anywhere; white-space:pre-wrap; }
  .pv-line{ padding:3px 0; color:var(--ink); white-space:pre-wrap; overflow-wrap:anywhere; }
  .confirm-actions{ display:grid; grid-template-columns:1fr 1.6fr; gap:10px; }

  /* 发起任务 */
  .composer-inner{ display:flex; flex-direction:column; gap:10px; }
  input#title{ width:100%; padding:13px 14px; border:1px solid var(--line); border-radius:14px; font-size:15px;
         background:#f8fafd; color:var(--ink); outline:none; transition:.18s; }
  input#title:focus{ border-color:var(--brand); background:#fff; box-shadow:0 0 0 4px rgba(47,107,255,.12); }
  .chips{ display:flex; flex-wrap:wrap; gap:8px; }
  .chip{ padding:7px 12px; border-radius:999px; border:1px solid var(--line); background:#f7f9fd; color:var(--ink2);
         font-size:12.5px; cursor:pointer; }
  .chip:active{ background:var(--brand-soft); color:var(--brand-deep); border-color:#c8d8ff; }

  /* 任务 */
  .task{ position:relative; padding:12px 12px 12px 15px; border:1px solid var(--line); border-radius:16px; margin-bottom:10px; background:#fbfcff; }
  .task:last-child{ margin-bottom:0; }
  .task::before{ content:""; position:absolute; left:0; top:12px; bottom:12px; width:4px; border-radius:4px; background:var(--muted); }
  .task.s-submitted::before{ background:#8ab0ff; } .task.s-processing::before{ background:var(--brand); }
  .task.s-done::before{ background:var(--ok); } .task.s-cancelled::before{ background:var(--muted); }
  .task.s-expired::before{ background:var(--warn); } .task.s-partial::before{ background:var(--warn); }
  .task.s-failed::before, .task.s-duplicate::before{ background:var(--danger); }
  .task-top{ display:flex; align-items:center; justify-content:space-between; gap:8px; }
  .task-id{ font-size:11px; color:var(--muted); font-weight:700; letter-spacing:.5px; }
  .badge{ display:inline-block; padding:2px 9px; border-radius:999px; font-size:11.5px; font-weight:700; }
  .task-title{ font-size:15px; font-weight:700; margin:4px 0 2px; }
  .task-meta{ font-size:12px; color:var(--ink2); display:flex; align-items:center; gap:6px; }
  .task-meta .dt{ color:var(--muted); }
  .st-submitted{ background:#eaf0ff; color:#3b6cf0; } .st-processing{ background:var(--brand-soft); color:var(--brand-deep); }
  .st-done{ background:var(--ok-soft); color:var(--ok); } .st-cancelled{ background:#eef1f6; color:#76839a; }
  .st-expired{ background:var(--warn-soft); color:#b45309; } .st-partial{ background:var(--warn-soft); color:#b45309; }
  .st-failed, .st-duplicate{ background:var(--danger-soft); color:var(--danger); }

  /* 时间线 */
  .timeline{ position:relative; }
  .ev{ position:relative; padding:0 0 16px 26px; }
  .ev:last-child{ padding-bottom:2px; }
  .ev::before{ content:""; position:absolute; left:8px; top:18px; bottom:-2px; width:2px; background:var(--line); }
  .ev:last-child::before{ display:none; }
  .ev .marker{ position:absolute; left:2px; top:4px; width:14px; height:14px; border-radius:50%; background:#fff;
         border:3px solid #c7d4ec; }
  .ev.hot .marker{ border-color:var(--warn); background:var(--warn-soft); }
  .ev.ok .marker{ border-color:var(--ok); background:var(--ok-soft); }
  .ev-time{ font-size:11px; color:var(--muted); font-variant-numeric:tabular-nums; margin-bottom:1px; }
  .ev-text{ font-size:13.5px; color:var(--ink); }

  .empty{ text-align:center; color:var(--muted); font-size:13px; padding:18px 6px; }
  .empty .big{ font-size:30px; display:block; margin-bottom:8px; opacity:.7; }

  .btn{ flex:1; padding:12px 14px; border:0; border-radius:13px; font-size:15px; font-weight:700; cursor:pointer;
        transition:.16s; }
  .btn.primary{ background:linear-gradient(135deg,#2f6bff,#1d4ed8); color:#fff; box-shadow:0 8px 18px rgba(47,107,255,.28); }
  .btn.success{ background:linear-gradient(135deg,#0fa771,#0e9f6e); color:#fff; box-shadow:0 8px 18px rgba(14,159,110,.26); }
  .btn.ghost{ background:#eef2f9; color:var(--ink); }
  .btn.cancel{ background:#fff; color:var(--danger); border:1px solid #f6c8d3; }
  .btn:active{ transform:scale(.985); opacity:.9; }
  .row{ display:grid; grid-template-columns:1fr 1fr; gap:10px; }

  .toast{ position:fixed; left:50%; bottom:28px; transform:translate(-50%,12px); background:#14213a; color:#fff;
          padding:11px 17px; border-radius:999px; font-size:13.5px; opacity:0; transition:.22s; pointer-events:none;
          display:flex; align-items:center; gap:8px; max-width:80vw; box-shadow:0 12px 30px rgba(10,20,40,.3); z-index:50; }
  .toast.on{ opacity:1; transform:translate(-50%,0); }
  .toast .t-ic{ color:#6ee7b7; }

  .foot{ text-align:center; color:var(--muted); font-size:12px; margin-top:18px; line-height:1.7; }
</style>
</head>
<body>
<div class="wrap">
  <header class="hero">
    <div class="brand">
      <div class="logo">
        <svg viewBox="0 0 24 24" fill="none"><path d="M12 3l1.7 4.6L18 9l-4.3 1.4L12 15l-1.7-4.6L6 9l4.3-1.4L12 3z" fill="#fff"/><path d="M19 14l.9 2.4L22 17l-2.1.6L19 20l-.9-2.4L16 17l2.1-.6L19 14z" fill="#fff" opacity=".8"/></svg>
      </div>
      <div>
        <h1>个人助手</h1>
        <p>会成长的个人事务助理</p>
      </div>
    </div>
    <div class="live"><span class="pulse"></span>运行中</div>
  </header>

  <div class="subline">
    <span>Lab1 模拟办事</span><span class="sep">·</span><span>分步审批</span>
    <span class="updated" id="updated">—</span>
  </div>

  <div class="stats">
    <div class="stat warn"><b id="n-waiting">0</b><span>待处理</span></div>
    <div class="stat proc"><b id="n-processing">0</b><span>处理中</span></div>
    <div class="stat done"><b id="n-done">0</b><span>已归档</span></div>
  </div>

  <div id="confirmBox"></div>

  <section class="card">
    <div class="card-head"><span class="ic">＋</span><h2>发起新任务</h2></div>
    <div class="composer-inner">
      <input id="title" placeholder="要办什么事？例如：办理奖学金申请" autocomplete="off" />
      <div class="chips">
        <button class="chip" onclick="setTitle('办理奖学金申请')">办理奖学金申请</button>
        <button class="chip" onclick="setTitle('办理 2026 春季奖学金申请')">2026 春季奖学金申请</button>
      </div>
      <div class="row">
        <button class="btn success" onclick="submitTask()">发起任务</button>
        <button class="btn ghost" onclick="refresh()">刷新</button>
      </div>
    </div>
  </section>

  <section class="card">
    <div class="card-head"><span class="ic">◷</span><h2>任务进度</h2></div>
    <div id="tasks"></div>
  </section>

  <section class="card">
    <div class="card-head"><span class="ic">≡</span><h2>办理时间线</h2></div>
    <div id="events" class="timeline"></div>
  </section>

  <div class="foot">数据与电脑端助手实时共用 · 仅限可信局域网 · 关键操作必须由你确认</div>
</div>

<div id="toast" class="toast"><span class="t-ic">✓</span><span id="toastText"></span></div>

<script>
const STATUS = {submitted:"待处理", processing:"处理中", done:"已归档", cancelled:"已取消", expired:"已超时", partial:"已提交，未发送", failed:"办理失败", duplicate:"重复办理已拦截"};
const STATUS_CLS = {submitted:"st-submitted", processing:"st-processing", done:"st-done", cancelled:"st-cancelled", expired:"st-expired", partial:"st-partial", failed:"st-failed", duplicate:"st-duplicate"};

function toast(msg){
  const el = document.getElementById("toast");
  document.getElementById("toastText").textContent = msg;
  el.classList.add("on");
  clearTimeout(el._t);
  el._t = setTimeout(()=>el.classList.remove("on"), 1800);
}

function esc(s){ return String(s).replace(/[&<>"']/g, c => (
  {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])); }

function setTitle(t){ document.getElementById("title").value = t; document.getElementById("title").focus(); }

async function refresh(){
  try {
    const r = await fetch("/api/state");
    const d = await r.json();
    renderConfirm(d.pending_confirm || []);
    renderTasks(d.tasks || []);
    renderEvents(d.events || []);
    document.getElementById("updated").textContent = "更新 " + new Date().toLocaleTimeString("zh-CN", {hour12:false});
  } catch(e) { toast("连接失败，检查是否同一 WiFi"); }
}

function confirmMeta(question){
  return /邮件/.test(question)
    ? {step:"2", label:"发送邮件", kind:"发送"}
    : {step:"1", label:"提交表单", kind:"提交"};
}

function previewHtml(text){
  return String(text||"").split(/\r?\n/).filter(l=>l.trim().length).map(line=>{
    if(/^【/.test(line)) return `<div class="pv-head">${esc(line)}</div>`;
    const m = line.match(/^\s*(\S{1,20}?)\s*[：:]\s*(.*)$/);
    if(m && m[2]) return `<div class="pv-row"><span class="pv-k">${esc(m[1])}</span><span class="pv-v">${esc(m[2])}</span></div>`;
    return `<div class="pv-line">${esc(line)}</div>`;
  }).join("");
}

function renderConfirm(list){
  const box = document.getElementById("confirmBox");
  if(!list.length){ box.innerHTML = ""; return; }
  box.innerHTML = list.map(c => {
    const meta = confirmMeta(c.question || "");
    return `
    <div class="confirm-card">
      <div class="confirm-top">
        <span class="confirm-step"><span class="n">${meta.step}</span>需要你确认</span>
        <span class="confirm-kind">${meta.kind}</span>
      </div>
      <div class="confirm-q">${esc(c.task_id)} · ${esc(c.question)}</div>
      <div class="preview">${previewHtml(c.preview||"")}</div>
      <div class="confirm-actions">
        <button class="btn cancel" onclick="answer('${esc(c.task_id)}','${esc(c.request_id)}','取消')">取消</button>
        <button class="btn success" onclick="answer('${esc(c.task_id)}','${esc(c.request_id)}','确认')">确认</button>
      </div>
    </div>`;
  }).join("");
}

function renderTasks(list){
  const el = document.getElementById("tasks");
  let waiting = 0, processing = 0, done = 0;
  list.forEach(t => {
    if(t.status === "submitted") waiting++;
    else if(t.status === "processing") processing++;
    else if(t.status === "done") done++;
  });
  document.getElementById("n-waiting").textContent = waiting;
  document.getElementById("n-processing").textContent = processing;
  document.getElementById("n-done").textContent = done;

  if(!list.length){ el.innerHTML = '<div class="empty"><span class="big">🧾</span>还没有任务，在上面发起一个</div>'; return; }
  el.innerHTML = list.slice().reverse().map(t => {
    const cls = STATUS_CLS[t.status] || "st-submitted";
    const label = STATUS[t.status] || t.status;
    const when = t.created_at ? t.created_at.replace("T", " ").slice(5,16) : "";
    return `
    <div class="task s-${esc(t.status)}">
      <div class="task-top"><span class="task-id">${esc(t.id)}</span><span class="badge ${cls}">${esc(label)}</span></div>
      <div class="task-title">${esc(t.title)}</div>
      <div class="task-meta">${esc(t.detail||"")}<span class="dt">${esc(when)}</span></div>
    </div>`;
  }).join("");
}

function renderEvents(list){
  const el = document.getElementById("events");
  if(!list.length){ el.innerHTML = '<div class="empty"><span class="big">○</span>暂无记录</div>'; return; }
  el.innerHTML = list.slice(-20).reverse().map(e => {
    const text = String(e.text || "");
    const hot = /确认|审批|答复/.test(text);
    const ok = /归档|发送|提交|done/.test(text);
    const cls = hot ? "hot" : (ok ? "ok" : "");
    const time = (e.at || "").replace("T", " ").slice(11,16);
    return `<div class="ev ${cls}"><span class="marker"></span><div class="ev-time">${esc(time)}</div><div class="ev-text">${esc(text)}</div></div>`;
  }).join("");
}

async function submitTask(){
  const title = document.getElementById("title").value.trim();
  if(!title){ toast("先填一下要办什么"); return; }
  try {
    const r = await fetch("/api/task", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({title})});
    if(!r.ok){ toast("发起失败，请重试"); return; }
    document.getElementById("title").value = "";
    toast("已发起，等电脑端流程接管");
  } catch(e){ toast("网络异常，检查服务是否在运行"); }
  refresh();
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
