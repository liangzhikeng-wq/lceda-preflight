"""审计版 Markdown 报告（`preflight check --markdown-out`）的测试。

覆盖：干净工程 0 问题；含 ERROR/WARN 的故障工程；`|`、反引号、换行不撑破表格；退出码不因多写一份报告而变；
与 JSON、终端文本、老 `--report` 的计数完全一致；老参数与老输出一个字不变。

故障工程的造法：用基准引擎的注入器（只读原工程）把题库里现成的题目注入到临时副本，
不在这里另写一套造故障的办法，也不碰 fixtures/demo555 本身。
"""
import io
import json
import os
import re
import shutil

import pytest

from conftest import DEMO555, GOLDEN_NET, ROOT
from fakeclient import FakeLceda
from irkit import make_ir, part, res
from lceda_preflight import cli
from lceda_preflight.cli_bridge import LcedaClient, tree_hashes
from lceda_preflight.ir import project_dir
from lceda_preflight.report import build_report, to_markdown
from lceda_preflight.report_md import md_escape, severity_counts, to_audit_markdown
from lceda_preflight.rules import Finding

import sys
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from bench.fault_injector import Session  # noqa: E402


# ------------------------------------------------------------------ 工具
def run_cli(argv, fake=None):
    out, err = io.StringIO(), io.StringIO()
    client = None
    if fake is not None:
        client = LcedaClient(binary="/fake/lceda-pro", runner=fake)
        client.locate = lambda: "/fake/lceda-pro"
    rc = cli.main(argv, client=client, out=out, err=err)
    return rc, out.getvalue(), err.getvalue()


def _bench_ops(*ids):
    with open(os.path.join(ROOT, "bench", "items.json"), encoding="utf-8") as f:
        items = {i["id"]: i for i in json.load(f)["items"]}
    return [op for i in ids for op in items[i]["ops"]]


def faulty_copy(tmp_path, *ids):
    """把题库里的若干题注入到 demo555 的临时副本，返回副本的 .eprj3 路径。"""
    sess = Session(DEMO555)
    m = sess.fork("mdtest-" + "-".join(ids))
    for op in _bench_ops(*ids):
        m.apply(op)
    dst = tmp_path / ("faulty_" + "_".join(ids))
    shutil.copytree(sess.root, dst)
    for fname in m.changed_files():
        with open(os.path.join(dst, fname), "w", encoding="utf-8", newline="") as f:
            f.write(m.text(fname))
    return str(dst / "demo555.eprj3")


def table_rows(md):
    """[(行文本, 未转义竖线个数)]：所有表格行。"""
    return [(ln, len(re.findall(r"(?<!\\)\|", ln))) for ln in md.split("\n") if ln.startswith("|")]


def assert_tables_intact(md):
    """每张表里各行的列数必须和表头一致。"""
    block = []
    for ln in md.split("\n") + [""]:
        if ln.startswith("|"):
            block.append(len(re.findall(r"(?<!\\)\|", ln)))
        elif block:
            assert len(set(block)) == 1, "表格列数不齐：%s" % block
            block = []


def summary_count(md, sev):
    m = re.search(r"^\| %s（[^）]+） \| (\d+) \|" % sev, md, re.M)
    assert m, "摘要表里找不到 %s 行" % sev
    return int(m.group(1))


def section_count(md, sev):
    m = re.search(r"^## %s · \S+（(\d+) 条）$" % sev, md, re.M)
    return int(m.group(1)) if m else None


def detail_headings(md, prefix):
    return re.findall(r"^### %s\d+ · \[(R\d+)\] " % prefix, md, re.M)


@pytest.fixture(scope="module")
def faulty(tmp_path_factory):
    """D05（CC2 下拉错接 VBUS → R01 ERROR）+ D10（C5 耐压 3V → R10 WARN）。"""
    return faulty_copy(tmp_path_factory.mktemp("md"), "D05", "D10")


@pytest.fixture(scope="module")
def faulty_run(faulty, tmp_path_factory):
    d = tmp_path_factory.mktemp("out")
    jp, mp, ap = d / "r.json", d / "r.md", d / "audit.md"
    rc, out, err = run_cli(["check", faulty, "--offline", "--json", str(jp), "--report", str(mp), "--markdown-out", str(ap)])
    return {"rc": rc, "out": out, "err": err, "rep": json.loads(jp.read_text(encoding="utf8")),
            "old_md": mp.read_text(encoding="utf8"), "md": ap.read_text(encoding="utf8")}


