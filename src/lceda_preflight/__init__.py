"""出板前哨 LCEDA-Preflight：嘉立创EDA 出板前设计审查。"""

__version__ = "0.2.0"

# 退出码约定（docs/PROPOSAL.md）
EXIT_OK = 0
EXIT_ENV = 2          # 环境不满足（客户端缺失 / 版本过低）
EXIT_PARSE = 3        # 工程无法解析
EXIT_FIX_ROLLBACK = 4  # 修复验证失败（已回滚）——v0.1 尚无修复，仅保留常量
EXIT_WARN = 10        # 正常完成但有降级告警

MIN_CLIENT_VERSION = (4, 1, 118)
