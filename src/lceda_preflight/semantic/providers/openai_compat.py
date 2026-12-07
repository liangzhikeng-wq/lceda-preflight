"""OpenAI-compatible HTTP 适配器（覆盖本机离线 Qwen / Ollama / 第三方 API Key 复现）。"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from .base import Provider, RawResult

DEFAULT_LOCAL_BASE = "http://127.0.0.1:18090/v1"
_LOOPBACK_HOSTS = frozenset(("127.0.0.1", "localhost", "::1"))


def _is_loopback(url):
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        return host in _LOOPBACK_HOSTS
    except ValueError:
        return False


class OpenAICompatProvider(Provider):
    """通用 OpenAI-compatible `/chat/completions` 适配器。"""

    def __init__(self, model, base_url=None, api_key=None, local=False, offline_guard=False):
        super().__init__(model)
        self.is_local = bool(local)
        self.offline_guard = bool(offline_guard)
        if self.is_local:
            self.name = "local"
            self.family = "alibaba"
            raw_base = base_url or os.environ.get("PREFLIGHT_LOCAL_BASE_URL") or os.environ.get("LOCAL_LLM_BASE_URL") or DEFAULT_LOCAL_BASE
            raw_base = raw_base.rstrip("/")
            if not raw_base.endswith("/v1"):
                raw_base = raw_base + "/v1"
            self.base_url = raw_base
            self.api_key = ""
        else:
            self.name = "openai_compat"
            self.family = "generic"
            raw_base = (base_url or os.environ.get("PREFLIGHT_OPENAI_BASE_URL") or "").rstrip("/")
            self.base_url = raw_base
            self.api_key = api_key if api_key is not None else os.environ.get("PREFLIGHT_OPENAI_API_KEY", "")

    def available(self):
        if not self.base_url:
            return False, "未配置 PREFLIGHT_OPENAI_BASE_URL"
        if (self.is_local or self.offline_guard) and not _is_loopback(self.base_url):
            return False, "离线/本地模式禁止访问非回环地址: %s" % self.base_url
        if not self.is_local and not self.api_key:
            return False, "未配置 PREFLIGHT_OPENAI_API_KEY"
        if self.is_local:
            req = urllib.request.Request(self.base_url + "/models", method="GET")
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open(req, timeout=3) as resp:
                    if resp.status == 200:
                        return True, self.base_url
            except (OSError, urllib.error.URLError) as exc:
                return False, "本地模型端点不可达 (%s): %s" % (self.base_url, exc)
        return True, self.base_url

    def cli_version(self):
        return "http-openai-compat"

    def complete(self, prompt, timeout=90):
        t0 = time.monotonic()
        if (self.is_local or self.offline_guard) and not _is_loopback(self.base_url):
            return RawResult(text="", rc=2, latency_s=0.0, model_reported=self.model or "unknown",
                             error="offline loopback guard rejected %s" % self.base_url)
        body = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "max_tokens": 2048,
        }
        if self.is_local:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        data = json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        req = urllib.request.Request(self.base_url + "/chat/completions", data=data, headers=headers, method="POST")
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if (self.is_local or self.offline_guard) else urllib.request.build_opener()
            with opener.open(req, timeout=timeout) as resp:
                raw = json.loads(resp.read().decode("utf-8", errors="replace"))
            choices = raw.get("choices") or []
            msg = (choices[0].get("message") or {}) if choices else {}
            content = msg.get("content") or ""
            reported = raw.get("model") or self.model or "local"
            return RawResult(text=content, rc=0, latency_s=round(time.monotonic() - t0, 3),
                             model_reported=str(reported))
        except (OSError, urllib.error.URLError, ValueError, KeyError, IndexError) as exc:
            return RawResult(text="", rc=1, latency_s=round(time.monotonic() - t0, 3),
                             model_reported=self.model or "unknown", error=str(exc)[:300])