# ------------------------------------------------------------------ 干净工程
def test_clean_project_audit_report(tmp_path):
    jp, ap = tmp_path / "o" / "r.json", tmp_path / "o" / "audit.md"
    rc, out, _e = run_cli(["check", DEMO555, "--offline", "--json", str(jp), "--markdown-out", str(ap)])
    assert rc == 0
    md = ap.read_text(encoding="utf8")
    rep = json.loads(jp.read_text(encoding="utf8"))
    assert rep["findings"] == []
    assert md.startswith("# 出板前哨审计报告：demo555\n")
    assert "没有发现问题" in md
    assert [summary_count(md, s) for s in ("ERROR", "WARN", "INFO")] == [0, 0, 0]
    assert section_count(md, "ERROR") == 0 and section_count(md, "WARN") == 0
    assert section_count(md, "INFO") is None                      # 没有 INFO 就不占版面
    assert "### " not in md                                       # 没有任何逐条展开
    assert "| 执行规则数 | 13 |" in md and "| 命中的规则 | 无 |" in md
    assert "| 元件数 | %d |" % rep["summary"]["components"] in md
    assert "| 网络数 | %d |" % rep["summary"]["nets"] in md
    assert "| 引脚（已连接 / 总数） | %d / %d |" % (rep["summary"]["pins_connected"], rep["summary"]["pins_total"]) in md
    assert_tables_intact(md)


def test_clean_project_source_section_offline(tmp_path):
    ap = tmp_path / "audit.md"
    run_cli(["check", DEMO555, "--offline", "--markdown-out", str(ap)])
    md = ap.read_text(encoding="utf8")
    assert "## 数据来源" in md and "**模式**：离线" in md and "没有调用嘉立创EDA 客户端" in md
    assert "客户端网表交叉校验**：" not in md                       # 离线没做的事不能写成做了
    sha = tree_hashes(project_dir(DEMO555))["sch/Schematic1/P1.esch2"]
    assert sha in md and "P1.esch2" in md


def test_online_source_section_mentions_client_and_crosscheck(tmp_path):
    proj = tmp_path / "proj"
    shutil.copytree(project_dir(DEMO555), proj)
    ap = tmp_path / "audit.md"
    rc, _o, _e = run_cli(["check", str(proj / "demo555.eprj3"), "--markdown-out", str(ap)], FakeLceda())
    assert rc == 0
    md = ap.read_text(encoding="utf8")
    assert "**模式**：联机" in md and "4.1.123" in md and "| 检查模式 | 联机 |" in md
    assert "客户端网表交叉校验**：完全一致（本工具 18 网络 / 66 引脚；客户端 18 网络 / 66 引脚）" in md


def test_online_crosscheck_mismatch_is_flagged_and_exit_10(tmp_path):
    proj = tmp_path / "proj"
    shutil.copytree(project_dir(DEMO555), proj)
    golden = open(GOLDEN_NET, encoding="utf8").read()
    ap = tmp_path / "audit.md"
    rc, _o, _e = run_cli(["check", str(proj / "demo555.eprj3"), "--markdown-out", str(ap)],
                         FakeLceda(netlist=golden.replace("\nCC1 \n", "\nCC1X \n", 1)))
    assert rc == 10
    md = ap.read_text(encoding="utf8")
    assert "**不一致，本报告结果仅供参考**" in md and "CC1X" in md
    assert_tables_intact(md)


# ------------------------------------------------------------------ 故障工程
def test_faulty_project_has_both_severities(faulty_run):
    rep = faulty_run["rep"]
    assert faulty_run["rc"] == 1
    assert rep["summary"]["errors"] >= 1 and rep["summary"]["warnings"] >= 1
    rules = {(f["rule"], f["severity"]) for f in rep["findings"]}
    assert ("R01", "ERROR") in rules and ("R10", "WARN") in rules


def test_faulty_report_groups_error_before_warn(faulty_run):
    md = faulty_run["md"]
    assert "不建议出板" in md
    i_sum, i_src = md.index("## 摘要"), md.index("## 数据来源")
    i_err, i_warn = md.index("## ERROR · 必须修"), md.index("## WARN · 建议看")
    assert i_sum < i_src < i_err < i_warn
    err_part, warn_part = md[i_err:i_warn], md[i_warn:]
    assert "### E1 · [R01]" in err_part and "### W1 · " not in err_part
    assert "[R10]" in warn_part and "### E1 · " not in warn_part
    assert_tables_intact(md)


