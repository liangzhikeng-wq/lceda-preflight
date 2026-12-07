"""R01–R13：每条规则至少 1 个正例（该报）+ 1 个反例（不该报）。"""
import os

import pytest

from irkit import cap, make_ir, part, res
from lceda_preflight import rules
from lceda_preflight.rules import RULES, run_rules

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def hits(ir, rid, severity=None):
    f, _ran = run_rules(ir, {rid})
    return [x for x in f if severity is None or x.severity == severity]


def titles(fs):
    return " | ".join(x.title for x in fs)


# ------------------------------------------------------------------ 登记表
def test_all_thirteen_rules_registered():
    assert list(RULES) == ["R%02d" % i for i in range(1, 14)]
    for spec in RULES.values():
        assert spec.source and spec.name and spec.severity in ("ERROR", "WARN")


def test_catalog_documents_every_rule():
    text = open(os.path.join(ROOT, "docs", "RULES_CATALOG.md"), encoding="utf8").read()
    for rid, spec in RULES.items():
        assert "## %s" % rid in text, "RULES_CATALOG.md 缺少 %s" % rid
    assert text.count("依据") >= 13 and "ERROR" in text and "WARN" in text


def test_rule_crash_is_isolated(monkeypatch):
    spec = RULES["R03"]
    monkeypatch.setattr(spec, "func", lambda ir: 1 / 0)
    f, ran = run_rules(make_ir([], {}))
    assert "R03" in ran and len(ran) == 13
    crashed = [x for x in f if x.rule == "R03"]
    assert len(crashed) == 1 and crashed[0].severity == "WARN" and crashed[0].evidence["internal_error"]


# ------------------------------------------------------------------ R01
def _typec():
    return part("J1", ["A5:CC1", "B5:CC2", "A1:GND"], title="TYPE-C-31-M-12")


def test_r01_good_pulldowns_clean():
    ir = make_ir([_typec(), res("R1", "5.1kΩ"), res("R2", "5.1k")],
                 {"CC1": ["J1.A5", "R1.1"], "CC2": ["J1.B5", "R2.1"], "GND": ["J1.A1", "R1.2", "R2.2"]})
    assert hits(ir, "R01") == []


def test_r01_missing_pulldown_is_error():
    ir = make_ir([_typec(), res("R2", "5.1k"), part("TP1", ["1:1"])],
                 {"CC1": ["J1.A5", "TP1.1"], "CC2": ["J1.B5", "R2.1"], "GND": ["J1.A1", "R2.2"]})
    f = hits(ir, "R01", "ERROR")
    assert len(f) == 1 and "CC1" in f[0].title and "缺" in f[0].title


def test_r01_wrong_value_is_error():
    ir = make_ir([_typec(), res("R1", "10k"), res("R2", "5.1k")],
                 {"CC1": ["J1.A5", "R1.1"], "CC2": ["J1.B5", "R2.1"], "GND": ["J1.A1", "R1.2", "R2.2"]})
    f = hits(ir, "R01", "ERROR")
    assert [x.refs[0] for x in f] == ["R1"]


def test_r01_cc1_cc2_shorted_is_error():
    ir = make_ir([_typec(), res("R1", "5.1k")],
                 {"CC": ["J1.A5", "J1.B5", "R1.1"], "GND": ["J1.A1", "R1.2"]})
    assert "同一网络" in titles(hits(ir, "R01", "ERROR"))


def test_r01_floating_cc_is_error():
    ir = make_ir([_typec(), res("R2", "5.1k")], {"CC2": ["J1.B5", "R2.1"], "GND": ["J1.A1", "R2.2"]})
    assert "悬空" in titles(hits(ir, "R01", "ERROR"))


def test_r01_pd_controller_or_source_pullup_not_flagged():
    ir = make_ir([_typec(), part("U2", ["1:CC1", "2:CC2"], title="PD-CTRL"),
                  res("R1", "5.1k"), res("R9", "56k")],
                 {"CC1": ["J1.A5", "U2.1"], "CC2": ["J1.B5", "R9.1"], "VBUS": ["R9.2"], "GND": ["J1.A1", "R1.2"]})
    assert hits(ir, "R01") == []


# ------------------------------------------------------------------ R02
def _usb(ref="J1"):
    return part(ref, ["A6:DP1", "B6:DP2", "A7:DN1", "B7:DN2"], title="TYPE-C")


