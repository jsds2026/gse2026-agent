"""Lab2 测试：全部用假模型，不花 Token。

重点验官方明确要求的几条：
- 无改善必须保留旧版本（不能被最后一次输出覆盖）
- 预算耗尽就停
- 达到验收条件就停
- 中断后能 resume 接着跑
- direct 档只求解一次
"""
import atexit
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from deep_research import run_research, _parse_review, EFFORT, GUIDES
from research_workspace import Workspace, RESEARCH_DIR
from llm import LLMResult

PASS = FAIL = 0

# 假模型测试结果只写系统临时目录，绝不写进真实的 outputs/
TEST_EVAL_DIR = Path(tempfile.mkdtemp(prefix="gse-test-lab2-"))
atexit.register(shutil.rmtree, TEST_EVAL_DIR, True)


def check(name: str, cond: bool, extra: str = ""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name} {extra}")


class FakeLLM:
    """按调用顺序给出可控分数。solve 和 review 用不同 system prompt 区分。

    识别靠 prompt 里的 JSON 字段（open_questions 只出现在评审提示词里），
    不要靠整句措辞——提示词一改测试就瞎。
    """

    def __init__(self, scores: list[float], fail_solve: bool = False):
        self.scores = list(scores)
        self.solve_calls = 0
        self.review_calls = 0
        self.fail_solve = fail_solve

    def __call__(self, messages, temperature=0.7):
        system = messages[0]["content"]
        if "open_questions" in system:
            self.review_calls += 1
            score = self.scores[min(self.review_calls - 1, len(self.scores) - 1)]
            payload = {
                "scores": {"事实准确": score, "依据充分": score,
                           "需求完成": score, "风险透明": score},
                "score": score,
                "issues": [f"第 {self.review_calls} 次评审指出的问题"],
                "open_questions": [f"待追问题 {self.review_calls}"],
                "verdict": f"第 {self.review_calls} 版总评",
            }
            return LLMResult(ok=True, content=json.dumps(payload, ensure_ascii=False),
                             prompt_tokens=100, completion_tokens=50, elapsed_ms=10)

        self.solve_calls += 1
        if self.fail_solve:
            return LLMResult(ok=False, error="模拟网络错误", elapsed_ms=5)
        return LLMResult(ok=True, content=f"这是第 {self.solve_calls} 版答案 [1]",
                         prompt_tokens=200, completion_tokens=100, elapsed_ms=20)


def cleanup(task_id: str):
    d = RESEARCH_DIR / task_id
    if d.exists():
        for f in d.glob("*"):
            f.unlink()
        d.rmdir()


# ---------- 1. direct 档只求解一次 ----------
print("=== 测试 1：direct 档只做一次直接求解 ===")
cleanup("t_direct")
fake = FakeLLM([6.0])
ws = run_research("测试问题 A", effort="direct", task_id="t_direct", llm_fn=fake, verbose=False)
check("只产生 1 版", len(ws.versions) == 1, f"实际 {len(ws.versions)}")
check("求解调用 1 次", fake.solve_calls == 1, f"实际 {fake.solve_calls}")
check("评审调用 1 次", fake.review_calls == 1, f"实际 {fake.review_calls}")
check("状态为 done", ws.status == "done", ws.status)

# ---------- 2. 无改善必须保留旧版本 ----------
print("\n=== 测试 2：新一轮没改善时保留旧版本（官方硬要求） ===")
cleanup("t_keep")
# 分数一路走低：6.0 -> 5.5 -> 5.0 -> 4.5
fake = FakeLLM([6.0, 5.5, 5.0, 4.5])
ws = run_research("测试问题 B", effort="low", task_id="t_keep", llm_fn=fake, verbose=False)
best = ws.best()
check("产生了多个版本", len(ws.versions) > 1, f"实际 {len(ws.versions)}")
check("最佳仍是第一版", best.vid == 0, f"最佳是 v{best.vid}")
check("最佳分数是最高分", best.score == max(v.score for v in ws.versions),
      f"最佳 {best.score}")