def test_faulty_report_carries_every_field_of_every_finding(faulty_run):
    """每条 finding：规则号、器件、网络、根因（message）、修复建议（suggestion）都要原样进报告。"""
    md, rep = faulty_run["md"], faulty_run["rep"]
    for f in rep["findings"]:
        assert md_escape(f["title"]) in md
        assert "- **根因**：" + md_escape(f["message"]) in md
        if f["suggestion"]:
            assert "- **修复建议**：" + md_escape(f["suggestion"]) in md
        for r in f["refs"]:
            assert md_escape(r) in md
        for n in f["nets"]:
            assert md_escape(n) in md
    r01 = next(f for f in rep["findings"] if f["rule"] == "R01")
    block = md[md.index("### E1 · [R01]"):].split("\n### ")[0]
    assert "- **命中规则**：R01 — " in block and "- **规则依据**：" in block
    assert "- **涉及器件**：" + "、".join(md_escape(r) for r in r01["refs"]) in block
    assert "| 命中的规则 | %s |" % "、".join(sorted({f["rule"] for f in rep["findings"]})) in md


def test_counts_match_json_text_and_legacy_markdown(faulty_run):
    """四处对账：JSON summary、JSON findings 逐条数、终端文本、老 --report、新审计报告。"""
    rep, md, out, old = faulty_run["rep"], faulty_run["md"], faulty_run["out"], faulty_run["old_md"]
    errs = sum(1 for f in rep["findings"] if f["severity"] == "ERROR")
    warns = sum(1 for f in rep["findings"] if f["severity"] == "WARN")
    assert (errs, warns) == (rep["summary"]["errors"], rep["summary"]["warnings"])
    assert severity_counts(rep) == {"ERROR": errs, "WARN": warns, "INFO": 0}
    # 新报告：摘要表、分组标题、索引表行数、逐条展开数，四个数必须相同
    assert (summary_count(md, "ERROR"), summary_count(md, "WARN"), summary_count(md, "INFO")) == (errs, warns, 0)
    assert (section_count(md, "ERROR"), section_count(md, "WARN")) == (errs, warns)
    assert len(detail_headings(md, "E")) == errs and len(detail_headings(md, "W")) == warns
    assert len(re.findall(r"^\| E\d+ \|", md, re.M)) == errs and len(re.findall(r"^\| W\d+ \|", md, re.M)) == warns
    # 规则编号与顺序和 JSON 一致
    assert detail_headings(md, "E") == [f["rule"] for f in rep["findings"] if f["severity"] == "ERROR"]
    assert detail_headings(md, "W") == [f["rule"] for f in rep["findings"] if f["severity"] == "WARN"]
    # 终端文本
    assert "规则 %d 条 → ERROR %d · WARN %d\n" % (rep["summary"]["rules_run"], errs, warns) in out
    assert out.count("  [ERROR] ") == errs and out.count("  [WARN] ") == warns
    # 老 Markdown
    assert "**ERROR %d** · **WARN %d**" % (errs, warns) in old
    assert "## 必须修（ERROR） · %d 条" % errs in old and "## 建议看（WARN） · %d 条" % warns in old
    assert "| 执行规则数 | %d |" % rep["summary"]["rules_run"] in md


def test_only_selected_rules_are_reported(faulty, tmp_path):
    jp, ap = tmp_path / "r.json", tmp_path / "a.md"
    rc, _o, _e = run_cli(["check", faulty, "--offline", "--rules", "R10", "--json", str(jp), "--markdown-out", str(ap)])
    md, rep = ap.read_text(encoding="utf8"), json.loads(jp.read_text(encoding="utf8"))
    assert rc == 0 and rep["rules_run"] == ["R10"]
    assert "| 执行规则数 | 1 |" in md and "| 执行的规则 | R10 |" in md
    assert summary_count(md, "ERROR") == 0 and summary_count(md, "WARN") == rep["summary"]["warnings"] >= 1


# ------------------------------------------------------------------ 退出码与向后兼容
@pytest.mark.parametrize("extra,expected", [([], 1), (["--fail-on", "error"], 1), (["--fail-on", "warn"], 1),
                                            (["--fail-on", "never"], 0)])
def test_exit_code_same_with_and_without_markdown_out_faulty(faulty, tmp_path, extra, expected):
    base = ["check", faulty, "--offline"] + extra
    rc_plain, out_plain, err_plain = run_cli(base)
    rc_md, out_md, err_md = run_cli(base + ["--markdown-out", str(tmp_path / "a.md")])
    assert rc_plain == rc_md == expected
    assert (out_plain, err_plain) == (out_md, err_md)             # 终端输出一个字不变


@pytest.mark.parametrize("extra", [[], ["--fail-on", "warn"], ["--fail-on", "never"]])
def test_exit_code_same_with_and_without_markdown_out_clean(tmp_path, extra):
    base = ["check", DEMO555, "--offline"] + extra
    assert run_cli(base)[0] == run_cli(base + ["--markdown-out", str(tmp_path / "a.md")])[0] == 0


