"""校验 bench/semantic/questions.json：结构、白名单、以及全部 24 题在真参考工程上的注入可执行性。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "bench"))

import fault_injector as fi  # noqa: E402
from lceda_preflight.semantic.runner import _load_schema  # noqa: E402

QUESTIONS_PATH = os.path.join(ROOT, "bench", "semantic", "questions.json")


def validate_all(path=QUESTIONS_PATH):
    data = json.load(open(path, encoding="utf-8"))
    qs = data.get("questions") or []
    schema_obj, _ = _load_schema()
    allowed_rules = set(schema_obj["properties"]["findings"]["items"]["properties"]["rule_id"]["enum"])
    sessions = {}
    seen_ids = set()
    pos_cnt = ctrl_cnt = 0
    errors = []

    for q in qs:
        qid = q.get("id")
        if not qid or qid in seen_ids:
            errors.append("重复或缺失 id: %r" % (qid,))
            continue
        seen_ids.add(qid)
        kind = q.get("kind")
        if kind == "positive":
            pos_cnt += 1
        elif kind == "control":
            ctrl_cnt += 1
        else:
            errors.append("%s: 未知 kind=%r" % (qid, kind))
            continue

        fx = q.get("fixture")
        fx_dir = os.path.join(ROOT, "fixtures", str(fx))
        if not os.path.isdir(fx_dir):
            errors.append("%s: fixture 不存在 %s" % (qid, fx_dir))
            continue
        if fx not in sessions:
            sessions[fx] = fi.Session(fx_dir)

        for r in q.get("expected_rules") or []:
            if r not in allowed_rules:
                errors.append("%s: expected_rule %r 不在 schema 枚举内" % (qid, r))

        try:
            run = sessions[fx].fork(qid)
            for op in q.get("ops") or []:
                run.apply(op)
            ir = run.build()
        except Exception as exc:
            errors.append("%s: 故障注入失败: %s" % (qid, exc))
            continue

        for ref in q.get("expected_refs") or []:
            if ref not in ir.components:
                errors.append("%s: expected_ref %r 不在注入后 IR 中（实际：%s）"
                              % (qid, ref, sorted(ir.components)))

    if pos_cnt < 20:
        errors.append("正例题数量 %d < 20" % pos_cnt)
    if ctrl_cnt < 4:
        errors.append("合法对照题数量 %d < 4" % ctrl_cnt)
    return errors, pos_cnt, ctrl_cnt


def main():
    errs, pos_cnt, ctrl_cnt = validate_all()
    if errs:
        for e in errs:
            sys.stderr.write("ERROR: %s\n" % e)
        sys.exit(1)
    print("OK: %d positive + %d control = %d semantic questions verified against real fixtures."
          % (pos_cnt, ctrl_cnt, pos_cnt + ctrl_cnt))


if __name__ == "__main__":
    main()
