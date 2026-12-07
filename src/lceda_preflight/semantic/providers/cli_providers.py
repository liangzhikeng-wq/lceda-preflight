"""四家零现金订阅 CLI 适配器：Anthropic Claude / OpenAI Codex / Google Gemini (agy) / xAI Grok。"""
import os
import shutil
import subprocess
import tempfile
import time

from .base import Provider, RawResult, clean_cli_env, run_cli_in_empty_dir


def _probe_version(binary, flag="--version"):
    if not binary or not (os.path.isfile(binary) or shutil.which(binary)):
        return None
    try:
        r = subprocess.run([binary, flag], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
        line = ((r.stdout or "") + "\n" + (r.stderr or "")).strip().splitlines()
        return line[0][:80] if line else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


class ClaudeProvider(Provider):
    name = "claude"
    family = "anthropic"

    def __init__(self, model=None, binary=None):
        super().__init__(model or "sonnet")
        self.binary = binary or shutil.which("claude") or "/opt/homebrew/bin/claude"

    def available(self):
        if os.path.isfile(self.binary) or shutil.which(self.binary):
            return True, self.binary
        return False, "claude CLI 未安装"

    def cli_version(self):
        return _probe_version(self.binary) or "unknown"

    def complete(self, prompt, timeout=90):
        t0 = time.monotonic()
        cmd = [
            self.binary, "-p",
            "--model", self.model,
            "--effort", "low",
            "--tools", "",
            "--strict-mcp-config",
            "--mcp-config", '{"mcpServers":{}}',
            "--output-format", "text",
            prompt,
        ]
        try:
            rc, out, err = run_cli_in_empty_dir(cmd, timeout=timeout)
            return RawResult(text=out, rc=rc, latency_s=round(time.monotonic() - t0, 3),
                             model_reported=self.model, error="" if rc == 0 else err[:300])
        except subprocess.TimeoutExpired:
            return RawResult(text="", rc=124, latency_s=round(time.monotonic() - t0, 3),
                             model_reported=self.model, error="timeout")
        except (OSError, subprocess.SubprocessError) as exc:
            return RawResult(text="", rc=127, latency_s=round(time.monotonic() - t0, 3),
                             model_reported=self.model, error=str(exc)[:300])


class CodexProvider(Provider):
    name = "codex"
    family = "openai"

    def __init__(self, model=None, binary=None):
        super().__init__(model)
        self.binary = binary or shutil.which("codex") or "/opt/homebrew/bin/codex"

    def available(self):
        if os.path.isfile(self.binary) or shutil.which(self.binary):
            return True, self.binary
        return False, "codex CLI 未安装"

    def cli_version(self):
        return _probe_version(self.binary) or "unknown"

    def complete(self, prompt, timeout=90):
        t0 = time.monotonic()
        tmp_out = tempfile.NamedTemporaryFile(prefix="preflight_codex_", suffix=".txt", delete=False)
        tmp_out.close()
        os.chmod(tmp_out.name, 0o600)
        cmd = [
            self.binary, "exec", "-s", "read-only",
            "--skip-git-repo-check",
            "-c", "mcp_servers={}",
            "-o", tmp_out.name,
        ]
        if self.model:
            cmd += ["-m", self.model]
        cmd.append(prompt)
        try:
            rc, out, err = run_cli_in_empty_dir(cmd, timeout=timeout)
            text = ""
            if os.path.isfile(tmp_out.name):
                text = open(tmp_out.name, encoding="utf-8", errors="replace").read()
            if not text.strip():
                text = out
            return RawResult(text=text, rc=rc, latency_s=round(time.monotonic() - t0, 3),
                             model_reported=self.model or "cli-default", error="" if rc == 0 else err[:300])
        except subprocess.TimeoutExpired:
            return RawResult(text="", rc=124, latency_s=round(time.monotonic() - t0, 3),
                             model_reported=self.model or "cli-default", error="timeout")
        except (OSError, subprocess.SubprocessError) as exc:
            return RawResult(text="", rc=127, latency_s=round(time.monotonic() - t0, 3),
                             model_reported=self.model or "cli-default", error=str(exc)[:300])
        finally:
            if os.path.exists(tmp_out.name):
                os.unlink(tmp_out.name)


class GeminiProvider(Provider):
    """Google Gemini via Antigravity CLI (`agy`)."""
    name = "gemini"
    family = "google"

    def __init__(self, model=None, binary=None):
        super().__init__(model)
        self.binary = binary or shutil.which("agy") or os.path.expanduser("~/.local/bin/agy")

    def available(self):
        if os.path.isfile(self.binary) or shutil.which(self.binary):
            return True, self.binary
        return False, "agy CLI 未安装"

    def cli_version(self):
        return _probe_version(self.binary, "--version") or "unknown"

    def complete(self, prompt, timeout=90):
        t0 = time.monotonic()
        cmd = [self.binary, "--disable-slash-commands", "--output-format", "text"]
        if self.model:
            cmd += ["--model", self.model]
        cmd += ["-p", prompt]
        try:
            rc, out, err = run_cli_in_empty_dir(cmd, timeout=timeout)
            return RawResult(text=out, rc=rc, latency_s=round(time.monotonic() - t0, 3),
                             model_reported=self.model or "cli-default", error="" if rc == 0 else err[:300])
        except subprocess.TimeoutExpired:
            return RawResult(text="", rc=124, latency_s=round(time.monotonic() - t0, 3),
                             model_reported=self.model or "cli-default", error="timeout")
        except (OSError, subprocess.SubprocessError) as exc:
            return RawResult(text="", rc=127, latency_s=round(time.monotonic() - t0, 3),
                             model_reported=self.model or "cli-default", error=str(exc)[:300])


class GrokProvider(Provider):
    name = "grok"
    family = "xai"

    def __init__(self, model=None, binary=None):
        super().__init__(model)
        self.binary = binary or shutil.which("grok") or os.path.expanduser("~/.grok/bin/grok")

    def available(self):
        if os.path.isfile(self.binary) or shutil.which(self.binary):
            return True, self.binary
        return False, "grok CLI 未安装"

    def cli_version(self):
        return _probe_version(self.binary, "--version") or "unknown"

    def complete(self, prompt, timeout=90):
        t0 = time.monotonic()
        fd, pf = tempfile.mkstemp(prefix="preflight_grok_", suffix=".txt")
        try:
            os.chmod(pf, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(prompt)
            cmd = [
                self.binary,
                "--prompt-file", pf,
                "--disable-web-search",
                "--no-plan",
                "--no-subagents",
                "--max-turns", "1",
                "--tools", "",
                "--reasoning-effort", "low",
                "--verbatim",
            ]
            if self.model:
                cmd += ["--model", self.model]
            rc, out, err = run_cli_in_empty_dir(cmd, timeout=timeout, env=clean_cli_env())
            return RawResult(text=out, rc=rc, latency_s=round(time.monotonic() - t0, 3),
                             model_reported=self.model or "cli-default", error="" if rc == 0 else err[:300])
        except subprocess.TimeoutExpired:
            return RawResult(text="", rc=124, latency_s=round(time.monotonic() - t0, 3),
                             model_reported=self.model or "cli-default", error="timeout")
        except (OSError, subprocess.SubprocessError) as exc:
            return RawResult(text="", rc=127, latency_s=round(time.monotonic() - t0, 3),
                             model_reported=self.model or "cli-default", error=str(exc)[:300])
        finally:
            if os.path.exists(pf):
                os.unlink(pf)