def test_warn_only_project_exit_codes(tmp_path):
    proj = faulty_copy(tmp_path, "D10")
    ap = tmp_path / "a.md"
    assert run_cli(["check", proj, "--offline", "--markdown-out", str(ap)])[0] == 0
    md = ap.read_text(encoding="utf8")
    assert summary_count(md, "ERROR") == 0 and summary_count(md, "WARN") >= 1
    assert "没有 ERROR" in md and "不建议出板" not in md
    assert run_cli(["check", proj, "--offline", "--fail-on", "warn", "--markdown-out", str(ap)])[0] == 1


def test_json_and_legacy_report_bytes_unchanged_by_markdown_out(faulty, tmp_path):
    """加不加 --markdown-out，--json 和 --report 写出来的文件逐字节相同。"""
    a, b = tmp_path / "a", tmp_path / "b"
    run_cli(["check", faulty, "--offline", "--json", str(a / "r.json"), "--report", str(a / "r.md")])
    run_cli(["check", faulty, "--offline", "--json", str(b / "r.json"), "--report", str(b / "r.md"),
             "--markdown-out", str(b / "audit.md")])
    assert (a / "r.json").read_bytes() == (b / "r.json").read_bytes()
    assert (a / "r.md").read_bytes() == (b / "r.md").read_bytes()
    assert sorted(p.name for p in b.iterdir()) == ["audit.md", "r.json", "r.md"]      # 没有残留临时文件


def test_json_contract_keys_unchanged(faulty_run):
    rep = faulty_run["rep"]
    assert list(rep) == ["tool", "version", "project", "source", "mode", "client_version", "summary", "rules_run",
                         "findings", "crosscheck", "drc", "notes", "sources", "nets"]
    assert list(rep["summary"]) == ["errors", "warnings", "rules_run", "components", "nets", "pins_total", "pins_connected"]
    assert all(list(f) == ["rule", "severity", "title", "message", "refs", "nets", "suggestion", "evidence"]
               for f in rep["findings"])


def test_legacy_report_flag_still_writes_legacy_format(faulty_run):
    old = faulty_run["old_md"]
    assert old.startswith("# 出板前哨检查报告：demo555\n") and "## 必须修（ERROR）" in old and "**怎么改**：" in old
    assert "出板前哨审计报告" not in old


def test_broken_project_exit_3_and_no_markdown_left(tmp_path):
    proj = tmp_path / "proj"
    shutil.copytree(project_dir(DEMO555), proj)
    with open(proj / "sch" / "Schematic1" / "P1.esch2", "w") as f:
        f.write("this is not a schematic\n")
    ap = tmp_path / "out" / "audit.md"
    rc, _o, err = run_cli(["check", str(proj / "demo555.eprj3"), "--offline", "--markdown-out", str(ap)])
    assert rc == 3 and "无法解析" in err
    assert not ap.exists() and not (tmp_path / "out").exists()


def test_markdown_out_does_not_touch_project(tmp_path):
    before = tree_hashes(project_dir(DEMO555))
    run_cli(["check", DEMO555, "--offline", "--markdown-out", str(tmp_path / "a.md")])
    assert tree_hashes(project_dir(DEMO555)) == before


def test_help_lists_old_and_new_flags(capsys):
    with pytest.raises(SystemExit) as ei:
        cli.main(["check", "--help"])
    assert ei.value.code == 0
    text = capsys.readouterr().out
    for flag in ("--offline", "--json", "--report", "--markdown-out", "--client", "--drc", "--rules", "--fail-on"):
        assert flag in text


# ------------------------------------------------------------------ 输出路径冲突（写盘前拦截）
def _tree(d):
    """目录下全部文件的 相对路径 → 字节。用来断言「一个字节没动、一个文件没多」。"""
    out = {}
    for root, _dirs, files in os.walk(str(d)):
        for fn in files:
            p = os.path.join(root, fn)
            with open(p, "rb") as f:
                out[os.path.relpath(p, str(d))] = f.read()
    return out


@pytest.fixture
def proj_copy(tmp_path):
    d = tmp_path / "proj"
    shutil.copytree(project_dir(DEMO555), d)
    return d


@pytest.mark.parametrize("flags", [("--json", "--markdown-out"), ("--report", "--markdown-out"), ("--json", "--report")])
@pytest.mark.parametrize("preexisting", [False, True])
def test_two_outputs_same_path_refused_and_nothing_written(tmp_path, flags, preexisting):
    outdir = tmp_path / "o"
    outdir.mkdir()
    a = outdir / "a"
    if preexisting:
        a.write_bytes(b"old report, keep me\n")
    before = _tree(outdir)
    rc, out, err = run_cli(["check", DEMO555, "--offline", flags[0], str(a), flags[1], str(a)])
    assert rc == 2 and out == ""
    assert "输出路径冲突" in err and flags[0] in err and flags[1] in err and "没有写任何文件" in err
    assert _tree(outdir) == before                                # 旧文件字节不变，也没多出任何文件（含临时文件）


