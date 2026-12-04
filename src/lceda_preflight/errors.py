"""统一异常：每种异常带一个退出码，cli 层据此退出。"""
from . import EXIT_ENV, EXIT_PARSE, EXIT_WARN


class PreflightError(Exception):
    exit_code = 1


class EnvError(PreflightError):
    """客户端缺失 / 版本低于 4.1.118 / 无法连通。"""
    exit_code = EXIT_ENV


class ProjectParseError(PreflightError):
    """工程文件损坏或不是有效的 .eprj3。"""
    exit_code = EXIT_PARSE

    def __init__(self, message, issues=None):
        super().__init__(message)
        self.issues = issues or []


class CrossCheckWarning(PreflightError):
    """IR 与客户端网表不一致（降级告警，不是致命错误）。"""
    exit_code = EXIT_WARN
