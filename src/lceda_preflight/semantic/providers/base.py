"""多厂商模型适配器基类与安全子进程环境（剥离按量 API Key，防订阅 CLI 误切付费）。"""
from dataclasses import dataclass
import os
import shutil
import subprocess
import tempfile

_STRIP_API_KEYS = (
    "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
    "OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_ORG_ID", "CODEX_API_KEY",
    "GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GEMINI_BASE_URL",
    "XAI_API_KEY", "GROK_API_KEY", "XAI_BASE_URL",
)


def clean_cli_env():
    """返回剥离按量 API Key 后的环境变量副本，确保订阅 CLI 零现金运行。"""
    env = os.environ.copy()
    for k in _STRIP_API_KEYS:
        env.pop(k, None)
    return env


@dataclass
class RawResult:
    text: str
    rc: int
    latency_s: float
    model_reported: str = "cli-default"
    error: str = ""


class Provider:
    name = "base"
    family = "generic"
    is_local = False

    def __init__(self, model=None):
        self.model = model

    def available(self):
        return False, "not implemented"

    def cli_version(self):
        return "unknown"

    def complete(self, prompt, timeout=90):
        raise NotImplementedError


def run_cli_in_empty_dir(cmd, timeout=90, env=None):
    """在空临时目录运行只读 CLI，关闭 stdin，返回 (rc, stdout, stderr)。"""
    tmp = tempfile.mkdtemp(prefix="preflight_cli_")
    try:
        proc = subprocess.run(
            cmd,
            cwd=tmp,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env if env is not None else clean_cli_env(),
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