def test_two_outputs_same_file_via_different_spelling_refused(tmp_path):
    outdir = tmp_path / "o"
    outdir.mkdir()
    os.symlink(str(outdir), str(tmp_path / "link"))
    for a, b in [(outdir / "a.md", outdir / "." / "x" / ".." / "a.md"), (outdir / "a.md", tmp_path / "link" / "a.md"),
                 (outdir / "a.md", outdir / "A.MD")]:
        rc, _o, err = run_cli(["check", DEMO555, "--offline", "--report", str(a), "--markdown-out", str(b)])
        assert rc == 2 and "输出路径冲突" in err
    assert _tree(outdir) == {}


@pytest.mark.parametrize("target", ["demo555.eprj3", os.path.join("sch", "Schematic1", "P1.esch2")])
@pytest.mark.parametrize("flag", ["--markdown-out", "--json", "--report"])
def test_output_onto_input_project_file_refused(proj_copy, flag, target):
    before = _tree(proj_copy)
    rc, out, err = run_cli(["check", str(proj_copy / "demo555.eprj3"), "--offline", flag, str(proj_copy / target)])
    assert rc == 2 and out == ""
    assert "输出路径冲突" in err and flag in err and "覆盖原工程" in err
    assert _tree(proj_copy) == before


@pytest.mark.parametrize("rel", ["audit.md", os.path.join("newdir", "audit.md"), "demo555.eprj3.tmp",
                                 os.path.join("sch", "Schematic1", "audit.md"), ""])
def test_markdown_out_inside_project_dir_refused(proj_copy, rel):
    before = _tree(proj_copy)
    rc, out, err = run_cli(["check", str(proj_copy / "demo555.eprj3"), "--offline",
                            "--markdown-out", os.path.join(str(proj_copy), rel)])
    assert rc == 2 and out == ""
    assert "输出路径冲突" in err and "--markdown-out" in err
    assert _tree(proj_copy) == before
    assert not (proj_copy / "newdir").exists()


def test_markdown_out_inside_project_dir_refused_when_input_is_directory_or_symlinked(proj_copy, tmp_path):
    before = _tree(proj_copy)
    assert run_cli(["check", str(proj_copy), "--offline", "--markdown-out", str(proj_copy / "a.md")])[0] == 2
    assert run_cli(["check", str(proj_copy), "--offline", "--markdown-out", str(proj_copy / "demo555.eprj3")])[0] == 2
    os.symlink(str(proj_copy), str(tmp_path / "alias"))            # 绕一层符号链接也一样拦
    assert run_cli(["check", str(proj_copy / "demo555.eprj3"), "--offline",
                    "--markdown-out", str(tmp_path / "alias" / "a.md")])[0] == 2
    assert run_cli(["check", str(tmp_path / "alias" / "demo555.eprj3"), "--offline",
                    "--markdown-out", str(proj_copy / "a.md")])[0] == 2
    assert _tree(proj_copy) == before


def test_real_fixture_is_protected_too(tmp_path):
    """对仓库里的 demo555 原件直接验：四种写法都被拦，原件哈希不变。"""
    d = project_dir(DEMO555)
    before = _tree(d)
    for extra in (["--markdown-out", DEMO555], ["--markdown-out", os.path.join(d, "audit.md")],
                  ["--markdown-out", DEMO555 + ".tmp"], ["--json", DEMO555], ["--report", DEMO555]):
        assert run_cli(["check", DEMO555, "--offline"] + extra)[0] == 2
    assert _tree(d) == before


def test_conflict_is_checked_before_client_is_touched(proj_copy):
    fake = FakeLceda()
    rc, _o, err = run_cli(["check", str(proj_copy / "demo555.eprj3"), "--markdown-out", str(proj_copy / "a.md")], fake)
    assert rc == 2 and "输出路径冲突" in err and fake.calls == []


def test_legacy_outputs_next_to_project_still_allowed(proj_copy, tmp_path):
    """老参数的老行为不变：--json / --report 仍可写到工程目录里的其他文件名；工程目录的同级目录三个参数都能写。"""
    src = {k: v for k, v in _tree(proj_copy).items()}
    rc, _o, _e = run_cli(["check", str(proj_copy / "demo555.eprj3"), "--offline",
                          "--json", str(proj_copy / "r.json"), "--report", str(proj_copy / "r.md"),
                          "--markdown-out", str(tmp_path / "audit.md")])
    assert rc == 0
    after = _tree(proj_copy)
    assert sorted(set(after) - set(src)) == ["r.json", "r.md"] and all(after[k] == v for k, v in src.items())
    assert (tmp_path / "audit.md").read_text(encoding="utf8").startswith("# 出板前哨审计报告")