def _sink(ref="U3", d="D+", n="D-"):
    return part(ref, ["1:" + d, "2:" + n])


def test_r02_all_floating_power_only_is_silent():
    assert hits(make_ir([_usb()], {}), "R02") == []


def test_r02_good_pair_clean():
    ir = make_ir([_usb(), _sink()], {"DP": ["J1.A6", "J1.B6", "U3.1"], "DN": ["J1.A7", "J1.B7", "U3.2"]})
    assert hits(ir, "R02") == []


def test_r02_only_one_of_pair_is_error():
    ir = make_ir([_usb(), _sink()], {"DP": ["J1.A6", "J1.B6", "U3.1"]})
    assert "只接了差分线的一根" in titles(hits(ir, "R02", "ERROR"))


def test_r02_dp_dn_short_is_error():
    ir = make_ir([_usb(), _sink()], {"X": ["J1.A6", "J1.A7", "U3.1"]})
    assert "短路" in titles(hits(ir, "R02", "ERROR"))


def test_r02_one_orientation_only_is_warn():
    ir = make_ir([_usb(), _sink()], {"DP": ["J1.A6", "U3.1"], "DN": ["J1.A7", "J1.B7", "U3.2"]})
    f = hits(ir, "R02", "WARN")
    assert f and "D+" in f[0].title


def test_r02_far_end_mismatch_is_error():
    ir = make_ir([_usb(), _sink(), part("U4", ["1:X"])],
                 {"DP": ["J1.A6", "J1.B6", "U3.1"], "DN": ["J1.A7", "J1.B7", "U4.1"]})
    assert "去向不一致" in titles(hits(ir, "R02", "ERROR"))


# ------------------------------------------------------------------ R03
def _ic():
    return part("U1", ["1:VCC", "2:GND", "3:OUT"], title="SOMEIC")


def test_r03_missing_decoupling_is_warn():
    ir = make_ir([_ic(), res("R1")], {"VCC": ["U1.1", "R1.1"], "GND": ["U1.2", "R1.2"]})
    f = hits(ir, "R03", "WARN")
    assert len(f) == 1 and f[0].nets == ["VCC"]


def test_r03_tiny_cap_does_not_count():
    ir = make_ir([_ic(), cap("C1", "10pF")], {"VCC": ["U1.1", "C1.1"], "GND": ["U1.2", "C1.2"]})
    assert len(hits(ir, "R03")) == 1


def test_r03_with_cap_clean():
    ir = make_ir([_ic(), cap("C1", "100nF")], {"VCC": ["U1.1", "C1.1"], "GND": ["U1.2", "C1.2"]})
    assert hits(ir, "R03") == []


# ------------------------------------------------------------------ R04
def _ldo():
    return part("U2", ["1:GND", "2:VOUT", "3:VIN"], title="AMS1117-3.3")


def test_r04_good_caps_clean():
    ir = make_ir([_ldo(), cap("C1", "10uF"), cap("C2", "22uF")],
                 {"VIN": ["U2.3", "C1.1"], "VOUT": ["U2.2", "C2.1"], "GND": ["U2.1", "C1.2", "C2.2"]})
    assert hits(ir, "R04") == []


def test_r04_missing_output_cap_is_error_missing_input_is_warn():
    ir = make_ir([_ldo(), res("R1")], {"VIN": ["U2.3", "R1.1"], "VOUT": ["U2.2", "R1.2"], "GND": ["U2.1"]})
    assert "输出" in titles(hits(ir, "R04", "ERROR"))
    assert "输入" in titles(hits(ir, "R04", "WARN"))


def test_r04_small_output_cap_is_warn():
    ir = make_ir([_ldo(), cap("C1", "10uF"), cap("C2", "100nF")],
                 {"VIN": ["U2.3", "C1.1"], "VOUT": ["U2.2", "C2.1"], "GND": ["U2.1", "C1.2", "C2.2"]})
    f = hits(ir, "R04")
    assert [x.severity for x in f] == ["WARN"] and "偏小" in f[0].title


def test_r04_non_regulator_ignored():
    ir = make_ir([part("U9", ["1:GND", "2:OUT", "3:TRIG"], title="NE555")], {"OUT": ["U9.2"]})
    assert hits(ir, "R04") == []


