# GSE 2026 Agent 实战项目

课程：jyywiki.cn/GSE/2026 —— Agent 方向

## 当前进度

- ✅ **Lab 1「会成长的个人助手」：核心闭环已实现**（个人数据库、模拟邮箱、模拟 ehall、真实局域网手机看板、能力组合与成长规则），详见 [`docs/LAB1-完整实现.md`](docs/LAB1-完整实现.md)
  - 手机端联动是真 Web 服务，手机浏览器可直接访问；目前支持发起任务、查看进度和**两次独立确认**（见下方「手机看板」）
  - ⚠️ 尚未实现的一处：官方要求里的**手机端直接编辑草稿**还没有接到看板
- ✅ **Lab 2「Deeper Research」：effort 三档 + 搜索树 + 上下文工程 + 评估对照已实现**，详见 [`docs/LAB2-深度研究.md`](docs/LAB2-深度研究.md)
  - 实测 direct 7.3 / low 8.2 / high 8.8 分，盲评胜者 high
- ⬜ Lab 3：蒸馏你自己（待开始）

## 目录结构

- `docs/` —— 项目 Spec、设计文档、周报
  - `PROJECT-SPEC.md` —— 项目做什么 / 不做什么 / 怎么验收
  - `LAB1-个人数据库.md` —— 个人数据库第一块说明
  - `LAB1-完整实现.md` —— Lab1 五项能力完整说明
  - `手机看板-产品功能与需求说明.html` —— 手机端界面与交互 PRD（含新界面截图）
  - `汇报-给师兄-文字消息.md` / `汇报-给师兄-口头提纲.md` —— 对外汇报材料
- `src/` —— Agent 实现代码
  - `llm.py` 统一模型调用；`personal_db.py` / `personal_assistant.py` 个人数据库
  - `mock_smail.py` / `mail_assistant.py` 邮箱；`mock_ehall.py` 事务
  - `phone_gateway.py` 手机端状态网关；`phone_server.py` **手机可访问的局域网 Web 看板**
  - `lab_console.py` + `lab_console_ui.html` **电脑端 Lab1 可视化控制台**（本地网站，端口 8787）
  - `growth.py` 成长规则；`workflow.py` 跨工具完整流程
  - **Lab2**：`research_workspace.py` 求解状态；`context_engineering.py` 预算内选材；
    `deep_research.py` effort 主循环与搜索树；`eval_lab2.py` 三档对照与盲评
- `tests/` —— 七个测试套件（除 llm 外均不花 Token）
- `data/` —— 个人资料、成长规则、运行产物（索引/状态/归档已 gitignore）
- `outputs/` —— 运行日志、截图、演示产物（不进 Git）
- `start_phone.bat` —— 双击启动手机看板；`手机看板连接说明.txt` —— 连接步骤与排错
- `start_lab_console.bat` —— 双击启动电脑端 Lab1 可视化控制台并自动打开浏览器

## 快速运行

```powershell
cd D:\AI\gse2026-agent
.\.venv\Scripts\python.exe src/workflow.py --wait-phone --reset-backends   # Lab1 完整流程（演示主干，依次等手机两次确认）
.\.venv\Scripts\python.exe src/lab_console.py                              # 电脑端 Lab1 可视化控制台（自动开浏览器）
.\.venv\Scripts\python.exe src/personal_assistant.py "我的学号是多少？"
.\.venv\Scripts\python.exe tests/test_workflow.py                          # 跑测试
.\.venv\Scripts\python.exe src/deep_research.py --effort=high "你的问题"    # Lab2 深度研究
.\.venv\Scripts\python.exe src/eval_lab2.py --tasks 1                      # Lab2 三档对照（含盲评）
.\.venv\Scripts\python.exe tests/test_lab2.py                              # Lab2 测试（不花 token）
```

## 电脑端 Lab1 可视化控制台（推荐先用这个看）

双击 `start_lab_console.bat`，或在项目根目录运行：

```powershell
.\.venv\Scripts\python.exe src\lab_console.py
```

浏览器会自动打开 `http://127.0.0.1:8787`。这是**只监听本机**的桌面可视化网站，包含：

- **总览**：五项能力地图、资料/规则/ehall/邮件统计、最近任务、实时时间线；
- **一键演示**：`开始演示`（真实 DeepSeek）或 `快速演示`（不调用模型），在网页中完成**两次独立审批**，自动展示八步流程与办理计划；
- **数据与产物**：只读查看 Markdown 资料库、模拟邮箱/ehall 状态、归档文件；
- **成长规则**：以卡片展示可读可改的规则和命中词。

> 控制台只绑 `127.0.0.1:8787`，不对局域网/公网开放；手机真实审批仍用 `phone_server.py`（8765），两者共用同一份 `data/mock` 状态，不要同时各跑一个流程。

## 手机看板（Lab1 第 4 项「手机端联动」）

手机和电脑连同一 WiFi（或电脑连手机热点），电脑上双击 `start_phone.bat`，手机浏览器打开终端打印的地址即可。手机看板不依赖某个桌面聊天窗口，但需要电脑上的 `phone_server.py` 进程保持运行；关闭服务或运行它的终端后手机就无法继续访问/确认。

```powershell
.\.venv\Scripts\python.exe src/phone_server.py           # 默认 8765 端口
.\.venv\Scripts\python.exe src/phone_server.py --port 9000
```

**首次使用需放行防火墙**（管理员终端执行一次）：

```
netsh advfirewall firewall add rule name="GSE Phone Board" dir=in action=allow protocol=TCP localport=8765 profile=any
netsh advfirewall firewall set rule name="python.exe" new enable=no
```

手机上能：发起任务、查看进度与时间线、对操作点"确认/取消"。涉及提交和发送时，看板会依次弹出**两张独立审批卡**：

1. **ehall 提交**：展示学号、姓名、成绩单、导师推荐信、申请类型及后果，确认后才提交。
2. **邮件发送**：展示收件人、主题、正文草稿，确认后才发送。

两次都确认才会归档；第一次取消或超时，不提交也不发送；第一次确认、第二次取消或超时，表单已提交但邮件未发送（看板状态 `partial`）。审批请求绑定 `request_id`，过期或旧的卡片不能重放。当前限制：手机端还不能直接编辑邮件草稿，发送前核对的是模型生成的草稿。

数据与电脑端共用 `data/mock/phone.json`，实时同步。

> 服务监听全网卡，仅在可信局域网下使用。详细步骤见 `手机看板连接说明.txt`，演示用法见 `docs/DEMO-演示脚本.md`。

## 环境

Python 隔离环境 `.venv`（httpx + python-dotenv）；`.env` 存放模型 API 密钥（已 gitignore，切勿提交）。复制 `.env.example` 为 `.env` 填入密钥即可。

## 说明

- 邮件 / ehall 目前为可插拔的模拟实现，拿到真实权限后替换对应模块即可。手机端是真实的局域网 Web 服务，但仍需要电脑上的服务进程与流程进程运行。
- 所有个人资料均为虚构样例；真实敏感信息请放 `data/raw/`（已 gitignore），不要进公开仓库。
