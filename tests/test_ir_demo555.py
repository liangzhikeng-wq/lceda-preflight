"""TC-01：demo555 离线抽取 18 网络 / 66 引脚、与客户端网表（真机落盘的 golden）100% 一致、0 ERROR、原工程不动。"""
import os
import shutil

import pytest

from conftest import DEMO555, GOLDEN_NET
from lceda_preflight.cli_bridge import crosscheck, parse_protel2, tree_hashes
from lceda_preflight.ir import load_project, project_dir
from lceda_preflight.rules import run_rules


@pytest.fixture(scope="module")
def ir():
    return load_project(DEMO555)


def test_demo555_shape(ir):
    s = ir.summary()
    assert s["components"] == 24 and s["nets"] == 18
    assert s["pins_connected"] == 66 and s["pins_total"] == 76
    assert ir.notes == [] and ir.alias_conflicts == []


def test_demo555_matches_client_netlist_100_percent(ir):
    golden = parse_protel2(open(GOLDEN_NET, encoding="utf8").read())
    cc = crosscheck(ir, golden)
    assert cc["match"], cc["diffs"]
    assert cc["nets_ir"] == cc["nets_client"] == 18
    assert cc["pins_ir"] == cc["pins_client"] == 66


def test_demo555_known_nets(ir):
    nets = ir.net_pin_sets()
    assert nets["CC1"] == {"J1-A5", "R1-1"} and nets["CC2"] == {"J1-B5", "R2-1"}
    assert {"U2-2", "U2-6", "C1-1", "R7-2"} == nets["TIM"]
    assert len(nets["GND"]) == 17


def test_demo555_merges_device_defaults_with_instance(ir):
    r1 = ir.comp("R1")
    assert r1.value == "5.1kΩ" and r1.props["Supplier Part"] == "C23186" and r1.props["Footprint"]
    assert ir.comp("C5").props["Voltage Rating"] == "10V"


def test_demo555_zero_findings_zero_error(ir):
    findings, ran = run_rules(ir)
    assert len(ran) == 12
    assert [f for f in findings if f.severity == "ERROR"] == []
    assert findings == [], [f.title for f in findings]


def test_extraction_is_deterministic_and_leaves_project_untouched():
    d = project_dir(DEMO555)
    before = tree_hashes(d)
    a, b = load_project(DEMO555), load_project(DEMO555)
    assert a.to_dict() == b.to_dict()
    assert tree_hashes(d) == before and not any(n.endswith((".tmp", ".bak")) for n in before)


def test_ir_to_dict_has_sources_with_sha256(ir):
    d = ir.to_dict()
    assert d["sources"][0]["file"].endswith("P1.esch2") and len(d["sources"][0]["sha256"]) == 64
    assert "CC1" in d["nets"]


def test_orphan_wire_point_makes_floating_pin_not_connected(tmp_path):
    """引脚没碰到导线 → net=None（悬空），不能被"猜"连上。"""
    proj = tmp_path / "p"
    shutil.copytree(project_dir(DEMO555), proj)
    ir = load_project(str(proj / "demo555.eprj3"))
    j1 = ir.comp("J1")
    assert j1.pin("A6").net is None and j1.pin("B8").net is None and j1.pin("A5").net == "CC1"
