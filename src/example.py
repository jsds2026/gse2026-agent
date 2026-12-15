"""最小调用示例：python src/example.py"""
import sys
sys.path.insert(0, "src")
from llm import chat

r = chat([
    {"role": "system", "content": "你是一个简洁的助手。"},
    {"role": "user", "content": "用一句话解释什么是 Agent。"},
])
if r.ok:
    print(r.content)
    print(f"\n[耗时 {r.elapsed_ms}ms, tokens {r.prompt_tokens}+{r.completion_tokens}]")
else:
    print(f"调用失败：{r.error}")
