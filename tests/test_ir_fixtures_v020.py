"""v0.2.0 四套真机参考工程（tp4056 / ch340 / esp32c3 / stm32）离线回归：
IR 与真机客户端导出的 golden Protel2 网表 100% 一致、0 ERROR、目录 SHA256 与锁文件一致。
"""
import json
import os

import pytest

from conftest import ROOT
from lceda_preflight.cli_bridge import crosscheck, parse_protel2, tree_hashes
from lceda_preflight.ir import load_project, project_dir
from lceda_preflight.rules import run_rules

NEW_FIXTURES = [
    ("tp4056", 12, 10, 35, 0),
    ("ch340", 7, 9, 29, 9),
    ("esp32c3", 18, 13, 79, 8),
    ("stm32", 20, 13, 63, 32),
]


@pytest.mark.parametrize("name,comps,nets,pins_conn,warns", NEW_FIXTURES)
def test_real_fixture_matches_golden_zero_error_and_locked(name, comps, nets, pins_conn, warns):
    eprj3 = os.path.join(ROOT, "fixtures", name, f"{name}.eprj3")
    golden_path = os.path.join(ROOT, "tests", "golden", f"{name}.protel2.net")
    lock_path = os.path.join(ROOT, "tests", "golden", f"{name}.tree.sha256.json")

    ir = load_project(eprj3)
    s = ir.summary()
    assert s["components"] == comps and s["nets"] == nets and s["pins_connected"] == pins_conn

    golden = parse_protel2(open(golden_path, encoding="utf8").read())
    cc = crosscheck(ir, golden)
    assert cc["match"], cc["diffs"]
    assert cc["nets_ir"] == cc["nets_client"] == nets
    assert cc["pins_ir"] == cc["pins_client"] == pins_conn

    findings, ran = run_rules(ir)
    assert len(ran) == 13
    assert [f for f in findings if f.severity == "ERROR"] == []
    assert sum(1 for f in findings if f.severity == "WARN") == warns

    locked = json.load(open(lock_path, encoding="utf8"))["files"]
    actual = {k.replace(os.sep, "/"): v for k, v in tree_hashes(project_dir(eprj3)).items() if os.path.basename(k) != ".DS_Store"}
    assert actual == locked