# ------------------------------------------------------------------ R05
def _led():
    return part("D1", ["1:A", "2:K"], title="LED-0603", **{"Illumination Color": "红"})


def test_r05_direct_to_rails_is_error():
    ir = make_ir([_led()], {"5V": ["D1.1"], "GND": ["D1.2"]})
    f = hits(ir, "R05", "ERROR")
    assert len(f) == 1 and f[0].refs == ["D1"]


def test_r05_with_resistor_clean():
    ir = make_ir([_led(), res("R1", "1k")], {"5V": ["R1.1"], "N1": ["R1.2", "D1.1"], "GND": ["D1.2"]})
    assert hits(ir, "R05") == []


def test_r05_overcurrent_is_warn():
    ir = make_ir([_led(), res("R1", "10")], {"5V": ["R1.1"], "N1": ["R1.2", "D1.1"], "GND": ["D1.2"]})
    f = hits(ir, "R05", "WARN")
    assert len(f) == 1 and "偏小" in f[0].title


def test_r05_gpio_direct_drive_is_warn():
    ir = make_ir([_led(), part("U1", ["1:IO"])], {"LEDA": ["D1.1", "U1.1"], "GND": ["D1.2"]})
    assert len(hits(ir, "R05", "WARN")) == 1 and hits(ir, "R05", "ERROR") == []


def test_r05_ignores_non_led_diode():
    d = part("D1", ["1:A", "2:K"], title="ESD-TVS")
    assert hits(make_ir([d], {"5V": ["D1.1"], "GND": ["D1.2"]}), "R05") == []


# ------------------------------------------------------------------ R06
def _i2c_pair():
    return [part("U1", ["1:SDA", "2:SCL"], title="MCU-X"), part("U2", ["1:SDA", "2:SCL"], title="SENSOR")]


def test_r06_no_pullup_is_error_for_both_lines():
    ir = make_ir(_i2c_pair(), {"SDA": ["U1.1", "U2.1"], "SCL": ["U1.2", "U2.2"]})
    assert len(hits(ir, "R06", "ERROR")) == 2


def test_r06_with_pullups_clean():
    ir = make_ir(_i2c_pair() + [res("R1", "4.7k"), res("R2", "4.7k")],
                 {"SDA": ["U1.1", "U2.1", "R1.1"], "SCL": ["U1.2", "U2.2", "R2.1"], "3V3": ["R1.2", "R2.2"]})
    assert hits(ir, "R06") == []


def test_r06_unusual_pullup_value_is_warn():
    ir = make_ir(_i2c_pair() + [res("R1", "220"), res("R2", "4.7k")],
                 {"SDA": ["U1.1", "U2.1", "R1.1"], "SCL": ["U1.2", "U2.2", "R2.1"], "3V3": ["R1.2", "R2.2"]})
    f = hits(ir, "R06")
    assert [x.severity for x in f] == ["WARN"] and f[0].refs == ["R1"]


def test_r06_detects_by_pin_name_and_skips_connector():
    ir = make_ir(_i2c_pair(), {"BUSA": ["U1.1", "U2.1"]})
    assert len(hits(ir, "R06", "ERROR")) == 1
    ir2 = make_ir([_i2c_pair()[0], part("J5", ["1:SDA"])], {"SDA": ["U1.1", "J5.1"]})
    assert hits(ir2, "R06") == []


# ------------------------------------------------------------------ R07
def _stm():
    return part("U1", ["1:NRST", "2:BOOT0", "3:PA0"], title="STM32F103C8T6")


def test_r07_floating_reset_and_boot0_are_errors():
    ir = make_ir([_stm()], {})
    f = hits(ir, "R07", "ERROR")
    assert {x.title.split()[1] for x in f} == {"NRST", "BOOT0"}


def test_r07_single_pin_net_counts_as_floating():
    ir = make_ir([_stm()], {"RST": ["U1.1"]})
    assert any("NRST" in x.title for x in hits(ir, "R07", "ERROR"))


def test_r07_proper_wiring_clean():
    ir = make_ir([_stm(), res("R1"), res("R2")],
                 {"NRST": ["U1.1", "R1.1"], "3V3": ["R1.2"], "BOOT0": ["U1.2", "R2.1"], "GND": ["R2.2"]})
    assert hits(ir, "R07") == []


