"""纯标准库最小 JSON Schema 校验器（覆盖 draft 2020-12 核心子集）。

支持关键字：type, required, enum, items, properties, additionalProperties,
minLength, maxLength, pattern, minimum, maximum, minItems, maxItems。
"""
import re

_TYPE_CHECK = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "null": lambda v: v is None,
}


def validate(obj, schema, path="$"):
    """校验 obj 是否符合 schema，返回错误描述列表（空列表表示通过）。"""
    errs = []
    _check(obj, schema, path, errs)
    return errs


def _check(obj, schema, path, errs):
    if not isinstance(schema, dict):
        return
    t = schema.get("type")
    if t is not None:
        allowed = [t] if isinstance(t, str) else list(t)
        if not any(_TYPE_CHECK[k](obj) for k in allowed if k in _TYPE_CHECK):
            errs.append("%s: expected type %s, got %s" % (path, "/".join(allowed), type(obj).__name__))
            return
    if "enum" in schema and obj not in schema["enum"]:
        errs.append("%s: value %r not in enum %r" % (path, obj, schema["enum"]))
        return
    if isinstance(obj, str):
        if "minLength" in schema and len(obj) < schema["minLength"]:
            errs.append("%s: string length %d < minLength %d" % (path, len(obj), schema["minLength"]))
        if "maxLength" in schema and len(obj) > schema["maxLength"]:
            errs.append("%s: string length %d > maxLength %d" % (path, len(obj), schema["maxLength"]))
        if "pattern" in schema and not re.search(schema["pattern"], obj):
            errs.append("%s: string %r does not match pattern %r" % (path, obj, schema["pattern"]))
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        if "minimum" in schema and obj < schema["minimum"]:
            errs.append("%s: %s < minimum %s" % (path, obj, schema["minimum"]))
        if "maximum" in schema and obj > schema["maximum"]:
            errs.append("%s: %s > maximum %s" % (path, obj, schema["maximum"]))
    elif isinstance(obj, list):
        if "minItems" in schema and len(obj) < schema["minItems"]:
            errs.append("%s: array length %d < minItems %d" % (path, len(obj), schema["minItems"]))
        if "maxItems" in schema and len(obj) > schema["maxItems"]:
            errs.append("%s: array length %d > maxItems %d" % (path, len(obj), schema["maxItems"]))
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(obj):
                _check(item, item_schema, "%s[%d]" % (path, idx), errs)
    elif isinstance(obj, dict):
        props = schema.get("properties") or {}
        for req_key in schema.get("required") or []:
            if req_key not in obj:
                errs.append("%s: missing required property %r" % (path, req_key))
        addl = schema.get("additionalProperties", True)
        for k, v in obj.items():
            if k in props:
                _check(v, props[k], "%s.%s" % (path, k), errs)
            elif addl is False:
                errs.append("%s: unexpected additional property %r" % (path, k))
            elif isinstance(addl, dict):
                _check(v, addl, "%s.%s" % (path, k), errs)
