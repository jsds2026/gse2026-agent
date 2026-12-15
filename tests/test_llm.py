"""模型调用冒烟测试：成功/失败都返回结构化结果。"""
import sys
sys.path.insert(0, "src")
from llm import chat, LLMResult

print("=== 测试 1：正常调用 ===")
r = chat([{"role": "user", "content": "只回复两个字：收到"}])
print(f"ok={r.ok} elapsed={r.elapsed_ms}ms tokens={r.prompt_tokens}+{r.completion_tokens}")
print(f"content={r.content[:100]!r}")
if not r.ok:
    print(f"error={r.error}")

print("=== 测试 2：错误输入（空消息）===")
r2 = chat([])
print(f"ok={r2.ok} error={r2.error[:120]!r}")

print("=== 测试 3：返回值类型 ===")
assert isinstance(r, LLMResult)
print("PASS: 所有调用均返回结构化 LLMResult")