# ------------------------------------------------------------------ 工程原件全保护（Codex R2 必改 1）
ORIGINALS = [os.path.join("pcb", "PCB1.epcb2"), os.path.join("panel", "Panel1.epan2"),
             os.path.join("sch", "Schematic1", "Schematic1.ecfg")]


@pytest.mark.parametrize("target", ORIGINALS)
@pytest.mark.parametrize("flag", ["--json", "--report"])
def test_legacy_output_onto_board_panel_config_refused(proj_copy, flag, target):
    """电路板、拼板、图页配置不是本工具的输入，但同样是工程原件：--json / --report 指过去必须拒绝。"""
    assert (proj_copy / target).is_file()
    before = _tree(proj_copy)
    rc, out, err = run_cli(["check", str(proj_copy / "demo555.eprj3"), "--offline", flag, str(proj_copy / target)])
    assert rc == 2 and out == ""
    assert "输出路径冲突" in err and flag in err and "没有写任何文件" in err
    assert _tree(proj_copy) == before                              # 原件字节零变动，也没多出临时文件


@pytest.mark.parametrize("rel", [
    os.path.join("pcb", "PCB1.EPCB2"),                             # 扩展名大小写不同
    os.path.join("pcb", "new.epcb2"),                              # 还不存在的工程原件类型文件
    "new.esym", "lib.ELIB", "x.efoo",                              # 工程根目录下的原件类型
    os.path.join("pcb", "r.json"), os.path.join("panel", "r.md"),  # 已有子目录下的普通文件名
    os.path.join("sch", "Schematic1", "r.json"), os.path.join("sch", "newdir", "r.md"),
    "",                                                            # 工程目录本身
])
@pytest.mark.parametrize("flag", ["--json", "--report"])
def test_legacy_output_protected_ext_or_existing_subdir_refused(proj_copy, flag, rel):
    before = _tree(proj_copy)
    rc, out, err = run_cli(["check", str(proj_copy / "demo555.eprj3"), "--offline",
                            flag, os.path.join(str(proj_copy), rel)])
    assert rc == 2 and out == "" and "输出路径冲突" in err and flag in err
    assert _tree(proj_copy) == before
    assert not (proj_copy / "sch" / "newdir").exists()


def test_legacy_output_via_outside_symlink_into_original_refused(proj_copy, tmp_path):
    """工程外的符号链接指向工程里的电路板文件：解开后落在原件上，也要拦。"""
    link = tmp_path / "board_link.json"
    os.symlink(str(proj_copy / "pcb" / "PCB1.epcb2"), str(link))
    before = _tree(proj_copy)
    for flag in ("--json", "--report", "--markdown-out"):
        rc, _o, err = run_cli(["check", str(proj_copy / "demo555.eprj3"), "--offline", flag, str(link)])
        assert rc == 2 and "输出路径冲突" in err
    assert _tree(proj_copy) == before and os.path.islink(str(link))


# ------------------------------------------------------------------ 工程内符号链接指向工程外（Codex R2 必改 2）
@pytest.fixture
def symlinked(proj_copy, tmp_path):
    """proj/audit.md -> outside/target.md（真实符号链接，目标已存在）。"""
    outside = tmp_path / "outside"
    outside.mkdir()
    target = outside / "target.md"
    target.write_bytes(b"outside file, keep me\n")
    link = proj_copy / "audit.md"
    os.symlink(str(target), str(link))
    return {"proj": proj_copy, "outside": outside, "target": target, "link": link}


def _assert_symlink_untouched(s, before_proj, before_out):
    assert os.path.islink(str(s["link"])) and os.readlink(str(s["link"])) == str(s["target"])
    assert s["target"].read_bytes() == b"outside file, keep me\n"
    assert _tree(s["outside"]) == before_out                       # 外部目录没多文件
    assert sorted(os.listdir(str(s["proj"]))) == before_proj       # 工程目录没多文件（含临时文件）


def test_markdown_out_via_project_symlink_to_outside_refused(symlinked):
    """os.replace 换掉的是工程目录里的链接本身，所以这条必须拦，不能因为链接指向工程外就放行。"""
    s = symlinked
    before_proj, before_out = sorted(os.listdir(str(s["proj"]))), _tree(s["outside"])
    rc, out, err = run_cli(["check", str(s["proj"] / "demo555.eprj3"), "--offline", "--markdown-out", str(s["link"])])
    assert rc == 2 and out == ""
    assert "输出路径冲突" in err and "--markdown-out" in err and "没有写任何文件" in err
    _assert_symlink_untouched(s, before_proj, before_out)