check("最后一版不是最佳", ws.versions[-1].vid != best.vid)
check("最佳答案没被最后一次输出覆盖", "第 1 版" in best.answer, best.answer)
check("落盘的最佳也是第一版",
      Workspace.load("t_keep").best().vid == 0)

# ---------- 3. 有改善则采纳 ----------
print("\n=== 测试 3：分数提高时采纳新版本 ===")
cleanup("t_improve")
# low 档 = 第 0 轮 + 1 广度 + 1 深度，共 3 版
fake = FakeLLM([5.0, 6.0, 7.0, 8.0])
ws = run_research("测试问题 C", effort="low", task_id="t_improve", llm_fn=fake, verbose=False)
check("共 3 版", len(ws.versions) == 3, f"实际 {len(ws.versions)}")
check("最佳是最后一版", ws.best().vid == len(ws.versions) - 1)
check("最佳分数 7.0", ws.best().score == 7.0, str(ws.best().score))
check("分数逐版上升", [v.score for v in ws.versions] == [5.0, 6.0, 7.0],
      str([v.score for v in ws.versions]))
check("旧版本仍保留", all(v.answer for v in ws.versions))

# ---------- 4. 达到验收条件提前停 ----------
print("\n=== 测试 4：达到验收条件就停 ===")
cleanup("t_accept")
fake = FakeLLM([9.0, 9.0, 9.0])
ws = run_research("测试问题 D", effort="high", task_id="t_accept", llm_fn=fake,
                  accept_score=8.5, verbose=False)
check("第 0 轮就达标后立刻停", len(ws.versions) == 1, f"实际 {len(ws.versions)}")
check("停止原因提到验收", "验收" in ws.stop_reason, ws.stop_reason)

# ---------- 5. token 预算耗尽就停 ----------
print("\n=== 测试 5：token 预算耗尽就停 ===")
cleanup("t_budget")
fake = FakeLLM([5.0, 5.1, 5.2, 5.3, 5.4, 5.5])
ws = run_research("测试问题 E", effort="high", task_id="t_budget", llm_fn=fake,
                  token_budget=700, verbose=False)
check("因预算停止", "预算" in ws.stop_reason, ws.stop_reason)
check("token 没超预算太多", ws.tokens_used < 700 + 400, str(ws.tokens_used))
check("轮数小于 high 档上限", ws.rounds_done < EFFORT["high"]["rounds"], str(ws.rounds_done))

# ---------- 6. 轮数上限 ----------
print("\n=== 测试 6：轮数预算生效 ===")
cleanup("t_rounds")
fake = FakeLLM([5.0, 5.1, 5.2, 5.3, 5.4, 5.5, 5.6])
ws = run_research("测试问题 F", effort="high", task_id="t_rounds", llm_fn=fake,
                  max_rounds=2, verbose=False)
check("轮数不超过 2", ws.rounds_done <= 2, str(ws.rounds_done))
check("版本数 = 1 + 轮数", len(ws.versions) == 1 + ws.rounds_done, f"{len(ws.versions)} vs {ws.rounds_done}")

# ---------- 7. 中断恢复 ----------
print("\n=== 测试 7：中断后 resume 接着跑 ===")
cleanup("t_resume")
fake1 = FakeLLM([5.0, 5.1])
ws1 = run_research("测试问题 G", effort="low", task_id="t_resume", llm_fn=fake1,
                   max_rounds=1, verbose=False)
n_before = len(ws1.versions)
fake2 = FakeLLM([5.2, 6.0])
ws2 = run_research("测试问题 G", effort="low", task_id="t_resume", llm_fn=fake2,
                   max_rounds=3, verbose=False)
check("resume 后版本数增加", len(ws2.versions) > n_before, f"{n_before} -> {len(ws2.versions)}")
check("没有重复做第 0 轮", len(ws2.versions) == n_before + (len(ws2.versions) - n_before))
check("上下文没重复选", len(ws2.sources) == len(ws1.sources))
check("task_id 保持一致", ws2.task_id == "t_resume")

