"""从真实嘉立创EDA专业版导出参赛演示用高清原理图 PNG（docs/demo/），含 TC-02 补件前后与 TC-03 改阻值后对比图。"""
import base64
import io
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from lceda_preflight.cli import main as cli_main  # noqa: E402
from lceda_preflight.cli_bridge import LcedaClient  # noqa: E402

MUTATE_JS = os.path.join(ROOT, "bench", "fix", "mutate_copy.js")
DEMO_DIR = os.path.join(ROOT, "docs", "demo")

EXPORT_PNG_JS = """
const args = (typeof __CLI__ !== 'undefined' && __CLI__.args) || {};
await eda.dmt_Project.waitForReady();
let pages;
for (let i = 0; i < 150; i++) {
  pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
  if (Array.isArray(pages) && pages.length) break;
  await new Promise(r => setTimeout(r, 100));
}
const tab = await eda.dmt_EditorControl.openDocument(pages[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab);
await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
const file = await eda.sch_ManufactureData.getPngFile(args.name || 'sch', { width: 1600 });
const buf = new Uint8Array(await file.arrayBuffer());
let s = '';
for (let i = 0; i < buf.length; i += 0x8000) {
  s += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
}
return { name: file.name, size: file.size, b64: btoa(s) };
"""


def _export_one(client, proj_dir, out_png, js_path):
    manifest = next(fn for fn in sorted(os.listdir(proj_dir)) if fn.endswith(".eprj3"))
    sid = client.open_headless(os.path.join(proj_dir, manifest))
    try:
        res = client.invoke_file(sid, js_path, {"name": os.path.splitext(os.path.basename(out_png))[0]}, timeout_ms=120000)
        raw = base64.b64decode(res["b64"])
        with open(out_png, "wb") as f:
            f.write(raw)
        print("Exported %s (%d bytes)" % (out_png, len(raw)))
    finally:
        client.close(sid)
        client.close_all_mine()


def main():
    os.makedirs(DEMO_DIR, exist_ok=True)
    client = LcedaClient()
    client.ensure()
    tmp = tempfile.mkdtemp(prefix="preflight_screens_")
    js_path = os.path.join(tmp, "export_png.js")
    open(js_path, "w", encoding="utf-8").write(EXPORT_PNG_JS)

    try:
        # 1. TC-02 修复前（tp4056 删去 R1 CC1 下拉）
        tc02_before = os.path.join(tmp, "tc02_before")
        shutil.copytree(os.path.join(ROOT, "fixtures", "tp4056"), tc02_before)
        sid = client.open_headless(os.path.join(tc02_before, "tp4056.eprj3"))
        try:
            client.invoke_file(sid, MUTATE_JS, {"mutations": [{"op": "remove", "ref": "R1"}]}, timeout_ms=120000)
        finally:
            client.close(sid)
            client.close_all_mine()
        _export_one(client, tc02_before, os.path.join(DEMO_DIR, "tc02_before_missing_cc1.png"), js_path)

        # 2. TC-02 修复后（自动补 5.1kΩ R1 并连线）
        tc02_after = os.path.join(tmp, "tc02_after")
        rc = cli_main(["check", tc02_before, "--fix", "--fixed-out", tc02_after], client=client, out=io.StringIO(), err=io.StringIO())
        assert rc == 0, "TC-02 demo fix failed rc=%d" % rc
        _export_one(client, tc02_after, os.path.join(DEMO_DIR, "tc02_after_autofix_cc1.png"), js_path)

        # 3. TC-03 修复后（tp4056 满足 ≤500mA，R3 1.2kΩ → 2.4kΩ）
        tc03_orig = os.path.join(tmp, "tc03_orig")
        shutil.copytree(os.path.join(ROOT, "fixtures", "tp4056"), tc03_orig)
        tc03_after = os.path.join(tmp, "tc03_after")
        rc3 = cli_main(["check", tc03_orig, "--req", "充电电流≤500mA", "--fix", "--fixed-out", tc03_after],
                       client=client, out=io.StringIO(), err=io.StringIO())
        assert rc3 == 0, "TC-03 demo fix failed rc=%d" % rc3
        _export_one(client, tc03_after, os.path.join(DEMO_DIR, "tc03_after_r3_2k4.png"), js_path)

        # 4. esp32c3 与 stm32 真参考工程全景图
        for fx in ("esp32c3", "stm32"):
            cdir = os.path.join(tmp, fx)
            shutil.copytree(os.path.join(ROOT, "fixtures", fx), cdir)
            _export_one(client, cdir, os.path.join(DEMO_DIR, "fixture_%s.png" % fx), js_path)
    finally:
        client.close_all_mine()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
