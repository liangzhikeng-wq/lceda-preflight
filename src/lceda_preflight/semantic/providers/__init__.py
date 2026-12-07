"""模型适配器注册与解析（auto 探测、离线回环隔离、mock 路由）。"""
from .cli_providers import ClaudeProvider, CodexProvider, GeminiProvider, GrokProvider
from .mock import MockBadProvider, MockFabProvider, MockGoodProvider
from .openai_compat import OpenAICompatProvider


def resolve_provider(spec, offline=False):
    """解析 --model 字符串 → Provider 实例。离线模式拒绝非本地云端通道。"""
    s = (spec or "auto").strip()
    low = s.lower()

    if low == "mock-bad":
        return MockBadProvider()
    if low == "mock-fab":
        return MockFabProvider()
    if low == "mock-good":
        return MockGoodProvider()

    if low in ("local", "local-qwen", "local:fast"):
        return OpenAICompatProvider(model="fast", local=True, offline_guard=offline)
    if low == "local:brain":
        return OpenAICompatProvider(model="brain", local=True, offline_guard=offline)
    if low.startswith("local:"):
        return OpenAICompatProvider(model=s.split(":", 1)[1], local=True, offline_guard=offline)

    if low == "auto":
        order = [OpenAICompatProvider(model="fast", local=True, offline_guard=True)] if offline else [
            ClaudeProvider(),
            GeminiProvider(),
            GrokProvider(),
            OpenAICompatProvider(model="fast", local=True, offline_guard=False),
            CodexProvider(),
        ]
        for prov in order:
            ok, _why = prov.available()
            if ok:
                return prov
        return None

    if offline:
        raise ValueError("离线模式（--offline）只允许使用 local / local-qwen / mock-* 模型，拒绝 %r" % (spec,))

    if ":" in s:
        head, model = s.split(":", 1)
    else:
        head, model = s, None
    h = head.lower()
    if h == "claude":
        return ClaudeProvider(model=model)
    if h == "codex":
        return CodexProvider(model=model)
    if h in ("gemini", "agy"):
        return GeminiProvider(model=model)
    if h == "grok":
        return GrokProvider(model=model)
    if h in ("openai_compat", "openai"):
        return OpenAICompatProvider(model=model or "gpt-4o-mini", local=False, offline_guard=False)

    raise ValueError("未知模型规格 %r（可用：claude / gemini / grok / codex / local-qwen / local:brain / openai_compat:<model> / auto / mock-bad / mock-fab / mock-good）" % (spec,))