def test_r07_reset_with_only_capacitor_is_warn():
    ir = make_ir([_stm(), cap("C1"), res("R2")],
                 {"NRST": ["U1.1", "C1.1"], "GND": ["C1.2", "R2.2"], "BOOT0": ["U1.2", "R2.1"]})
    f = hits(ir, "R07")
    assert [x.severity for x in f] == ["WARN"]


def test_r07_esp32_io0_floating_is_warn_not_error():
    esp = part("U1", ["1:EN", "2:IO0"], title="ESP32-WROOM-32E")
    ir = make_ir([esp, res("R1")], {"EN": ["U1.1", "R1.1"], "3V3": ["R1.2"]})
    f = hits(ir, "R07")
    assert [x.severity for x in f] == ["WARN"] and "IO0" in f[0].title


def test_r07_non_mcu_with_rst_pin_ignored():
    assert hits(make_ir([part("U2", ["1:RST"], title="NE555")], {}), "R07") == []


# ------------------------------------------------------------------ R08
def test_r08_floating_ic_pin_is_warn_nc_and_connector_ignored():
    u = part("U1", ["1:VCC", "2:GND", "3:NC", "4:FOO"], title="SOMEIC")
    j = part("J1", ["1:1", "2:2"], title="HDR")
    ir = make_ir([u, j, res("R1")], {"VCC": ["U1.1", "R1.1"], "GND": ["U1.2", "R1.2"]})
    f = hits(ir, "R08")
    assert len(f) == 1 and f[0].refs == ["U1"] and "4" in f[0].title


def test_r08_single_ended_net_is_warn():
    ir = make_ir([res("R1"), res("R2")], {"A": ["R1.1", "R2.1"], "B": ["R1.2"], "C": ["R2.2"]})
    f = hits(ir, "R08", "WARN")
    assert sorted(x.nets[0] for x in f) == ["B", "C"]


def test_r08_clean_circuit():
    ir = make_ir([res("R1"), res("R2")], {"A": ["R1.1", "R2.1"], "B": ["R1.2", "R2.2"]})
    assert hits(ir, "R08") == []


# ------------------------------------------------------------------ R09
def test_r09_alias_power_ground_is_error():
    ir = make_ir([], {})
    ir.alias_conflicts.append({"net": "GND", "names": ["GND", "VCC"], "pins": ["U1-1"]})
    f = hits(ir, "R09", "ERROR")
    assert len(f) == 1 and "电源与地" in f[0].title


def test_r09_alias_different_rails_is_error_same_rail_names_warn():
    ir = make_ir([], {})
    ir.alias_conflicts.append({"net": "3V3", "names": ["3V3", "5V"], "pins": []})
    ir.alias_conflicts.append({"net": "VCC", "names": ["VCC", "VDD"], "pins": []})
    sev = sorted(x.severity for x in hits(ir, "R09"))
    assert sev == ["ERROR", "WARN"]


def test_r09_vcc_and_gnd_pins_on_one_net_is_error():
    ir = make_ir([part("U1", ["1:VCC"]), part("U2", ["1:GND"])], {"X": ["U1.1", "U2.1"]})
    assert "同时有电源脚和地脚" in titles(hits(ir, "R09", "ERROR"))


def test_r09_passive_shorted_is_warn():
    ir = make_ir([cap("C1")], {"N": ["C1.1", "C1.2"]})
    assert [x.severity for x in hits(ir, "R09")] == ["WARN"]


def test_r09_normal_circuit_clean():
    ir = make_ir([part("U1", ["1:VCC", "2:GND"]), cap("C1")],
                 {"VCC": ["U1.1", "C1.1"], "GND": ["U1.2", "C1.2"]})
    assert hits(ir, "R09") == []


# ------------------------------------------------------------------ R10
def _vcap(rating):
    return cap("C1", "10uF", **{"Voltage Rating": rating})


def test_r10_rating_below_explicit_rail_is_error():
    ir = make_ir([_vcap("3V")], {"5V": ["C1.1"], "GND": ["C1.2"]})
    assert len(hits(ir, "R10", "ERROR")) == 1


def test_r10_thin_margin_is_warn():
    ir = make_ir([_vcap("6.3V")], {"5V": ["C1.1"], "GND": ["C1.2"]})
    assert [x.severity for x in hits(ir, "R10")] == ["WARN"]


