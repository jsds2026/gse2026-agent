"""Lab2 评估对照：direct / low / high 三档，同输入同模型，比质量、耗时、token。

对齐 Lab2 官方要求：
    挑几个实际会用到的任务，固定输入资料和基础模型，分别运行直接求解、低 effort
    和高 effort，并同时记录结果、耗时和 token 消耗。提前定好评价标准……
    评估本身也很消耗 token，因此本实验不强求完整的评测，
    先积累几个能看出改进和退步的真实案例即可。

三条自我约束（都来自官方原文）：
1. 评价标准写在 deep_research.RUBRIC 里，评估前就定死，不看到结果再挑指标。
2. 盲评：隐藏 effort 标签、打乱顺序，再让模型比较，并要求指出具体依据。
   同一份答案换个位置就可能赢，所以顺序必须打乱。
3. 退步案例必须保留——官方明说「多轮框架可能更贵却更差」，只报好的等于自欺。

用法：
    .venv/Scripts/python.exe src/eval_lab2.py                    # 全部任务、三档、含盲评
    .venv/Scripts/python.exe src/eval_lab2.py --tasks 1          # 只跑 1 个任务（省 token）
    .venv/Scripts/python.exe src/eval_lab2.py --no-blind         # 跳过盲评
"""
import json
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from llm import chat
from deep_research import run_research, RUBRIC, EFFORT
from research_workspace import RESEARCH_DIR

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = PROJECT_ROOT / "outputs"

# ---------- 固定任务集 ----------
# 挑的都是「跨文件综合 + 要套用规则」的任务，不是单点查表。
# 原因：单点查表 direct 就能满分，effort 再高也看不出差别；
# 只有需要把几份资料拼起来、还要套上办事备忘里的规则时，多轮查证才有机会改善。
# 同时故意留了资料里没有的坑（比如具体截止日期），检验它会不会编。
TASKS = [
    "我下学期要办的事有哪些？请按截止时间排个序，每件事说明要准备什么，"
    "并指出哪些环节需要我提前确认、哪些操作不能自动代办。",
    "帮我核对我的证件和校园账号信息：有哪些证件、分别什么时候到期、"
    "哪些账号是同一个号、哪些是示例数据不能当真。",
    "我要办校园卡补办和奖学金申请，把这两件事需要的东西、入口、"
    "以及容易搞混的时间点整理成一份清单。",
]

BLIND_SYSTEM = """你是独立评审。你不知道这些答案分别是哪个系统生成的，也不要猜。

请比较两份答案，判断哪一份更好，并**必须指出具体依据**——
引用答案里的原句说明它好在哪或差在哪。不要写"更详细""更清晰"这种没有依据的评价。

只输出 JSON，不要多余文字：
{
  "winner": "A" 或 "B" 或 "tie",
  "reason": "具体依据，引用原句",
  "a_pros": ["A 的优点"],
  "a_cons": ["A 的缺点"],
  "b_pros": ["B 的优点"],
  "b_cons": ["B 的缺点"]
}
"""


def _parse_json(text: str) -> dict:
    t = re.sub(r"^```(?:json)?\s*", "", text.strip())
    t = re.sub(r"\s*```$", "", t)
    m = re.search(r"\{.*\}", t, re.S)
    if not m:
        return {"parse_failed": True, "raw": text[:200]}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {"parse_failed": True, "raw": text[:200]}


