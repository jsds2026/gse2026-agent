"""统一的模型调用封装：配置、消息、异常、耗时、Token 统计。"""
import os
import time
from dataclasses import dataclass, field

import httpx
from dotenv import load_dotenv

load_dotenv()

PROVIDERS = {
    "deepseek": ("https://api.deepseek.com/v1/chat/completions", "deepseek-chat"),
    "openai": ("https://api.openai.com/v1/chat/completions", "gpt-4o-mini"),
    "qwen": ("https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions", "qwen-plus"),
    "glm": ("https://open.bigmodel.cn/api/paas/v4/chat/completions", "glm-4-flash"),
    "moonshot": ("https://api.moonshot.cn/v1/chat/completions", "moonshot-v1-8k"),
}


@dataclass
class LLMResult:
    ok: bool
    content: str = ""
    error: str = ""
    elapsed_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    raw: dict = field(default_factory=dict)


def chat(messages: list[dict], *, temperature: float = 0.7, timeout: float = 60.0) -> LLMResult:
    provider = os.getenv("MODEL_PROVIDER", "deepseek").strip().lower()
    api_key = os.getenv("MODEL_API_KEY", "").strip()
    if provider not in PROVIDERS:
        return LLMResult(ok=False, error=f"未知 MODEL_PROVIDER: {provider}")
    if not api_key or api_key.startswith("sk-your-key"):
        return LLMResult(ok=False, error="未配置 MODEL_API_KEY，请复制 .env.example 为 .env 并填入密钥")

    default_url, default_model = PROVIDERS[provider]
    url = os.getenv("MODEL_BASE_URL", "").strip() or default_url
    model = os.getenv("MODEL_NAME", "").strip() or default_model

    started = time.perf_counter()
    try:
        resp = httpx.post(
            url,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"model": model, "messages": messages, "temperature": temperature},
            timeout=timeout,
        )
        elapsed = int((time.perf_counter() - started) * 1000)
        if resp.status_code != 200:
            return LLMResult(ok=False, error=f"HTTP {resp.status_code}: {resp.text[:300]}", elapsed_ms=elapsed)
        data = resp.json()
        usage = data.get("usage", {})
        return LLMResult(
            ok=True,
            content=data["choices"][0]["message"]["content"],
            elapsed_ms=elapsed,
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
            raw=data,
        )
    except Exception as e:
        return LLMResult(ok=False, error=f"{type(e).__name__}: {e}", elapsed_ms=int((time.perf_counter()-started)*1000))