def test_r10_enough_margin_clean():
    ir = make_ir([_vcap("16V")], {"5V": ["C1.1"], "GND": ["C1.2"]})
    assert hits(ir, "R10") == []


def test_r10_guessed_vbus_rail_never_errors():
    ir = make_ir([_vcap("4V")], {"VBUS": ["C1.1"], "GND": ["C1.2"]})
    assert [x.severity for x in hits(ir, "R10")] == ["WARN"]


def test_r10_ic_supply_range():
    u = part("U1", ["1:VCC"], title="X", **{"Voltage - Supply": "3V~5.5V"})
    assert "上限" in titles(hits(make_ir([u], {"12V": ["U1.1"]}), "R10", "ERROR"))
    assert "下限" in titles(hits(make_ir([u], {"1V8": ["U1.1"]}), "R10", "WARN"))
    assert hits(make_ir([u], {"3V3": ["U1.1"]}), "R10") == []


# ------------------------------------------------------------------ R11
def _xtal(**kw):
    return part("Y1", ["1:1", "2:2"], title="Crystal 8MHz", **{"Load Capacitance": "12pF", **kw})


def _xnets(extra=None):
    n = {"X1": ["Y1.1", "U1.1"], "X2": ["Y1.2", "U1.2"]}
    n.update(extra or {})
    return n


def _mcu_osc():
    return part("U1", ["1:OSC_IN", "2:OSC_OUT"], title="MCU")


def test_r11_correct_caps_clean():
    ir = make_ir([_xtal(), _mcu_osc(), cap("C1", "18pF"), cap("C2", "18pF")],
                 _xnets({"X1": ["Y1.1", "U1.1", "C1.1"], "X2": ["Y1.2", "U1.2", "C2.1"], "GND": ["C1.2", "C2.2"]}))
    assert hits(ir, "R11") == []


def test_r11_no_load_caps_is_error():
    ir = make_ir([_xtal(), _mcu_osc()], _xnets())
    f = hits(ir, "R11", "ERROR")
    assert len(f) == 1 and "18" in f[0].suggestion


def test_r11_one_side_missing_is_warn():
    ir = make_ir([_xtal(), _mcu_osc(), cap("C1", "18pF")],
                 _xnets({"X1": ["Y1.1", "U1.1", "C1.1"], "GND": ["C1.2"]}))
    assert [x.severity for x in hits(ir, "R11")] == ["WARN"]


def test_r11_mismatched_or_off_spec_caps_are_warn():
    ir = make_ir([_xtal(), _mcu_osc(), cap("C1", "18pF"), cap("C2", "33pF")],
                 _xnets({"X1": ["Y1.1", "U1.1", "C1.1"], "X2": ["Y1.2", "U1.2", "C2.1"], "GND": ["C1.2", "C2.2"]}))
    assert hits(ir, "R11", "WARN") and not hits(ir, "R11", "ERROR")
    ir2 = make_ir([_xtal(), _mcu_osc(), cap("C1", "100pF"), cap("C2", "100pF")],
                  _xnets({"X1": ["Y1.1", "U1.1", "C1.1"], "X2": ["Y1.2", "U1.2", "C2.1"], "GND": ["C1.2", "C2.2"]}))
    assert "不匹配" in titles(hits(ir2, "R11", "WARN"))


def test_r11_active_oscillator_ignored():
    osc = part("Y1", ["1:1", "2:2"], title="Active Oscillator 8MHz")
    assert hits(make_ir([osc, _mcu_osc()], _xnets()), "R11") == []


# ------------------------------------------------------------------ R12
def test_r12_missing_footprint_is_error():
    ir = make_ir([res("R1", **{"Footprint": ""})], {})
    f = hits(ir, "R12", "ERROR")
    assert len(f) == 1 and f[0].refs == ["R1"]


def test_r12_missing_or_malformed_lcsc_is_warn():
    ir = make_ir([res("R1", **{"Supplier Part": ""}), res("R2", **{"Supplier Part": "XYZ"})], {})
    f = hits(ir, "R12", "WARN")
    assert sorted(x.refs[0] for x in f) == ["R1", "R2"]


def test_r12_excluded_parts_and_complete_parts_clean():
    ir = make_ir([res("R1"),
                  part("TP1", ["1:1"], **{"Footprint": "", "Supplier Part": "", "Add into BOM": "no", "Convert to PCB": "no"})],
                 {})
    assert hits(ir, "R12") == []