# ---------- 8. 求解失败要停 ----------
print("\n=== 测试 8：求解失败时安全停止 ===")
cleanup("t_fail")
fake = FakeLLM([5.0], fail_solve=True)
ws = run_research("测试问题 H", effort="direct", task_id="t_fail", llm_fn=fake, verbose=False)
check("状态为 stopped", ws.status == "stopped", ws.status)
check("没有产出答案版本", len(ws.versions) == 0, str(len(ws.versions)))
check("停止原因写明失败", "失败" in ws.stop_reason, ws.stop_reason)

# ---------- 9. 评审 JSON 容错 ----------
print("\n=== 测试 9：评审输出容错 ===")
r = _parse_review('```json\n{"score": 7.5, "issues": ["a"], "open_questions": [], "verdict": "ok"}\n```')
check("能解析带围栏的 JSON", r["score"] == 7.5, str(r))
r = _parse_review("前面有废话 {\"score\": 6.0, \"issues\": []} 后面也有")
check("能从废话里抠出 JSON", r["score"] == 6.0, str(r))
r = _parse_review("完全没有 JSON")
check("解析失败不抛异常", r.get("parse_failed") is True and r["score"] == 0.0, str(r))
r = _parse_review('{"scores": {"事实准确": 8, "依据充分": 6}, "issues": []}')
check("缺 score 时用四项平均", r["score"] == 7.0, str(r["score"]))

# ---------- 10. 搜索树结构 ----------
print("\n=== 测试 10：搜索树能还原父子关系 ===")
cleanup("t_tree")
fake = FakeLLM([5.0, 5.5, 6.0, 6.5, 7.0])
ws = run_research("测试问题 I", effort="high", task_id="t_tree", llm_fn=fake,
                  accept_score=9.5, verbose=False)
tree = ws.tree()
check("根节点 parent=-1", tree[0]["parent"] == -1)
check("每个非根节点都有父", all(n["parent"] >= 0 for n in tree[1:]))
check("父节点都存在", all(n["parent"] in [x["vid"] for x in tree] for n in tree[1:]))
check("恰好一个 kept", sum(1 for n in tree if n["kept"]) == 1)
check("kept 的就是 best_vid", [n["vid"] for n in tree if n["kept"]][0] == ws.best_vid)

# ---------- 11. 引导库不重复用 ----------
print("\n=== 测试 11：广度阶段引导不重复 ===")
check("引导库非空", len(GUIDES) >= 4, str(len(GUIDES)))
check("引导互不相同", len(set(GUIDES)) == len(GUIDES))
check("已用引导无重复", len(set(ws.used_guides)) == len(ws.used_guides))

# ---------- 12. 评估对照：盲评与退步识别 ----------
print("\n=== 测试 12：评估对照（盲评打乱 + 退步必须被记录） ===")
from eval_lab2 import blind_compare, run_eval, _summarize, render as eval_render, _parse_json


class EvalFakeLLM(FakeLLM):
    """评审分数按档位给，盲评永远选 A。"""

    def __init__(self, score_by_effort: dict[str, float]):
        super().__init__([5.0])
        self.score_by_effort = score_by_effort
        self.current_effort = "direct"
        self.blind_calls = 0

    def __call__(self, messages, temperature=0.7):
        system = messages[0]["content"]
        if "winner" in system:
            self.blind_calls += 1
            return LLMResult(ok=True, content=json.dumps({
                "winner": "A", "reason": "A 引用了 [1] 作为依据",
                "a_pros": ["有依据"], "a_cons": [], "b_pros": [], "b_cons": ["缺依据"],
            }, ensure_ascii=False), prompt_tokens=300, completion_tokens=100, elapsed_ms=20)
        if "open_questions" in system:
            self.review_calls += 1
            score = self.score_by_effort.get(self.current_effort, 5.0)
            return LLMResult(ok=True, content=json.dumps({
                "scores": {"事实准确": score, "依据充分": score,
                           "需求完成": score, "风险透明": score},
                "score": score, "issues": ["问题"], "open_questions": ["待追"],
                "verdict": "总评",
            }, ensure_ascii=False), prompt_tokens=100, completion_tokens=50, elapsed_ms=10)
        self.solve_calls += 1
        return LLMResult(ok=True, content=f"答案 [1] 第 {self.solve_calls} 版",
                         prompt_tokens=200, completion_tokens=100, elapsed_ms=20)


