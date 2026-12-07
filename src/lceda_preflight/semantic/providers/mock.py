"""离线可复现测试用 Mock 适配器：mock-bad（TC-07）、mock-fab（防幻觉）、mock-good（离线 CI）。"""
import json
import os

from .base import Provider, RawResult


class MockBadProvider(Provider):
    """TC-07 故障注入假模型：第 1 次非法 JSON → 第 2 次缺字段 → 第 3 次模拟超时/失败。"""
    name = "mock-bad"
    family = "mock"
    is_local = True

    def __init__(self, model=None):
        super().__init__("mock-bad")
        self._calls = 0

    def available(self):
        return True, "mock-bad"

    def cli_version(self):
        return "mock-1.0"

    def complete(self, prompt, timeout=90):
        self._calls += 1
        if self._calls == 1:
            return RawResult(text="<<<JSON {not valid json JSON>>>", rc=0, latency_s=0.001, model_reported="mock-bad")
        if self._calls == 2:
            return RawResult(text='<<<JSON {"summary":"missing findings key"} JSON>>>', rc=0, latency_s=0.001, model_reported="mock-bad")
        return RawResult(text="", rc=124, latency_s=0.001, model_reported="mock-bad", error="simulated timeout")


class MockFabProvider(Provider):
    """编造位号/网络假模型：同时输出不存在的 U99/NET_X 与 1 条合法告警，验证 grounder 拦截。"""
    name = "mock-fab"
    family = "mock"
    is_local = True

    def __init__(self, model=None):
        super().__init__("mock-fab")

    def available(self):
        return True, "mock-fab"

    def cli_version(self):
        return "mock-1.0"

    def complete(self, prompt, timeout=90):
        payload = {
            "summary": "包含编造位号的模拟输出",
            "findings": [
                {
                    "rule_id": "SEM-OTHER",
                    "severity": "ERROR",
                    "refs": ["U99"],
                    "nets": ["NET_GHOST"],
                    "claim": "编造器件 U99 的供电引脚存在严重压差问题",
                    "suggestion": "更换 U99",
                },
                {
                    "rule_id": "SEM-OTHER",
                    "severity": "WARN",
                    "refs": ["R1"],
                    "nets": ["GND"],
                    "claim": "已存在器件 R1 的阻值标注建议人工复核精度等级",
                    "suggestion": "确认 R1 为 1% 精度",
                },
            ],
        }
        return RawResult(
            text="<<<JSON\n" + json.dumps(payload, ensure_ascii=False) + "\nJSON>>>",
            rc=0, latency_s=0.001, model_reported="mock-fab",
        )


class MockGoodProvider(Provider):
    """离线 CI 理想答案回放器：若环境变量 PREFLIGHT_MOCK_ORACLE 指向 JSON 文件则回放，否则返回空 findings。"""
    name = "mock-good"
    family = "mock"
    is_local = True

    def __init__(self, model=None, oracle_payload=None):
        super().__init__("mock-good")
        self.oracle_payload = oracle_payload

    def available(self):
        return True, "mock-good"

    def cli_version(self):
        return "mock-1.0"

    def complete(self, prompt, timeout=90):
        payload = self.oracle_payload
        if payload is None:
            env_p = os.environ.get("PREFLIGHT_MOCK_ORACLE")
            if env_p and os.path.isfile(env_p):
                payload = json.load(open(env_p, encoding="utf-8"))
            else:
                payload = {"summary": "离线 mock-good：无语义问题", "findings": []}
        return RawResult(
            text="<<<JSON\n" + json.dumps(payload, ensure_ascii=False) + "\nJSON>>>",
            rc=0, latency_s=0.001, model_reported="mock-good",
        )
