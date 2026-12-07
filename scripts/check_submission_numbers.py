"""提交包数字一致性核对器：确认 SUBMISSION_PACKAGE_V100.md 与 BENCHMARK.md / FIX_BENCH_REPORT.md / SELF_SCORE.md 关键数字同源一致。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    sem = json.load(open(os.path.join(ROOT, "bench", "results", "sem-v030", "summary.json"), encoding="utf-8"))
    fx = json.load(open(os.path.join(ROOT, "bench", "results", "fix-v040", "summary.json"), encoding="utf-8"))
    score = json.load(open(os.path.join(ROOT, "docs", "evidence", "self_score.json"), encoding="utf-8"))
    pkg = open(os.path.join(ROOT, "docs", "SUBMISSION_PACKAGE_V100.md"), encoding="utf-8").read()

    checks = [
        ("weighted_score", "%.2f / 100" % score["weighted_score"]),
        ("fix_normal", "%d/%d (%.1f%%)" % (fx["normal_pass"], fx["normal_total"], fx["normal_rate"] * 100)),
        ("fix_rollback", "%d/%d" % (fx["rollback_pass"], fx["rollback_total"])),
        ("fix_drc", "**%d**" % fx["new_drc_total"]),
    ]
    for m in sem["models"]:
        checks.append(("sem_" + m["model_spec"], "%d/%d (%.0f%%)" % (m["detected"], m["positive_total"], m["detection_rate"] * 100)))

    missing = [(k, v) for k, v in checks if v not in pkg]
    if missing:
        for k, v in missing:
            sys.stderr.write("MISMATCH: %s expected %r not found in SUBMISSION_PACKAGE_V100.md\n" % (k, v))
        sys.exit(1)
    print("OK: all %d key numbers in SUBMISSION_PACKAGE_V100.md verified against JSON evidence." % len(checks))


if __name__ == "__main__":
    main()