def blind_compare(problem: str, answers: dict[str, str], *, seed: int = 0, llm_fn=chat) -> dict:
    """隐藏标签、打乱顺序后让模型比较。

    answers: {effort: answer}，返回时会把标签还原，方便对照。
    """
    efforts = [e for e, a in answers.items() if a.strip()]
    if len(efforts) < 2:
        return {"skipped": "可比较的答案不足两份"}

    rng = random.Random(seed)
    order = efforts[:]
    rng.shuffle(order)
    labels = {e: chr(ord("A") + i) for i, e in enumerate(order)}

    user = f"【问题】\n{problem}\n\n"
    for e in order:
        user += f"【答案 {labels[e]}】\n{answers[e]}\n\n"
    user += "请判断哪一份更好，并指出具体依据。"

    r = llm_fn([{"role": "system", "content": BLIND_SYSTEM},
                {"role": "user", "content": user}], temperature=0.2)
    if not r.ok:
        return {"error": r.error, "order": order}

    parsed = _parse_json(r.content)
    winner_label = parsed.get("winner")
    winner_effort = next((e for e, lab in labels.items() if lab == winner_label), None)
    return {
        "order": order,               # 打乱后的顺序，证明确实盲了
        "labels": labels,
        "winner_effort": winner_effort,
        "reason": parsed.get("reason", ""),
        "detail": parsed,
        "tokens": (r.prompt_tokens or 0) + (r.completion_tokens or 0),
    }


def run_eval(*, tasks: list[str] | None = None, efforts: list[str] | None = None,
             do_blind: bool = True, verbose: bool = True, llm_fn=chat,
             on_effort=None, save_dir: str | Path | None = None) -> dict:
    """跑完整对照评估。

    on_effort: 可选回调 on_effort(problem, effort, task_id)，每档开始前调用，
               方便外部做进度展示或状态切换。
    save_dir: 可选结果保存目录；默认真实评估写 outputs/。
              测试用假模型时必须传临时目录，避免把合成数据混入真实评估产物。
    """
    tasks = tasks or TASKS
    efforts = efforts or ["direct", "low", "high"]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")

    records = []
    for ti, problem in enumerate(tasks):
        if verbose:
            print(f"\n{'=' * 60}\n任务 {ti + 1}/{len(tasks)}：{problem}\n{'=' * 60}", flush=True)

        per_task = {"problem": problem, "runs": {}}
        answers = {}

        for effort in efforts:
            tid = f"eval{stamp}-t{ti}-{effort}"
            if on_effort:
                on_effort(problem, effort, tid)
            started = time.perf_counter()
            ws = run_research(problem, effort=effort, task_id=tid, resume=False,
                              verbose=verbose, llm_fn=llm_fn)
            wall = time.perf_counter() - started

            best = ws.best()
            per_task["runs"][effort] = {
                "task_id": tid,
                "score": best.score if best else 0.0,
                "versions": len(ws.versions),
                "tokens": ws.tokens_used,
                "elapsed_s": round(wall, 1),
                "stop_reason": ws.stop_reason,
                "issues": best.review.get("issues", []) if best else [],
                "verdict": best.review.get("verdict", "") if best else "",
            }
            if best:
                answers[effort] = best.answer
            if verbose:
                print(f"  → {effort}: {per_task['runs'][effort]['score']} 分, "
                      f"{len(ws.versions)} 版, {ws.tokens_used} token, {wall:.1f}s", flush=True)

        # 改进 / 退步判定
        if "direct" in per_task["runs"]:
            base = per_task["runs"]["direct"]["score"]
            for effort, run in per_task["runs"].items():
                if effort == "direct":
                    continue
                delta = round(run["score"] - base, 2)
                run["delta_vs_direct"] = delta
                run["trend"] = "改进" if delta > 0 else ("退步" if delta < 0 else "无变化")

        if do_blind and len(answers) >= 2:
            if verbose:
                print("  [盲评] 打乱顺序后让模型比较……", flush=True)
            per_task["blind"] = blind_compare(problem, answers, seed=ti, llm_fn=llm_fn)
            if verbose and per_task["blind"].get("winner_effort"):
                print(f"  [盲评] 胜者：{per_task['blind']['winner_effort']}", flush=True)

        records.append(per_task)

    summary = _summarize(records, efforts)
    result = {"created_at": datetime.now().isoformat(timespec="seconds"),
              "efforts": efforts, "rubric": [f"{n}：{d}" for n, d in RUBRIC],
              "records": records, "summary": summary}

    out_dir = Path(save_dir) if save_dir is not None else EVAL_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"lab2-eval-{stamp}.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    result["saved_to"] = str(out)
    if verbose:
        print(f"\n结果已保存：{out}")
    return result


