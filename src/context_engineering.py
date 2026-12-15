"""Lab2 上下文工程：在有限预算里放入真正有用的信息，并且能解释取舍。

对齐 Lab2 官方要求：
    如何在有限的上下文中放入真正有用的信息，仍然是一个 open problem。
    需要能观察和解释 Agent 找到了什么、忽略了什么。

做法（零依赖，可读可改）：
1. 先用 Lab1 的 TF-IDF 检索出一个候选池（宁多勿漏）。
2. 再按「相关性 − 冗余度」贪心挑选：既要看这块资料有多相关，
   也要看它和已选内容重不重复。光按相关性排，很容易把同一个意思
   的三段话全塞进去，真正互补的信息反而被挤掉。
3. 每选一块、每丢一块都记下原因，最后能一句话说明白取舍依据。

为什么不上向量数据库：官方明确说"可以尝试"但未强制。TF-IDF 的行为可预测、
可解释、不花 token，对这份规模的知识库够用；真要上向量库，可以把
`_similarity` 换成 embedding 余弦，其余逻辑一行不用改。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from personal_db import search, tokenize
from research_workspace import Source, Dropped

# 冗余惩罚系数：越大越强调"别重复"，越小越强调"要相关"
DEFAULT_LAMBDA = 0.6
# 硬性去重线：和已选内容重合度超过它就直接丢，不管相关性多高。
# 只有软惩罚不够——高相关又高重复的块算下来增益仍是正的，会挤掉真正互补的低分块。
DEFAULT_MAX_REDUNDANCY = 0.8


def _similarity(a: str, b: str) -> float:
    """两段文本的重合度（Jaccard）。用来判断"是不是在说同一件事"。"""
    ta, tb = set(tokenize(a)), set(tokenize(b))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def select_context(
    query: str,
    *,
    budget_chars: int = 3000,
    pool_k: int = 12,
    min_score: float = 0.0,
    lam: float = DEFAULT_LAMBDA,
    max_redundancy: float = DEFAULT_MAX_REDUNDANCY,
) -> tuple[list[Source], list[Dropped]]:
    """在字符预算内选出最有用的资料块。

    返回 (选中的, 丢弃的)，两者都带原因，方便事后解释。
    """
    pool = search(query, top_k=pool_k)
    selected: list[Source] = []
    dropped: list[Dropped] = []
    if not pool:
        return selected, dropped

    max_score = max(c["score"] for c in pool) or 1.0
    remaining = list(pool)
    used = 0
    seen: set[str] = set()

    def cite_of(c: dict) -> str:
        return f"{c['file']} 第{c['start_line']}-{c['end_line']}行（{c['heading']}）"

    def drop(c: dict, reason: str):
        cite = cite_of(c)
        if cite in seen:
            return
        seen.add(cite)
        dropped.append(Dropped(cite=cite, score=c["score"], reason=reason))

    # 先把明显不相关的剔掉，别让它占名额
    still: list[dict] = []
    for c in remaining:
        if c["score"] < min_score:
            drop(c, f"相关性低于阈值 {min_score}")
        else:
            still.append(c)
    remaining = still

    while remaining:
        best_idx = -1
        best_gain = -1e9
        best_red = 0.0
        for i, c in enumerate(remaining):
            rel = c["score"] / max_score                      # 归一化到 0~1
            red = max((_similarity(c["text"], s.text) for s in selected), default=0.0)
            if red > max_redundancy:
                continue                                       # 硬去重：近乎重复的不要
            gain = rel - lam * red
            if gain > best_gain:
                best_gain, best_idx, best_red = gain, i, red

        if best_idx < 0:
            break
        c = remaining.pop(best_idx)
        cost = len(c["text"])

        if used + cost > budget_chars:
            drop(c, f"超出上下文预算（还需 {cost} 字，剩 {budget_chars - used} 字）")
            continue

        if not selected:
            reason = "相关性最高，作为主干资料"
        elif best_red < 0.3:
            reason = f"补充了已选内容没覆盖的信息（重合度 {best_red:.2f}）"
        else:
            reason = f"相关性高且仍有新增信息（重合度 {best_red:.2f}）"

        selected.append(Source(
            file=c["file"], heading=c["heading"],
            start_line=c["start_line"], end_line=c["end_line"],
            text=c["text"], score=c["score"], reason=reason,
        ))
        seen.add(cite_of(c))
        used += cost

    # 剩下的要么超预算、要么近乎重复、要么被更优的挤掉
    for c in remaining:
        red = max((_similarity(c["text"], s.text) for s in selected), default=0.0)
        if red > max_redundancy:
            drop(c, f"与已选内容近乎重复（重合度 {red:.2f}）")
        else:
            drop(c, "预算已被更相关或更互补的资料占满")

    return selected, dropped


def format_context(sources: list[Source]) -> str:
    """把选中的资料拼成带编号和出处的上下文，供模型引用。"""
    if not sources:
        return "（无可用资料）"
    parts = []
    for i, s in enumerate(sources, 1):
        parts.append(f"[{i}] {s.cite()}\n{s.text}")
    return "\n\n".join(parts)


def explain(sources: list[Source], dropped: list[Dropped], budget_chars: int) -> str:
    """人话版解释：Agent 找到了什么、忽略了什么、为什么。"""
    used = sum(len(s.text) for s in sources)
    lines = [
        f"上下文预算 {budget_chars} 字，实际用了 {used} 字（{used / budget_chars * 100:.0f}%）",
        f"选入 {len(sources)} 块，丢弃 {len(dropped)} 块",
        "",
        "【找到了什么】",
    ]
    for s in sources:
        lines.append(f"  ✓ [{s.score}] {s.cite()}")
        lines.append(f"      原因：{s.reason}")
    if dropped:
        lines.append("")
        lines.append("【忽略了什么】")
        for d in dropped:
            lines.append(f"  ✗ [{d.score}] {d.cite}")
            lines.append(f"      原因：{d.reason}")
    else:
        lines.append("")
        lines.append("【忽略了什么】无——候选池里的资料都进了上下文")
    return "\n".join(lines)


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "奖学金申请需要准备哪些材料"
    sel, drp = select_context(q)
    print(explain(sel, drp, 3000))
