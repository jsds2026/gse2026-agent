# Lab 1 · 会成长的个人助手 —— 完整实现

状态：✅ 五项基础能力 + 成长机制全部实现，测试通过，真实 API 端到端验证通过。

## 官方要求对照

官方要求实现「具备五项基础能力的、持续为你工作的个人助手」，并把成功流程和纠正沉淀成可复用记忆、用 Git 管理。本实现逐条对齐：

| # | 官方能力 | 实现模块 | 关键验收点 | 状态 |
|---|---------|---------|-----------|------|
| 1 | 个人数据库 | `personal_db.py` + `personal_assistant.py` | 索引检索、定位原文（文件名+行号）、资料变化增量更新 | ✅ |
| 2 | smail 邮箱 | `mock_smail.py` + `mail_assistant.py` | 收新邮件、关联历史、拟草稿、确认后发送、不重复处理/发送 | ✅ |
| 3 | ehall 事务 | `mock_ehall.py` | 查询、材料准备、表单填写；提交前展示后果+确认；退课/撤销拒绝自动执行 | ✅ |
| 4 | 手机端联动 | `phone_gateway.py` | 手机发起任务、看进度、编辑草稿、确认操作；不依赖桌面常开窗口 | ✅ |
| 5 | 能力组合 | `workflow.py` | 跨工具共享上下文，一条可反复用的完整流程 | ✅ |
| + | 成长机制 | `growth.py` + `data/rules/LESSONS.md` | 纠正保存成可读可改规则，新会话自动加载应用 | ✅ |

> 说明：邮件、ehall、手机端目前是**可插拔的模拟实现**（`MockSmail` / `MockEhall` / `PhoneGateway`），因为尚无真实 smail/ehall 权限。将来拿到权限，只需替换对应模块的内部实现，上层 `workflow.py` 不用改。这符合"不阻塞开发、不返工架构"的策略。

## 快速开始

所有命令在项目根目录 `D:\AI\gse2026-agent` 下、用项目专用 Python 运行：

```powershell
cd D:\AI\gse2026-agent

# 1) 个人数据库：带出处问答
.\.venv\Scripts\python.exe src/personal_assistant.py "我的学号是多少？"

# 2) 邮箱：收新邮件并拟草稿（不会自动发送）
.\.venv\Scripts\python.exe src/mail_assistant.py --fresh

# 3) ehall：看事务目录、材料清单、高风险拒绝演示
.\.venv\Scripts\python.exe src/mock_ehall.py --fresh

# 4) 手机端看板：发起任务→确认→时间线
.\.venv\Scripts\python.exe src/phone_gateway.py --fresh

# 5) 成长规则：查看 / 新增一条纠正
.\.venv\Scripts\python.exe src/growth.py
.\.venv\Scripts\python.exe src/growth.py --learn "场景" "规则内容" "命中词1,命中词2"

# 6) 能力组合：完整流程（演示视频主干）
.\.venv\Scripts\python.exe src/workflow.py --fresh

# 7) 全量测试（除了 test_llm，其余不花 Token）
.\.venv\Scripts\python.exe tests/test_personal_db.py
.\.venv\Scripts\python.exe tests/test_mail.py
.\.venv\Scripts\python.exe tests/test_ehall.py
.\.venv\Scripts\python.exe tests/test_growth.py
.\.venv\Scripts\python.exe tests/test_workflow.py
.\.venv\Scripts\python.exe tests/test_llm.py
```

## 一条完整流程（workflow.py 的 8 步）

1. **手机发起任务** —— `p001 办理奖学金申请`（手机端联动）
2. **邮箱收到通知** —— 教务处奖学金通知，关联出 2 封历史往来
3. **检索资料 + 成长规则** —— 命中 4 处个人资料、2 条成长规则
4. **生成办理计划** —— 跨工具共享上下文，模型整理材料清单与时间安排
5. **手机追问确认** —— 请求用户明确同意
6. **ehall 表单** —— 预览 5 个关键字段，确认后提交
7. **邮件草稿** —— 确认后发送（未确认则草稿保留）
8. **结果归档** —— 写回 `data/notes/办理归档.md`，下次检索可命中（闭环）

真实 API 演示中，模型正确区分了「说明会时间 01-10」与「提交截止 01-20」——这正是成长规则 R001 生效的证据。

## 关键设计（为什么这么做）

- **幂等性（第2项硬要求）**：`mark_processed` + `sent_ids` 双重保证，重复检查邮箱不会重复处理/发送同一封邮件。`test_mail.py` 专测此点。
- **保守原则（第3项硬要求）**：事务分三级风险——`SAFE` 查询直接执行、`CONFIRM` 提交需 preview + 明确确认、`HIGH_RISK`（退课/撤销）永远拒绝自动执行并给人工指引。测试中确认即使带 `user_confirmed=True` 也拒绝退课。
- **成长规则是纯 Markdown**：`data/rules/LESSONS.md` 人能直接用记事本读改（官方明确要求"可读可改"），按命中词匹配场景、注入 system prompt，新会话自动生效。`test_growth.py` 专测跨会话复用。
- **归档形成闭环**：办理结果写回个人数据库（`data/notes/`），下一轮检索能命中，助手"记住"办过的事。
- **可插拔**：邮件/ehall/手机端都是独立模块，换真实系统只改模块内部，不动编排层。
- **零新依赖**：全程只用标准库 + 已有的 httpx/dotenv，没引入向量库或爬虫框架，代码可读可改。

## 目录与运行产物

```
src/
  llm.py              统一模型调用封装
  personal_db.py      个人数据库（索引/检索/增量更新）
  personal_assistant.py 带出处问答
  mock_smail.py       模拟邮箱后端
  mail_assistant.py   邮件拟稿助手
  mock_ehall.py       模拟 ehall（风险分级）
  phone_gateway.py    手机端联动看板
  growth.py           成长规则（读写 LESSONS.md）
  workflow.py         跨工具能力组合（8 步流程）
data/
  notes/              个人资料（进 Git，虚构样例）
   办理归档.md          运行结果（已 gitignore）
  rules/LESSONS.md    成长规则（进 Git，可读可改）
  mock/               邮箱/ehall/手机运行状态（已 gitignore）
  index.json          检索索引（已 gitignore）
tests/                六个测试套件
```

## 待确认（不阻塞开发）

- 真实 smail / ehall 权限：按约定放第一周周报顺带问师兄，拿到后替换三个 mock 模块。
- 演示视频内容：师兄只说"要有演示视频"未指定内容；本项目的 `workflow.py` 完整流程可作为演示主体，第一周向师兄确认。
