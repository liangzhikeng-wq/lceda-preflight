"""真机参考工程实测暴露的 3 处真实规则边界修复单测（正例 + 反例）。

1. helpers.parse_range：立创器件库常用全角分号/逗号列出多档供电电压（如 CH340C '3.3V；5V'）
2. R09 r09_rail_short：模组电源脚叫 3V3/5V（如 ESP32-C3-MINI-1）与 GND 脚同网短路
3. R13 r13_pair_short：通用 GPIO 复用 I²C 时通过网络别名把同总线 SDA 与 SCL 短接
"""
import pytest

from irkit import make_ir, part
from lceda_preflight.rules import run_rules
from lceda_preflight.rules.helpers import parse_range


def hits(ir, rule_id, sev=None):
    fs, _ = run_rules(ir, only={rule_id})
    return [f for f in fs if sev is None or f.severity == sev]


# ------------------------------------------------------------------ 1. parse_range
@pytest.mark.parametrize("raw,want", [
    ("3.3V；5V", (3.3, 5.0)),
    ("5V；3.3V", (3.3, 5.0)),
    ("3.3V, 5V", (3.3, 5.0)),
    ("1.8V/3.3V/5V", (1.8, 5.0)),
    ("1.8V~3.3V/5V", (1.8, 5.0)),
    ("2V~3.6V", (2.0, 3.6)),
    ("5V~3.3V", (3.3, 5.0)),
    ("6V", (6.0, 6.0)),
    ("3.3V (typ, nominal)", (3.3, 3.3)),
    ("5V（典型，额定）", (5.0, 5.0)),
])
def test_parse_range_accepts_lcsc_discrete_and_range_formats(raw, want):
    assert parse_range(raw) == want


@pytest.mark.parametrize("raw", ["", None, "3.3V；abc", "3.3V;;5V", "3.3V/", "/5V", "invalid", "3V~abc"])
def test_parse_range_rejects_malformed(raw):
    assert parse_range(raw) is None


def test_r10_ch340_discrete_and_parenthetical_supply_range():
    u = part("U1", ["16:VCC", "1:GND"], title="CH340C", **{"Voltage - Supply": "3.3V；5V"})
    assert len(hits(make_ir([u], {"12V": ["U1.16"], "GND": ["U1.1"]}), "R10", "ERROR")) == 1
    assert hits(make_ir([u], {"5V": ["U1.16"], "GND": ["U1.1"]}), "R10") == []
    assert hits(make_ir([u], {"3V3": ["U1.16"], "GND": ["U1.1"]}), "R10") == []
    assert len(hits(make_ir([u], {"1V8": ["U1.16"], "GND": ["U1.1"]}), "R10", "WARN")) == 1
    u_note = part("U2", ["1:VCC", "2:GND"], title="IC", **{"Voltage - Supply": "3.3V (typ, nominal)"})
    assert len(hits(make_ir([u_note], {"12V": ["U2.1"], "GND": ["U2.2"]}), "R10", "ERROR")) == 1


# ------------------------------------------------------------------ 2. R09 3V3/5V/VSYS power pin
@pytest.mark.parametrize("pin_name", ["3V3", "5V", "AVDD", "DVDD", "VSYS"])
def test_r09_catches_expanded_ic_power_pins_shorted_to_gnd(pin_name):
    u = part("U1", ["1:GND", f"3:{pin_name}"], title="Module")
    assert len(hits(make_ir([u], {"NET1": ["U1.1", "U1.3"]}), "R09", "ERROR")) == 1
    assert hits(make_ir([u], {"3V3": ["U1.3"], "GND": ["U1.1"]}), "R09") == []
    j = part("J1", ["1:GND", f"2:{pin_name}"], title="Header")
    assert hits(make_ir([j], {"NET1": ["J1.1", "J1.2"]}), "R09") == []


# ------------------------------------------------------------------ 3. R13 I2C net-alias short
def test_r13_catches_i2c_net_alias_short_and_ignores_unrelated():
    u = part("U1", ["18:IO4", "19:IO5"], title="ESP32-C3")
    ir = make_ir([u], {"SDA": ["U1.18", "U1.19"]})
    ir.alias_conflicts.append({"names": ["SCL", "SDA"], "pins": ["U1-18", "U1-19"]})
    found = hits(ir, "R13", "ERROR")
    assert len(found) == 1 and set(found[0].nets) == {"SDA", "SCL"} and found[0].refs == ["U1"]

    # 带同通道前缀（I2C1_SDA / I2C1_SCL）命中；跨通道（SDA1 / SCL2）不误报
    ir2 = make_ir([u], {"I2C1_SDA": ["U1.18", "U1.19"]})
    ir2.alias_conflicts.append({"names": ["I2C1_SDA", "I2C1_SCL"], "pins": ["U1-18", "U1-19"]})
    assert len(hits(ir2, "R13", "ERROR")) == 1

    ir3 = make_ir([u], {"SDA1": ["U1.18", "U1.19"]})
    ir3.alias_conflicts.append({"names": ["SDA1", "SCL2"], "pins": ["U1-18", "U1-19"]})
    assert hits(ir3, "R13") == []

    # 已有引脚名 R13 命中时不重复报第二条
    u_i2c = part("U1", ["1:SDA", "2:SCL"], title="Sensor")
    ir4 = make_ir([u_i2c], {"SDA": ["U1.1", "U1.2"]})
    ir4.alias_conflicts.append({"names": ["SCL", "SDA"], "pins": ["U1-1", "U1-2"]})
    assert len(hits(ir4, "R13", "ERROR")) == 1
