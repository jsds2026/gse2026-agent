"""Lab2 算力换智力循环：effort 越高，探索、查证、修改越多。

对齐 Lab2 官方要求：
    维护一个持续更新的 Workspace，保存资料来源、当前答案、review 意见和历史较优版本。
    每一轮都做一次「求解 → 检查 → 根据反馈修改」，由 effort 控制最多执行多少轮，
    或者最多花多少 token。预算用完或已经满足验收条件时停止；
    新一轮没有改善，就保留之前更好的版本。

三个关键设计（都是官方明确点到的）：
1. 搜索树：节点是求解状态，边是一次引导。先广度采样几个方向，再深入有希望的那个
   ——对应官方说的「先在设计空间中广泛采样、评估，再深入有希望的方向」。
2. 无改善就保留旧版本：只有分数严格更高才采纳，绝不用最后一次输出覆盖历史最佳。
3. 评价标准提前写死在 RUBRIC 里，不看到结果再挑指标。

solve 和 review 分成两次独立调用、两个不同角色——对应官方引用的 Humanize 案例
「由不同角色分别承担实现和 review」。同一模型自评容易自我宽容。
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from llm import chat, LLMResult
from context_engineering import select_context, format_context
from research_workspace import Workspace

# ---------- effort 档位 ----------

# rounds = 额外轮数（不含第 0 轮的直接求解）
# branches = 广度阶段从同一状态尝试几个不同方向
EFFORT = {
    "direct": {"rounds": 0, "branches": 0, "token_budget": 0},
    "low":    {"rounds": 2, "branches": 1, "token_budget": 12000},
    "high":   {"rounds": 5, "branches": 2, "token_budget": 40000},
}

# ---------- 引导 prompt 库 ----------
# 都是 high-level、却能显著改变搜索走向的引导。官方举例：找出证明中最可疑的一步、
# 寻找支持相反结论的资料、换一种算法试试、先构造最简单特例验证猜想。
GUIDES = [
    "找出当前答案里最可疑、最缺证据的一句论断，只针对它补充依据或直接修正。",
    "寻找支持相反结论的资料或反例，检查当前结论是否真的站得住。",
    "先构造一个最简单的特例，检验当前结论在这个特例下是否成立。",
    "换一种完全不同的结构和思路重写，不要沿用当前的组织方式。",
    "检查是否遗漏了问题里的关键约束、前提或隐含要求，补上被忽略的部分。",
]

# ---------- 评价标准（必须提前定好） ----------
# 官方要求：提前定好评价标准，避免看到结果之后才挑对自己有利的指标。
RUBRIC = [
    ("事实准确", "答案中的事实与提供的资料一致，没有编造"),
    ("依据充分", "关键结论有资料支撑，能指出依据来源"),
    ("需求完成", "回答了问题的全部要求，没有遗漏关键点"),
    ("风险透明", "不确定的地方明确标注，没有把猜测当结论"),
]

SOLVE_SYSTEM = """你是个人研究助手。基于【资料】回答【问题】。

要求：
1. 只使用资料里的事实。资料没有的信息用【待补充】标注，绝不编造。
2. 关键结论要指出依据，写成 [资料编号] 的形式，例如 [1]、[3]。
3. 结构清晰，分条列出。
4. 如果给了【本轮引导】，必须正面回应它，不要绕开。

【资料】
{context}
"""

REVIEW_SYSTEM = """你是严格独立、**手很紧**的评审。你看不到答案的作者是谁，也不要猜测。

按下面四条标准给答案打分，每条 0-10 分：
{rubric}

**评分纪律（务必遵守）：**
- 不要因为答案诚实、格式好看、语气谦虚就给高分。诚实是底线，不是优点。
- 9 分以上意味着"挑不出实质问题"。只要有任何一个关键点没答到位，就不许给 9 分以上。
- 如果答案用【待补充】回避了问题的核心要求：
  - 资料里其实有答案 → 需求完成给 3 分以下，并在 issues 里点名。
  - 资料里确实没有 → 【待补充】是正确做法，不扣分，但要在 issues 里写明"资料缺失"。
- 缺依据的结论、没标注的不确定、把猜测写成事实，都要狠狠扣分。
- issues 和 open_questions 必须具体到句子，不要写"可以更详细"这种空话。

只输出一个 JSON 对象，不要任何多余文字。格式：
{{
  "scores": {{"事实准确": 0, "依据充分": 0, "需求完成": 0, "风险透明": 0}},
  "score": 0.0,
  "issues": ["具体问题，指名道姓指出哪一句有问题"],
  "open_questions": ["还没解决、值得下一轮追的问题"],
  "verdict": "一句话总评"
}}

