"""P2 语义基准工具链单元测试（不依赖外网，全本地离线确定性执行）。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bench"))
sys.path.insert(0, os.path.join(ROOT, "bench", "semantic"))

import make_benchmark_md  # noqa: E402
import run_semantic_bench  # noqa: E402
import validate_questions  # noqa: E402


def test_questions_bank_validates_cleanly():
    errs, pos_cnt, ctrl_cnt = validate_questions.validate_all()
    assert errs == []
    assert pos_cnt >= 20
    assert ctrl_cnt >= 4


def test_mock_semantic_bench_end_to_end(tmp_path):
    out_dir = tmp_path / "sem_mock"
    run_semantic_bench.main([
        "--models", "mock-good,mock-bad,mock-fab",
        "--out", str(out_dir),
        "--offline",
    ])
    sp = out_dir / "summary.json"
    assert sp.is_file()
    summary = json.loads(sp.read_text(encoding="utf-8"))
    by_spec = {m["model_spec"]: m for m in summary["models"]}

    assert by_spec["mock-good"]["schema_pass_rate"] == 1.0
    assert by_spec["mock-good"]["fabricated_reported"] == 0
    assert by_spec["mock-good"]["control_false_error"] == 0

    assert by_spec["mock-bad"]["schema_pass_rate"] == 0.0
    assert by_spec["mock-bad"]["fabricated_reported"] == 0

    assert by_spec["mock-fab"]["schema_pass_rate"] == 1.0
    assert by_spec["mock-fab"]["fabricated_raw_refs"] >= 24
    assert by_spec["mock-fab"]["fabricated_reported"] == 0
    assert by_spec["mock-fab"]["detected"] == 0

    md_out = tmp_path / "BENCHMARK.md"
    make_benchmark_md.main(["--summary", str(sp), "--out", str(md_out)])
    md = md_out.read_text(encoding="utf-8")
    assert "LCEDA-Preflight 多厂商大模型语义审查评测报告" in md
    assert "`mock-fab`" in md
    assert "24 / 24" in md
