"""出板前哨 LCEDA-Preflight：嘉立创EDA 出板前设计审查。"""

__version__ = "0.4.0"

# 退出码约定（docs/PROPOSAL.md）
EXIT_OK = 0
EXIT_ENV = 2          # 环境不满足（客户端缺失 / 版本过低）
EXIT_PARSE = 3        # 工程无法解析
EXIT_FIX_ROLLBACK = 4  # 修复验证失败（已回滚）
EXIT_FIX_FAIL = EXIT_FIX_ROLLBACK
EXIT_WARN = 10        # 正常完成但有降级告警（网表交叉校验不一致或 LLM 降级）

MIN_CLIENT_VERSION = (4, 1, 118)
