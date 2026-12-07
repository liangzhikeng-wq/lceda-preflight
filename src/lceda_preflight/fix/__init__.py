"""L3 副本自动修复闭环（只改副本、不碰原件、全链路验证 + 失败自动回滚）。"""
from .judge import JudgeResult, evaluate_fix
from .planner import build_fix_plan
from .runner import FixResult, run_autofix

__all__ = ["FixResult", "JudgeResult", "build_fix_plan", "evaluate_fix", "run_autofix"]