score 是四项的算术平均，保留一位小数。
"""


def _parse_review(text: str) -> dict:
    """从模型输出里抠出 JSON。模型爱加代码围栏和前后废话，得容错。"""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    m = re.search(r"\{.*\}", t, re.S)
    if not m:
        return {"score": 0.0, "issues": ["评审输出无法解析"], "open_questions": [],
                "verdict": text[:120], "parse_failed": True}
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return {"score": 0.0, "issues": ["评审 JSON 解析失败"], "open_questions": [],
                "verdict": text[:120], "parse_failed": True}

    scores = data.get("scores") or {}
    vals = [float(v) for v in scores.values() if isinstance(v, (int, float))]
    score = float(data["score"]) if isinstance(data.get("score"), (int, float)) else (
        round(sum(vals) / len(vals), 1) if vals else 0.0)
    return {
        "score": score,
        "scores": scores,
        "issues": [str(x) for x in (data.get("issues") or [])][:6],
        "open_questions": [str(x) for x in (data.get("open_questions") or [])][:5],
        "verdict": str(data.get("verdict", ""))[:200],
    }


def _tokens(r: LLMResult) -> int:
    return (r.prompt_tokens or 0) + (r.completion_tokens or 0)


def _state_block(ws: Workspace) -> str:
    """把「资料 + 候选答案 + 未解决问题」拼成 solve state。"""
    parts = []
    best = ws.best()
    if best:
        parts.append(f"【当前候选答案】（评分 {best.score}）\n{best.answer}")
        if best.review.get("issues"):
            parts.append("【上一轮评审指出的问题】\n" +
                         "\n".join(f"- {i}" for i in best.review["issues"]))
    if ws.open_questions:
        parts.append("【未解决的问题】\n" + "\n".join(f"- {q}" for q in ws.open_questions))
    return "\n\n".join(parts)


def _solve(ws: Workspace, guide: str, llm_fn) -> tuple[str, LLMResult]:
    user = f"【问题】\n{ws.problem}"
    state = _state_block(ws)
    if state:
        user += f"\n\n{state}"
    if guide:
        user += f"\n\n【本轮引导】\n{guide}"
    user += "\n\n请给出这一轮的答案。"

    r = llm_fn([
        {"role": "system", "content": SOLVE_SYSTEM.format(context=format_context(ws.sources))},
        {"role": "user", "content": user},
    ], temperature=0.6)
    return (r.content.strip() if r.ok else ""), r


def _review(ws: Workspace, answer: str, llm_fn) -> tuple[dict, LLMResult]:
    rubric = "\n".join(f"- {name}：{desc}" for name, desc in RUBRIC)
    user = (f"【问题】\n{ws.problem}\n\n"
            f"【资料】\n{format_context(ws.sources)}\n\n"
            f"【待评答案】\n{answer}")
    r = llm_fn([
        {"role": "system", "content": REVIEW_SYSTEM.format(rubric=rubric)},
        {"role": "user", "content": user},
    ], temperature=0.2)
    return (_parse_review(r.content) if r.ok else
            {"score": 0.0, "issues": [f"评审调用失败：{r.error}"], "open_questions": []}), r


def _depth_guide(ws: Workspace) -> str:
    """深度阶段：不再用通用引导，而是针对上一轮评审留下的未解决问题。"""
    qs = ws.open_questions
    if qs:
        return "针对下列未解决问题逐条处理，每条都要给出结论或说明为什么现在解决不了：\n" + \
               "\n".join(f"- {q}" for q in qs)
    return "把当前答案里最薄弱的环节补强，并说明补强后结论是否还成立。"


def _next_guides(ws: Workspace, n: int) -> list[str]:
    """从引导库里取还没用过的。"""
    unused = [g for g in GUIDES if g not in ws.used_guides]
    return unused[:n]


def run_research(
    problem: str,
    *,
    effort: str = "low",
    task_id: str = "",
    llm_fn=chat,
    resume: bool = True,
    accept_score: float = 9.0,
    budget_chars: int = 3000,
    max_rounds: int | None = None,
    token_budget: int | None = None,
    verbose: bool = True,
) -> Workspace:
    """跑一次算力换智力循环，返回填好的 Workspace。

    effort: direct / low / high，决定额外轮数、广度分支数和 token 预算。
    llm_fn: 可注入，测试用假模型就不花 token。
    resume:  同 task_id 有落盘状态就接着跑（中断恢复）。
    """
    if effort not in EFFORT:
        raise ValueError(f"effort 必须是 {list(EFFORT)} 之一")

    cfg = EFFORT[effort]
    rounds = cfg["rounds"] if max_rounds is None else max_rounds
    budget = cfg["token_budget"] if token_budget is None else token_budget
    branches = cfg["branches"]

    ws = Workspace.load_or_create(problem, effort=effort, task_id=task_id,
                                  budget_rounds=rounds, budget_tokens=budget)
    if not resume:
        ws = Workspace(problem, effort=effort, task_id=task_id or ws.task_id,
                       budget_rounds=rounds, budget_tokens=budget)
    else:
        # 恢复时用本次传入的预算覆盖落盘的旧预算，
        # 否则上次用小预算跑完就再也续不动了。
        ws.budget_rounds = rounds
        ws.budget_tokens = budget
        ws.effort = effort

    def log(msg: str):
        if verbose:
            print(msg, flush=True)

    ws.status = "running"
    ws.save()

    # ---- 上下文工程：只在第一次做，后续轮复用同一批资料 ----
    if not ws.sources:
        sel, drp = select_context(problem, budget_chars=budget_chars)
        ws.set_context(sel, drp)
        log(f"[上下文] 选入 {len(sel)} 块，丢弃 {len(drp)} 块")

    # ---- 第 0 轮：直接求解 ----
    if not ws.versions:
        answer, r = _solve(ws, "", llm_fn)
        if not answer:
            ws.finish("stopped", f"求解失败：{r.error}")
            return ws
        review, rr = _review(ws, answer, llm_fn)
        v = ws.add_version(guide="", parent=-1, answer=answer, review=review,
                           tokens=_tokens(r) + _tokens(rr), elapsed_ms=r.elapsed_ms + rr.elapsed_ms,
                           note="直接求解")
        ws.adopt(v.vid)
        ws.set_open_questions(review.get("open_questions", []))
        log(f"[轮 0] 直接求解 → {v.score} 分 · {review.get('verdict', '')[:50]}")

    if ws.best() and ws.best().score >= accept_score:
        ws.finish("done", f"已达到验收条件（{ws.best().score} ≥ {accept_score}）")
        return ws

    # ---- 广度阶段：从同一状态试几个不同方向 ----
    if branches > 0 and rounds > 0:
        for guide in _next_guides(ws, branches):
            exhausted, why = ws.budget_exhausted()
            if exhausted:
                ws.finish("stopped", why)
                return ws
            answer, r = _solve(ws, guide, llm_fn)
            if not answer:
                log(f"[广度] 求解失败：{r.error}")
                continue
            review, rr = _review(ws, answer, llm_fn)
            before = ws.best().score if ws.best() else 0.0
            v = ws.add_version(guide=guide, parent=ws.best().vid, answer=answer, review=review,
                               tokens=_tokens(r) + _tokens(rr),
                               elapsed_ms=r.elapsed_ms + rr.elapsed_ms, note="广度采样")
            improved = v.score > before
            if improved:
                ws.adopt(v.vid)
                ws.set_open_questions(review.get("open_questions", []))
            ws.rounds_done += 1
            ws.save()
            log(f"[广度] v{v.vid} {v.score} 分 {'↑采纳' if improved else '↓无改善，保留旧版'} · {guide[:22]}")

    # ---- 深度阶段：沿最有希望的方向继续 ----
    while ws.rounds_done < rounds:
        exhausted, why = ws.budget_exhausted()
        if exhausted:
            ws.finish("stopped", why)
            return ws
        best = ws.best()
        if best and best.score >= accept_score:
            ws.finish("done", f"已达到验收条件（{best.score} ≥ {accept_score}）")
            return ws

        guide = _depth_guide(ws)
        answer, r = _solve(ws, guide, llm_fn)
        if not answer:
            ws.finish("stopped", f"求解失败：{r.error}")
            return ws
        review, rr = _review(ws, answer, llm_fn)
        before = best.score if best else 0.0
        v = ws.add_version(guide=guide, parent=best.vid if best else -1, answer=answer, review=review,
                           tokens=_tokens(r) + _tokens(rr),
                           elapsed_ms=r.elapsed_ms + rr.elapsed_ms, note="深度推进")
        improved = v.score > before
        if improved:
            ws.adopt(v.vid)
            ws.set_open_questions(review.get("open_questions", []))
        ws.rounds_done += 1
        ws.save()
        log(f"[深度] v{v.vid} {v.score} 分 {'↑采纳' if improved else '↓无改善，保留旧版'}")
        if not improved and ws.rounds_done >= rounds:
            break

    if ws.status == "running":
        ws.finish("done", f"轮数用完（共 {len(ws.versions)} 版）")
    return ws


if __name__ == "__main__":
    from datetime import datetime

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    effort = "low"
    task_id = ""
    for a in sys.argv[1:]:
        if a.startswith("--effort="):
            effort = a.split("=", 1)[1]
        elif a.startswith("--task="):
            task_id = a.split("=", 1)[1]

    problem = " ".join(args) or "我下学期要办的事有哪些？请按截止时间排个序，每件事说明要准备什么。"
    # 默认每次新开 task_id，避免撞上历史 workspace 静默恢复旧任务。
    # 要续跑就显式 --task=<id>。
    if not task_id:
        task_id = f"cli-{datetime.now().strftime('%m%d-%H%M%S')}"

    ws = run_research(problem, effort=effort, task_id=task_id)
    print()
    print(ws.render())
