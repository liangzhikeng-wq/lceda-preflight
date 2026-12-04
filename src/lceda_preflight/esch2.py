"""`.esch2` 低层解析。

格式（Phase 0 实测）：逐行记录，每行 `<头 JSON>||<体 JSON>|`；`DOCHEAD` 记录开一个新文档
（SYMBOL / FOOTPRINT / DEVICE / SCH_PAGE ...）。同一文档里同一 (type, id) 出现多次时以
**最后一条为准**，体为空 `{}` 表示墓碑（已删除）。
"""
import json

from .errors import ProjectParseError


class Doc:
    __slots__ = ("head", "recs")

    def __init__(self, head):
        self.head = head          # DOCHEAD 的体
        self.recs = []            # [(header, body)]，按文件顺序

    @property
    def doc_type(self):
        return self.head.get("docType")

    @property
    def uuid(self):
        return self.head.get("uuid")

    def latest(self):
        """(type, id) -> body，后写覆盖；墓碑（空体）被剔除。"""
        state = {}
        for h, b in self.recs:
            state[(h["type"], h["id"])] = b
        return {k: v for k, v in state.items() if v}


def parse_text(text, source="<memory>"):
    """解析整个 .esch2 文本；任何一行坏掉就抛 ProjectParseError（含行号）。"""
    docs = []
    cur = None
    issues = []
    for lineno, raw in enumerate(text.split("\n"), 1):
        ln = raw.rstrip("\r")
        if not ln.strip():
            continue
        head_s, sep, rest = ln.partition("||")
        try:
            h = json.loads(head_s)
            if not isinstance(h, dict) or "type" not in h:
                raise ValueError("头记录缺少 type")
            if sep:
                body_s = rest[:-1] if rest.endswith("|") else rest
                b = json.loads(body_s) if body_s.strip() else {}
            else:
                b = {}
        except ValueError as exc:  # JSONDecodeError 是 ValueError 子类
            issues.append({"file": source, "line": lineno, "problem": str(exc)[:120]})
            continue
        if h["type"] == "DOCHEAD":
            cur = Doc(b if isinstance(b, dict) else {})
            docs.append(cur)
        else:
            if cur is None:
                issues.append({"file": source, "line": lineno, "problem": "记录出现在 DOCHEAD 之前"})
                continue
            h.setdefault("id", "")
            cur.recs.append((h, b if isinstance(b, dict) else {}))
    if issues:
        first = issues[0]
        raise ProjectParseError(
            "%s: 第 %d 行无法解析（%s）；共 %d 处问题" % (source, first["line"], first["problem"], len(issues)),
            issues,
        )
    if not docs:
        raise ProjectParseError("%s: 不含任何 DOCHEAD，不是有效的 .esch2" % source,
                                [{"file": source, "line": 1, "problem": "无 DOCHEAD"}])
    return docs


def parse_file(path):
    try:
        with open(path, encoding="utf8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise ProjectParseError("%s: 无法读取（%s）" % (path, exc),
                                [{"file": str(path), "line": 0, "problem": str(exc)}])
    return parse_text(text, str(path))