def test_markdown_out_via_dangling_project_symlink_refused(proj_copy, tmp_path):
    link = proj_copy / "audit.md"
    os.symlink(str(tmp_path / "nowhere" / "target.md"), str(link))
    rc, _o, err = run_cli(["check", str(proj_copy / "demo555.eprj3"), "--offline", "--markdown-out", str(link)])
    assert rc == 2 and "输出路径冲突" in err
    assert os.path.islink(str(link)) and not (tmp_path / "nowhere").exists()


@pytest.mark.parametrize("flags", [("--report", "--json"), ("--json", "--report"), ("--report", "--markdown-out"),
                                   ("--markdown-out", "--json")])
def test_symlink_and_its_target_as_two_outputs_refused(symlinked, flags):
    """一个输出走符号链接、另一个走链接指向的原名：算撞车，两个都不写。"""
    s = symlinked
    before_proj, before_out = sorted(os.listdir(str(s["proj"]))), _tree(s["outside"])
    rc, out, err = run_cli(["check", str(s["proj"] / "demo555.eprj3"), "--offline",
                            flags[0], str(s["link"]), flags[1], str(s["target"])])
    assert rc == 2 and out == "" and "输出路径冲突" in err and "没有写任何文件" in err
    _assert_symlink_untouched(s, before_proj, before_out)


def test_outside_symlink_and_its_target_as_two_outputs_refused(tmp_path):
    """链接和目标都在工程外，同样算撞车。"""
    o = tmp_path / "o"
    o.mkdir()
    (o / "target.md").write_bytes(b"keep\n")
    os.symlink(str(o / "target.md"), str(o / "link.md"))
    rc, _o, err = run_cli(["check", DEMO555, "--offline", "--report", str(o / "link.md"),
                           "--markdown-out", str(o / "target.md")])
    assert rc == 2 and "输出路径冲突" in err
    assert os.path.islink(str(o / "link.md")) and (o / "target.md").read_bytes() == b"keep\n"
    assert sorted(os.listdir(str(o))) == ["link.md", "target.md"]


def test_write_through_symlinked_parent_dir_lands_in_real_dir(tmp_path):
    """正常用法不受影响：父目录是符号链接时照常写，临时文件不残留。"""
    real = tmp_path / "real"
    real.mkdir()
    os.symlink(str(real), str(tmp_path / "alias"))
    rc, _o, _e = run_cli(["check", DEMO555, "--offline", "--markdown-out", str(tmp_path / "alias" / "a.md")])
    assert rc == 0 and sorted(os.listdir(str(real))) == ["a.md"]


# ------------------------------------------------------------------ 退出码优先级：1 先于 10
@pytest.mark.parametrize("extra,expected", [([], 1), (["--fail-on", "error"], 1), (["--fail-on", "warn"], 1),
                                            (["--fail-on", "never"], 10)])
def test_d05_fault_plus_netlist_mismatch_exit_priority(tmp_path, extra, expected):
    """D05 故障（R01 ERROR）+ 客户端网表不一致：先判 --fail-on（命中 → 1），没命中才轮到 10。"""
    proj = faulty_copy(tmp_path, "D05")
    golden = open(GOLDEN_NET, encoding="utf8").read()
    jp, ap = tmp_path / "r.json", tmp_path / "audit.md"
    rc, _o, err = run_cli(["check", proj, "--json", str(jp), "--markdown-out", str(ap)] + extra,
                          FakeLceda(netlist=golden.replace("\nCC1 \n", "\nCC1X \n", 1)))
    rep = json.loads(jp.read_text(encoding="utf8"))
    assert rep["summary"]["errors"] >= 1 and ("R01", "ERROR") in {(f["rule"], f["severity"]) for f in rep["findings"]}
    assert rep["crosscheck"]["match"] is False                      # 两个条件同时成立
    assert rc == expected
    assert ("退出码 10" in err) == (expected == 10)                  # 返回 1 时不喊 10
    md = ap.read_text(encoding="utf8")
    assert "**不一致，本报告结果仅供参考**" in md and "### E1 · [R01]" in md   # 两种退出码下报告都如实写了不一致


