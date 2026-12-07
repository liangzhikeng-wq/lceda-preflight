"""L2 语义审查层（计算核 + 多厂商适配 + 防幻觉 Grounder）。"""
from .runner import L2Result, run_l2

__all__ = ["L2Result", "run_l2"]