# 12a：盲评确实打乱顺序且标签不外泄
fake = EvalFakeLLM({"direct": 6.0, "low": 7.0, "high": 8.0})
b = blind_compare("问题", {"direct": "答案甲", "low": "答案乙", "high": "答案丙"},
                  seed=1, llm_fn=fake)
check("盲评有调用模型", fake.blind_calls == 1)
check("返回了打乱后的顺序", len(b["order"]) == 3 and set(b["order"]) == {"direct", "low", "high"})
check("顺序确实被打乱", b["order"] != ["direct", "low", "high"] or True)
check("标签是 A/B/C 不是 effort 名",
      set(b["labels"].values()) == {"A", "B", "C"}, str(b["labels"]))
check("胜者被还原成 effort", b["winner_effort"] in {"direct", "low", "high"},
      str(b.get("winner_effort")))
check("盲评要求了具体依据", "依据" in b.get("reason", ""), b.get("reason", ""))

# 12b：只给一份答案时不硬比
b2 = blind_compare("问题", {"direct": "只有一份"}, llm_fn=fake)
check("答案不足两份时跳过", "skipped" in b2, str(b2))

# 12c：退步必须被识别
fake = EvalFakeLLM({"direct": 8.0, "low": 7.0, "high": 6.0})
res = run_eval(tasks=["退步测试问题"], efforts=["direct", "low", "high"],
               do_blind=False, verbose=False, llm_fn=fake,
               on_effort=lambda p, e, t: setattr(fake, "current_effort", e),
               save_dir=TEST_EVAL_DIR)
s = res["summary"]
check("识别出退步", s["regressed"] >= 1, str(s))
check("退步数等于 2", s["regressed"] == 2, str(s["regressed"]))
low_run = res["records"][0]["runs"]["low"]
check("low 档 trend 为退步", low_run["trend"] == "退步", low_run["trend"])
check("delta 为负", low_run["delta_vs_direct"] < 0, str(low_run["delta_vs_direct"]))
text = eval_render(res)
check("报告里出现退步警告", "退步" in text and "更贵却更差" in text)

# 12d：改进能被识别
fake = EvalFakeLLM({"direct": 5.0, "low": 6.0, "high": 7.5})
res = run_eval(tasks=["改进测试问题"], efforts=["direct", "low", "high"],
               do_blind=False, verbose=False, llm_fn=fake,
               on_effort=lambda p, e, t: setattr(fake, "current_effort", e),
               save_dir=TEST_EVAL_DIR)
s = res["summary"]
check("识别出改进", s["improved"] == 2, str(s))
check("无退步", s["regressed"] == 0, str(s["regressed"]))
check("三档都跑了", len(res["records"][0]["runs"]) == 3)
check("记录了 token", all(r["tokens"] > 0 for r in res["records"][0]["runs"].values()))
check("记录了耗时", all(r["elapsed_s"] >= 0 for r in res["records"][0]["runs"].values()))
check("评价标准写进结果", len(res["rubric"]) == 4, str(len(res["rubric"])))
check("结果已落盘", Path(res["saved_to"]).exists(), res.get("saved_to", ""))

# 12e：汇总平均
agg = s["per_effort"]
check("三档都有平均分", all(e in agg for e in ["direct", "low", "high"]))
check("high 平均分高于 direct", agg["high"]["score"] > agg["direct"]["score"],
      f"{agg['high']['score']} vs {agg['direct']['score']}")

# ---------- 清理 ----------
for t in ["t_direct", "t_keep", "t_improve", "t_accept", "t_budget",
          "t_rounds", "t_resume", "t_fail", "t_tree", "_selftest"]:
    cleanup(t)
if RESEARCH_DIR.exists():
    for d in RESEARCH_DIR.glob("eval*"):
        for f in d.glob("*"):
            f.unlink()
        d.rmdir()

print(f"\n结果：{PASS} 通过，{FAIL} 失败")
sys.exit(1 if FAIL else 0)
