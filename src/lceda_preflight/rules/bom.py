"""R12 封装与立创商城编号缺失。"""
import re

from . import ERROR, WARN, Finding, rule

_LCSC_RE = re.compile(r"^C\d{2,}$")
_NO = ("no", "false", "0", "n", "否", "不")


def _off(v):
    return str(v or "").strip().lower() in _NO


@rule("R12", "每个要上板的器件必须有封装；要出 BOM 的必须有立创商城编号", ERROR,
      "嘉立创 PCB 下单/SMT 流程：没有封装无法转 PCB；BOM 缺少 LCSC 编号（形如 C22765）则 SMT 无法自动匹配元件。"
      "属性 'Convert to PCB'/'Add into BOM' 为 no 的器件（如图框、测试点）不检查。")
def r12_footprint_lcsc(ir):
    out = []
    for c in ir.components.values():
        fp = (c.props.get("Footprint") or "").strip()
        lc = (c.props.get("Supplier Part") or "").strip()
        if not _off(c.props.get("Convert to PCB")) and not fp:
            out.append(Finding("R12", ERROR, "%s 缺封装" % c.ref,
                               "%s（%s）没有指定封装，转 PCB 时会丢失或报错。" % (c.ref, c.title or c.value or "未命名"),
                               refs=[c.ref], suggestion="在属性里为它选一个封装。"))
        if not _off(c.props.get("Add into BOM")):
            if not lc:
                out.append(Finding("R12", WARN, "%s 缺立创商城编号" % c.ref,
                                   "%s（%s）的 Supplier Part 为空，SMT 下单时 BOM 无法自动匹配。"
                                   % (c.ref, c.title or c.value or "未命名"), refs=[c.ref],
                                   suggestion="在元件库里选带 LCSC 编号的型号，或手填 C 开头的编号。"))
            elif not _LCSC_RE.match(lc):
                out.append(Finding("R12", WARN, "%s 的立创编号格式异常" % c.ref,
                                   "%s 的 Supplier Part “%s” 不像立创编号（应形如 C22765）。" % (c.ref, lc), refs=[c.ref]))
    return out
