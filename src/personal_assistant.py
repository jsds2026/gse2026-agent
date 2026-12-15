"""带出处的个人助手问答：检索个人数据库 -> 组装prompt -> 调模型 -> 附原文出处。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from llm import chat
from personal_db import search, format_sources, build_index, is_stale

SYSTEM_PROMPT = """你是个人资料助手。严格按以下规则回答：
1. 只能根据下面提供的【个人资料原文】回答，不要编造原文里没有的信息。
2. 每个事实后标注出处，格式：（来源：文件名 第X-Y行）。
3. 如果资料里没有答案，直接说"个人资料中没有找到相关信息"，不要猜测。
4. 回答简洁，用中文。

【个人资料原文】
{context}
"""


def ask(question: str, top_k: int = 5):
    """问一个问题，返回 (回答, 命中的原文块, 耗时ms, token统计)。"""
    if is_stale():
        build_index()
    hits = search(question, top_k=top_k, auto_index=False)
    if not hits:
        return "个人资料中没有找到相关信息。", [], 0, (0, 0)

    context = format_sources(hits)
    result = chat([
        {"role": "system", "content": SYSTEM_PROMPT.format(context=context)},
        {"role": "user", "content": question},
    ])
    if not result.ok:
        return f"调用失败：{result.error}", hits, result.elapsed_ms, (0, 0)
    return result.content, hits, result.elapsed_ms, (result.prompt_tokens, result.completion_tokens)


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "我的学号是多少？"
    print(f"问题：{q}\n")
    answer, hits, ms, tokens = ask(q)
    print(f"回答：{answer}\n")
    print(f"命中 {len(hits)} 处原文：")
    for c in hits:
        print(f"  - {c['file']} 第{c['start_line']}-{c['end_line']}行（{c['heading']}）")
    print(f"\n[耗时 {ms}ms, tokens {tokens[0]}+{tokens[1]}]")
