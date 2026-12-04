"""真客户端联机测试（`make test-extract`）。没装/没连上客户端就跳过，不算失败。"""
import io
import json

import pytest

from conftest import DEMO555
from lceda_preflight import cli
from lceda_preflight.cli_bridge import LcedaClient, tree_hashes
from lceda_preflight.errors import EnvError
from lceda_preflight.ir import project_dir

pytestmark = pytest.mark.live


def _client():
    c = LcedaClient()
    try:
        c.ensure()
    except EnvError as e:
        pytest.skip("无可用 lceda-pro 客户端：%s" % e)
    return c


def test_live_online_check_demo555(tmp_path):
    c = _client()
    before = tree_hashes(project_dir(DEMO555))
    jp = tmp_path / "r.json"
    out, err = io.StringIO(), io.StringIO()
    rc = cli.main(["check", DEMO555, "--json", str(jp)], client=c, out=out, err=err)
    assert rc == 0, err.getvalue()
    rep = json.loads(jp.read_text(encoding="utf8"))
    assert rep["mode"] == "online" and rep["crosscheck"]["match"]
    assert rep["summary"]["nets"] == 18 and rep["summary"]["pins_connected"] == 66 and rep["summary"]["errors"] == 0
    assert tree_hashes(project_dir(DEMO555)) == before