def _summarize(records: list[dict], efforts: list[str]) -> dict:
    agg = {e: {"score": 0.0, "tokens": 0, "elapsed": 0.0, "versions": 0, "n": 0}
           for e in efforts}
    improved = regressed = same = 0
    for rec in records:
        for e, run in rec["runs"].items():
            if e not in agg:
                continue
            agg[e]["score"] += run["score"]
            agg[e]["tokens"] += run["tokens"]
            agg[e]["elapsed"] += run["elapsed_s"]
            agg[e]["versions"] += run["versions"]
            agg[e]["n"] += 1
            if e != "direct":
                t = run.get("trend")
                if t == "改进":
                    improved += 1
                elif t == "退步":
                    regressed += 1
                else:
                    same += 1

    for e in agg:
        n = agg[e]["n"] or 1
        agg[e]["score"] = round(agg[e]["score"] / n, 2)
        agg[e]["elapsed"] = round(agg[e]["elapsed"] / n, 1)
        agg[e]["versions"] = round(agg[e]["versions"] / n, 1)

    blind_wins = {}
    for rec in records:
        b = rec.get("blind") or {}
        w = b.get("winner_effort")
        if w:
            blind_wins[w] = blind_wins.get(w, 0) + 1

    return {"per_effort": agg, "improved": improved, "regressed": regressed,
            "unchanged": same, "blind_wins": blind_wins}


def render(result: dict) -> str:
    lines = ["=" * 72, "Lab2 评估对照：direct / low / high", "=" * 72, ""]
    lines.append("评价标准（评估前定死）：")
    for r in result["rubric"]:
        lines.append(f"  - {r}")
    lines.append("")

    for i, rec in enumerate(result["records"], 1):
        lines.append(f"任务 {i}：{rec['problem']}")
        lines.append(f"  {'档位':<8}{'分数':>6}{'版本':>6}{'token':>9}{'耗时':>8}   趋势")
        for e, run in rec["runs"].items():
            trend = run.get("trend", "基准")
            delta = run.get("delta_vs_direct")
            d = f"({delta:+})" if delta is not None else ""
            lines.append(f"  {e:<8}{run['score']:>6}{run['versions']:>6}"
                         f"{run['tokens']:>9}{run['elapsed_s']:>7}s   {trend}{d}")
        b = rec.get("blind")
        if b and b.get("winner_effort"):
            lines.append(f"  盲评：顺序 {b['order']} → 胜者 {b['winner_effort']}")
            lines.append(f"        依据：{b.get('reason', '')[:110]}")
        lines.append("")

    s = result["summary"]
    lines.append("汇总（各档平均）：")
    lines.append(f"  {'档位':<8}{'分数':>6}{'版本':>6}{'token':>9}{'耗时':>8}")
    for e, a in s["per_effort"].items():
        lines.append(f"  {e:<8}{a['score']:>6}{a['versions']:>6}{a['tokens']:>9}{a['elapsed']:>7}s")
    lines.append("")
    lines.append(f"改进 {s['improved']} 例，退步 {s['regressed']} 例，无变化 {s['unchanged']} 例")
    if s["blind_wins"]:
        lines.append(f"盲评胜场：{s['blind_wins']}")
    if s["regressed"]:
        lines.append("")
        lines.append("⚠️ 有退步案例——多花 token 反而更差。这正是官方提醒的")
        lines.append("   「多轮框架可能更贵却更差」，必须如实记录，不能只挑好的报。")
    return "\n".join(lines)


if __name__ == "__main__":
    n_tasks = None
    efforts = None
    for a in sys.argv[1:]:
        if a.startswith("--tasks"):
            n_tasks = int(sys.argv[sys.argv.index(a) + 1])
        if a.startswith("--efforts="):
            efforts = a.split("=", 1)[1].split(",")
    tasks = TASKS[:n_tasks] if n_tasks else TASKS
    res = run_eval(tasks=tasks, efforts=efforts, do_blind="--no-blind" not in sys.argv)
    print()
    print(render(res))
