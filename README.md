# GSE 2026 Agent 实战项目

课程：jyywiki.cn/GSE/2026 —— Agent 方向

## 当前进度

- ✅ **Lab 1「会成长的个人助手」：五项基础能力 + 成长机制全部实现**，详见 [`docs/LAB1-完整实现.md`](docs/LAB1-完整实现.md)
- ⬜ Lab 2：Deeper Research（待开始）
- ⬜ Lab 3：蒸馏你自己（待开始）

## 目录结构

- `docs/` —— 项目 Spec、设计文档、周报
  - `PROJECT-SPEC.md` —— 项目做什么 / 不做什么 / 怎么验收
  - `LAB1-个人数据库.md` —— 个人数据库第一块说明
  - `LAB1-完整实现.md` —— Lab1 五项能力完整说明
- `src/` —— Agent 实现代码
  - `llm.py` 统一模型调用；`personal_db.py` / `personal_assistant.py` 个人数据库
  - `mock_smail.py` / `mail_assistant.py` 邮箱；`mock_ehall.py` 事务；`phone_gateway.py` 手机端
  - `growth.py` 成长规则；`workflow.py` 跨工具完整流程
- `tests/` —— 六个测试套件（除 llm 外均不花 Token）
- `data/` —— 个人资料、成长规则、运行产物（索引/状态/归档已 gitignore）
- `outputs/` —— 运行日志、截图、演示产物（不进 Git）

## 快速运行

```powershell
cd D:\AI\gse2026-agent
.\.venv\Scripts\python.exe src/workflow.py --fresh      # 完整流程演示（演示视频主干）
.\.venv\Scripts\python.exe src/personal_assistant.py "我的学号是多少？"
.\.venv\Scripts\python.exe tests/test_workflow.py       # 跑测试
```

## 环境

Python 隔离环境 `.venv`（httpx + python-dotenv）；`.env` 存放模型 API 密钥（已 gitignore，切勿提交）。复制 `.env.example` 为 `.env` 填入密钥即可。

## 说明

- 邮件 / ehall / 手机端目前为可插拔的模拟实现，拿到真实权限后替换对应模块即可。
- 所有个人资料均为虚构样例；真实敏感信息请放 `data/raw/`（已 gitignore），不要进公开仓库。