# ------------------------------------------------------------------ 转义
@pytest.mark.parametrize("raw,expected", [
    ("A|B", "A\\|B"), ("`x`", "\\`x\\`"), ("a\nb", "a b"), ("a\r\n\tb", "a b"), ("VCC_3V3", "VCC\\_3V3"),
    ("**b**", "\\*\\*b\\*\\*"), ("<b>&amp;", "&lt;b&gt;&amp;amp;"), ("a\\|b", "a\\\\\\|b"), ("[x](y)", "\\[x\\](y)"),
    ("# h", "\\# h"), (None, ""), (5, "5"), ("  D+  ", "D+"),
])
def test_md_escape(raw, expected):
    assert md_escape(raw) == expected


def _nasty_report():
    ir = make_ir([part("U|1", ["1:VCC", "2:GND"], title="IC"), res("R`1")],
                 {"NET|A": ["U|1.1", "R`1.1"], "GND": ["U|1.2", "R`1.2"]}, name="proj|`x`")
    ir.notes.append("提示里也有 | 和 `反引号`\n还换了行")
    findings = [
        Finding("R09", "ERROR", "标题 | 带竖线 `和反引号`", "根因：网络 NET|A 上 `U|1` 短路\n第二行 | 还有",
                refs=["U|1", "R`1"], nets=["NET|A", "A`B|C"], suggestion="把 `R`1` 换成 5.1k | 或者删掉\n| 假表格行 |"),
        Finding("R08", "WARN", "| 开头就是竖线", "```\n围栏代码\n```", refs=["R`1"], nets=[], suggestion=""),
        Finding("R99", "INFO", "未来的 INFO 级 | 提示", "<script>alert(1)</script>", refs=[], nets=["X|Y"]),
    ]
    return build_report(ir, findings, ["R08", "R09"], "offline", source="/tmp/a|b/`c`.eprj3")


def test_pipes_and_backticks_cannot_break_tables_or_structure():
    rep = _nasty_report()
    md = to_audit_markdown(rep)
    assert_tables_intact(md)
    # 表格行数 = 表头/分隔/内容的固定行数，没有被换行或竖线凭空多造出一行
    rows = [ln for ln, _n in table_rows(md)]
    assert len(rows) == (2 + 3) + (2 + 8) + (2 + 1) * 3
    assert all(n == 6 for ln, n in table_rows(md) if re.match(r"^\| [EWI]\d+ \|", ln))
    # 没有任何未转义的反引号、没有原样的 HTML 标签、没有被伪造出来的标题或表格行
    assert not re.search(r"(?<!\\)`", md)
    assert "<script>" not in md and "&lt;script&gt;" in md
    headings = [ln for ln in md.split("\n") if ln.startswith("#")]
    assert len([h for h in headings if h.startswith("## ")]) == 6        # 摘要/数据来源/ERROR/WARN/INFO/抽取提示
    assert len([h for h in headings if h.startswith("### ")]) == 3
    assert not any(ln.startswith("```") for ln in md.split("\n"))
    # 内容还在，只是被转义了
    assert "NET\\|A" in md and "U\\|1" in md and "R\\`1" in md and "A\\`B\\|C" in md
    assert md.startswith("# 出板前哨审计报告：proj\\|\\`x\\`\n")
    assert "/tmp/a\\|b/\\`c\\`.eprj3" in md


def test_info_group_comes_last_and_counts_match():
    rep = _nasty_report()
    md = to_audit_markdown(rep)
    assert md.index("## ERROR · ") < md.index("## WARN · ") < md.index("## INFO · ") < md.index("## 抽取提示")
    assert (summary_count(md, "ERROR"), summary_count(md, "WARN"), summary_count(md, "INFO")) == (1, 1, 1)
    assert section_count(md, "INFO") == 1 and "### I1 · [R99]" in md
    assert severity_counts(rep) == {"ERROR": 1, "WARN": 1, "INFO": 1}
    assert rep["summary"]["errors"] == 1 and rep["summary"]["warnings"] == 1      # JSON 的口径没被 INFO 搅动
    assert "修复建议**：规则没有给出具体改法" in md                                  # 没有建议时如实说没有


def test_unknown_severity_is_never_dropped():
    rep = _nasty_report()
    rep["findings"].append({"rule": "R08", "severity": "NOTE", "title": "奇怪级别", "message": "m",
                            "refs": [], "nets": [], "suggestion": "", "evidence": {}})
    md = to_audit_markdown(rep)
    assert summary_count(md, "INFO") == 2 and "奇怪级别" in md


def test_audit_markdown_is_pure_and_deterministic():
    rep = _nasty_report()
    snap = json.dumps(rep, ensure_ascii=False, sort_keys=True)
    assert to_audit_markdown(rep) == to_audit_markdown(rep)
    assert json.dumps(rep, ensure_ascii=False, sort_keys=True) == snap      # 不改传进来的报告
    assert to_markdown(rep)                                                   # 老格式照常能出
