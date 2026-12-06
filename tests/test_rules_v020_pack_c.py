"""v0.2.0 C 包：9 项 L1 规则补丁的正例（该报）/ 反例（不该报）/ 边界。

补丁编号沿用设计稿：①R01 5.1k 错接电源 ②R02 UD± 与接反 ③R03 电源脚名 ④R04 LDO 方向
⑤R05 限流必须真串联 ⑥R13 成对信号短路 ⑦R07 复位/启动脚接死 ⑧电源网名与电压解析 ⑨本文件。
每条用例只拼它要说明的那一小块电路，判定只看 run_rules 的真实输出，不 mock 规则。
"""
import pytest

from irkit import cap, make_ir, part, res
from lceda_preflight.rules import RULES, helpers, run_rules
from lceda_preflight.rules import usb as usb_rules


def hits(ir, rid, severity=None):
    f, _ran = run_rules(ir, {rid})
    return [x for x in f if severity is None or x.severity == severity]


def titled(fs, word):
    return [x for x in fs if word in x.title]


# ================================================================== ⑧ 电源网名 / 电压解析
@pytest.mark.parametrize("name", ["3V3", "+5V", "3.3V", "3V3_A", "3.3V_MCU", "USB_5V", "SYS_3V3", "VCC_3V3",
                                  "VDD3P3", "VPULL", "VPULLUP", "VIO", "VIO_1V8", "-12V", "5V_1"])
def test_p8_power_net_names_recognised(name):
    assert helpers.is_power_net(name)


@pytest.mark.parametrize("name", ["5V_EN", "EN_5V", "3V3_PG", "PG_3V3", "GND", "AGND", "SDA", "VPP_EN", "", None])
def test_p8_enable_like_signals_are_not_power_nets(name):
    assert not helpers.is_power_net(name)


# 复核必改④：白名单和电压解析共用一份信号词，带信号词的网两边都不认
_SIGNALISH = ["VCC_12V_EN", "3V3_EN", "EN_3V3", "5V_EN", "VCC_EN", "VDD_3V3_PG", "VIN_PGOOD", "VBUS_FLT", "VBUS_FAULT",
              "VBAT_SNS", "VIN_SENSE", "VOUT_FB", "VBUS_DET", "VBAT_MON", "VCC_CTRL", "3V3_RST", "VIO_SEL", "12V_PWM",
              "VBUS_INT", "5V_OK", "VBAT_STAT", "3V3_GOOD", "vcc_12v_en", "VCC-12V-EN", "USB_5V_EN"]


@pytest.mark.parametrize("name", _SIGNALISH)
def test_p8_signal_words_block_both_power_net_and_voltage(name):
    assert helpers.is_signal_like_net(name)
    assert not helpers.is_power_net(name)
    assert helpers.net_voltage(name) is None


@pytest.mark.parametrize("name", ["3V3", "VCC_3V3", "USB_5V", "VDD3P3_RTC", "VBUS", "VDD_SENSOR", "3V3_SENSOR", "VCC_ENET",
                                  "VDD_INTF", "5V_1"])
def test_p8_signal_words_only_match_whole_segments(name):
    """信号词按段比对：SENSOR 里的 SENS、ENET 里的 EN 不算。"""
    assert not helpers.is_signal_like_net(name) and helpers.is_power_net(name)


@pytest.mark.parametrize("name", ["5V_TX", "5VEN", "3V3_UART_RX", "12V_FOO", "LED_5V"])
def test_p8_voltage_is_never_read_from_a_non_power_net(name):
    """电压解析不能比白名单更宽：不是电源网的名字，哪怕里面写着 5V 也读不出电压。"""
    assert not helpers.is_power_net(name) and helpers.net_voltage(name) is None


@pytest.mark.parametrize("name,volts", [("12V_IN", 12.0), ("5V_OUT", 5.0), ("3V3_A", 3.3), ("3.3V_MCU", 3.3),
                                        ("5V_1", 5.0), ("-12V", 12.0), ("SYS_-5V", 5.0)])
def test_p8_tagged_rails_still_parse(name, volts):
    assert helpers.is_power_net(name) and helpers.net_voltage(name) == (volts, True)


@pytest.mark.parametrize("name,neg", [("-5V", True), ("-12V", True), ("SYS_-5V", True), ("A_-3.3V", True),
                                      ("5V", False), ("+5V", False), ("SYS_5V", False), ("VCC-5V", False),
                                      ("", False), (None, False)])
def test_p8_negative_net_detection(name, neg):
    assert helpers.is_negative_net(name) is neg


def test_p8_r10_enable_signal_named_after_12v_rail_is_not_judged():
    """VCC_12V_EN 是控制 12V 电源的 3.3V 使能信号：上面挂 6.3V 电容不许报「额定电压低于所接网络」。"""
    ir = make_ir([cap("C1", "100nF", **{"Voltage Rating": "6.3V"})], {"VCC_12V_EN": ["C1.1"], "GND": ["C1.2"]})
    assert hits(ir, "R10") == []


def test_p8_r10_real_12v_rail_with_6v3_cap_still_error():
    ir = make_ir([cap("C1", "100nF", **{"Voltage Rating": "6.3V"})], {"VCC_12V": ["C1.1"], "GND": ["C1.2"]})
    assert [x.severity for x in hits(ir, "R10")] == ["ERROR"]


def test_p8_r10_ic_supply_pin_on_enable_net_is_not_judged():
    u = part("U1", ["1:VIN", "2:GND", "3:OUT"], title="XX", **{"Voltage - Supply": "2.7V~5.5V"})
    ir = make_ir([u], {"VCC_12V_EN": ["U1.1"], "GND": ["U1.2"]})
    assert hits(ir, "R10") == []


@pytest.mark.parametrize("name,volts", [("USB_5V", 5.0), ("SYS_3V3", 3.3), ("VDD3P3", 3.3), ("VDD3P3_RTC", 3.3),
                                        ("VCC_3V3", 3.3), ("VCC5V", 5.0), ("VCC_5V", 5.0), ("VIN_12V", 12.0),
                                        ("3V3", 3.3), ("+12V", 12.0), ("3.3V", 3.3)])
def test_p8_net_voltage_explicit(name, volts):
    assert helpers.net_voltage(name) == (volts, True)


@pytest.mark.parametrize("name,volts", [("VBUS", 5.0), ("VBAT", 4.2)])
def test_p8_net_voltage_guess_is_not_explicit(name, volts):
    assert helpers.net_voltage(name) == (volts, False)


@pytest.mark.parametrize("name", ["VCC", "VDD", "VIN", "VPULL", "NRST", "SDA", "3V3_EN", "VCC_12V_EN", "", None])
def test_p8_net_voltage_unknown_returns_none(name):
    assert helpers.net_voltage(name) is None


def _rated_cap(rating):
    return cap("C1", "100nF", **{"Voltage Rating": rating})


def test_p8_r10_now_sees_vcc_5v_thin_margin():
    ir = make_ir([_rated_cap("6.3V")], {"VCC_5V": ["C1.1"], "GND": ["C1.2"]})
    f = hits(ir, "R10")
    assert [x.severity for x in f] == ["WARN"] and "余量" in f[0].title


def test_p8_r10_cap_below_usb_5v_is_error():
    ir = make_ir([_rated_cap("4V")], {"USB_5V": ["C1.1"], "GND": ["C1.2"]})
    f = hits(ir, "R10")
    assert [x.severity for x in f] == ["ERROR"]


def test_p8_r10_10v_cap_on_vcc_3v3_clean():
    ir = make_ir([_rated_cap("10V")], {"VCC_3V3": ["C1.1"], "GND": ["C1.2"]})
    assert hits(ir, "R10") == []


def test_p8_led_on_enable_net_is_not_a_rail_short():
    """5V_EN 是信号不是电源：LED 两端 5V_EN / GND 不该按「两端都在电源轨」报 ERROR。"""
    led = part("D1", ["1:A", "2:K"], title="LED-0603")
    ir = make_ir([led, part("U1", ["1:PA0", "2:VCC", "3:GND"])], {"5V_EN": ["D1.1", "U1.1"], "GND": ["D1.2", "U1.3"]})
    assert hits(ir, "R05", "ERROR") == []


# ================================================================== ③ R03 电源脚名
@pytest.mark.parametrize("name", ["BAT", "V3", "VDD3P3", "VDD3P3_RTC", "VDD3P3_CPU", "VDDA1", "VBAT1", "VDD_SPI",
                                  "VDD1P8", "VCC", "VDDA"])
def test_p3_power_pin_names_recognised(name):
    assert helpers.is_power_pin_name(name)


@pytest.mark.parametrize("name", ["BAT_DET", "BATT", "V33", "V3_EN", "EN", "PA0", "IO3", "VDDX_EN", ""])
def test_p3_lookalike_pin_names_not_power(name):
    assert not helpers.is_power_pin_name(name)


def _tp4056(**props):
    return part("U1", ["1:TEMP", "2:PROG", "3:GND", "4:VCC", "5:BAT"], title="TP4056", **props)


def test_p3_tp4056_bat_without_cap_is_warn():
    ir = make_ir([_tp4056(), cap("C1", "10uF")],
                 {"5V": ["U1.4", "C1.1"], "GND": ["U1.3", "C1.2"], "BAT": ["U1.5"]})
    f = hits(ir, "R03")
    assert len(f) == 1 and f[0].severity == "WARN" and f[0].nets == ["BAT"] and f[0].refs == ["U1"]


def test_p3_tp4056_bat_with_cap_clean():
    ir = make_ir([_tp4056(), cap("C1", "10uF"), cap("C2", "10uF")],
                 {"5V": ["U1.4", "C1.1"], "GND": ["U1.3", "C1.2", "C2.2"], "BAT": ["U1.5", "C2.1"]})
    assert hits(ir, "R03") == []


def test_p3_ch340_v3_without_cap_is_warn():
    ch = part("U2", ["1:GND", "2:TXD", "3:RXD", "4:V3", "16:VCC"], title="CH340G")
    ir = make_ir([ch, cap("C1")], {"5V": ["U2.16", "C1.1"], "GND": ["U2.1", "C1.2"], "V3": ["U2.4"]})
    f = hits(ir, "R03")
    assert len(f) == 1 and f[0].nets == ["V3"]


def test_p3_esp32_vdd3p3_without_cap_is_warn_and_with_cap_clean():
    esp = part("U1", ["1:GND", "2:VDD3P3", "3:VDD3P3_RTC", "4:EN"], title="ESP32-C3")
    bare = make_ir([esp], {"3V3": ["U1.2", "U1.3"], "GND": ["U1.1"]})
    assert [x.nets for x in hits(bare, "R03")] == [["3V3"]]
    ok = make_ir([esp, cap("C1")], {"3V3": ["U1.2", "U1.3", "C1.1"], "GND": ["U1.1", "C1.2"]})
    assert hits(ok, "R03") == []


def test_p3_lookalike_pin_does_not_demand_decoupling():
    ic = part("U1", ["1:GND", "2:BAT_DET", "3:V3_EN"], title="XX")
    ir = make_ir([ic, res("R1")], {"N1": ["U1.2", "R1.1"], "N2": ["U1.3", "R1.2"], "GND": ["U1.1"]})
    assert hits(ir, "R03") == []


def test_p3_bat_and_v3_pins_not_judged_by_supply_range():
    """补丁③让 BAT / V3 成了电源脚；它们是芯片的输出侧，不能拿供电范围去卡（否则干净的充电板会误报）。"""
    tp = _tp4056(**{"Voltage - Supply": "4.5V~8V"})
    ch = part("U2", ["1:GND", "4:V3", "16:VCC"], title="CH340G", **{"Voltage - Supply": "4.5V~5.5V"})
    ir = make_ir([tp, ch], {"5V": ["U1.4", "U2.16"], "GND": ["U1.3", "U2.1"], "3V7": ["U1.5"], "3V3": ["U2.4"]})
    assert hits(ir, "R10") == []


def test_p3_real_supply_pin_still_judged_by_supply_range():
    tp = _tp4056(**{"Voltage - Supply": "4.5V~8V"})
    ir = make_ir([tp], {"12V": ["U1.4"], "GND": ["U1.3"]})
    f = hits(ir, "R10")
    assert [x.severity for x in f] == ["ERROR"] and "超过上限" in f[0].title


# ================================================================== ① R01 5.1k 错接电源
def _typec():
    return part("J1", ["A5:CC1", "B5:CC2", "A1:GND"], title="TYPE-C-31-M-12")


def _cc_board(r1_value, r1_far="GND", extra_parts=(), extra_nets=None):
    """CC2 永远是正确的 5.1k 下拉；CC1 上放一个阻值 r1_value、另一端在 r1_far 的 R1。"""
    nets = {"CC1": ["J1.A5", "R1.1"], "CC2": ["J1.B5", "R2.1"], "GND": ["J1.A1", "R2.2"]}
    nets.setdefault(r1_far, []).append("R1.2")
    for k, v in (extra_nets or {}).items():
        nets.setdefault(k, []).extend(v)
    return make_ir([_typec(), res("R1", r1_value), res("R2", "5.1k")] + list(extra_parts), nets)


@pytest.mark.parametrize("rail", ["5V", "VBUS", "3V3", "VCC", "USB_5V"])
def test_p1_rd_wired_to_power_is_error(rail):
    f = hits(_cc_board("5.1k", rail), "R01")
    assert len(f) == 1 and f[0].severity == "ERROR"
    assert f[0].title == "R1 是 CC 下拉电阻却接到了电源" and f[0].refs == ["R1", "J1"] and rail in f[0].nets


def test_p1_both_cc_miswired_gives_two_errors():
    ir = make_ir([_typec(), res("R1", "5.1kΩ"), res("R2", "5K1")],
                 {"CC1": ["J1.A5", "R1.1"], "CC2": ["J1.B5", "R2.1"], "5V": ["R1.2", "R2.2"], "GND": ["J1.A1"]})
    f = hits(ir, "R01", "ERROR")
    assert sorted(x.refs[0] for x in f) == ["R1", "R2"] and all("接到了电源" in x.title for x in f)


@pytest.mark.parametrize("value", ["56k", "22k", "10k", "36k", "12k", "4.7k"])
def test_p1_legal_source_pullups_stay_silent(value):
    assert hits(_cc_board(value, "5V"), "R01") == []


@pytest.mark.parametrize("value,expect", [("5.1k", 1), ("5.11k", 1), ("5.05k", 1), ("5.15k", 1), ("5K1", 1),
                                          ("5.04k", 0), ("5.16k", 0), ("5.3k", 0), ("4.99k", 0), ("4.9k", 0)])
def test_p1_rd_miswire_window_is_one_percent(value, expect):
    """错接判据只认标称 5.1k±1%（5.049k–5.151k）；窗口外一律不按「Rd 接错」报。"""
    assert len(hits(_cc_board(value, "5V"), "R01")) == expect


@pytest.mark.parametrize("value", ["4.87k", "4.7k", "4.75k", "4.64k", "4.53k", "4.47k", "4.93k", "4K7", "4.87kΩ"])
@pytest.mark.parametrize("rail", ["3V3", "VCC_3V3"])
def test_p1_legal_3a_source_pullup_band_is_silent(value, rail):
    """复核必改①：4.7k±5%（4.465k–4.935k）接 3.3V 是供电口 3A 档的合法上拉，1% 的 4.87k 也在里面。"""
    ir = make_ir([_typec(), res("R1", value), res("R2", value)],
                 {"CC1": ["J1.A5", "R1.1"], "CC2": ["J1.B5", "R2.1"], rail: ["R1.2", "R2.2"], "GND": ["J1.A1"]})
    assert hits(ir, "R01") == []


def test_p1_rd_and_rp_bands_do_not_overlap():
    lo_rd, hi_rp = usb_rules.RD_OHMS * (1 - usb_rules.RD_MISWIRE_TOL), usb_rules.RP_3A_OHMS * (1 + usb_rules.RP_3A_TOL)
    assert hi_rp == pytest.approx(4935.0) and lo_rd == pytest.approx(5049.0) and hi_rp < lo_rd


@pytest.mark.parametrize("value", ["5.1k", "5.1kΩ", "5K1", "5.11k"])
def test_p1_d05_style_5k1_to_vbus_always_error(value):
    """D05 故障：两颗 5.1k 的另一端都接到 VBUS —— 必须两条 ERROR 一条不少。"""
    ir = make_ir([_typec(), res("R1", value), res("R2", value)],
                 {"CC1": ["J1.A5", "R1.1"], "CC2": ["J1.B5", "R2.1"], "VBUS": ["R1.2", "R2.2"], "GND": ["J1.A1"]})
    f = hits(ir, "R01")
    assert [x.severity for x in f] == ["ERROR", "ERROR"] and all("接到了电源" in x.title for x in f)


def test_p1_unparseable_pullup_value_is_silent():
    assert hits(_cc_board("RES_0603", "5V"), "R01") == []


def test_p1_pulldown_present_plus_5k1_to_power_is_not_miswire():
    ir = _cc_board("5.1k", "5V", extra_parts=[res("R3", "5.1k")], extra_nets={"CC1": ["R3.1"], "GND": ["R3.2"]})
    assert hits(ir, "R01") == []


def test_p1_5k1_to_signal_net_is_plain_missing_pulldown():
    ir = _cc_board("5.1k", "ADC_IN")
    f = hits(ir, "R01")
    assert len(f) == 1 and "缺 5.1kΩ 下拉" in f[0].title


def test_p1_cc_controller_ic_on_line_skips_rule():
    pd = part("U5", ["1:CC1", "2:GND", "3:VDD"], title="FUSB302")
    ir = _cc_board("5.1k", "5V", extra_parts=[pd], extra_nets={"CC1": ["U5.1"]})
    assert hits(ir, "R01") == []


def test_p1_correct_sink_still_clean():
    assert hits(_cc_board("5.1k", "GND"), "R01") == []


# ================================================================== ② R02 UD± 与接反
def _conn(ref="J1"):
    return part(ref, ["2:D-", "3:D+"], title="USB-A")


def _chip(ref="U3", p="UD+", n="UD-"):
    return part(ref, ["5:" + p, "6:" + n, "1:GND"], title="CH340C")


@pytest.mark.parametrize("name,pol", [("UD+", "P"), ("UD-", "N"), ("D+", "P"), ("DM", "N"), ("USB_DP", "P"),
                                      ("DP1", "P"), ("DN2", "N"), ("UDP", None), ("UDN", None), ("PA12", None),
                                      ("IO19", None), ("", None), (None, None)])
def test_p2_polarity_of_pin_names(name, pol):
    assert usb_rules._pol(name) == pol


def test_p2_ch340_single_wire_now_detected():
    ir = make_ir([_chip(), _conn()], {"DP": ["U3.5", "J1.3"]})
    f = hits(ir, "R02", "ERROR")
    assert titled(f, "只接了差分线的一根")


def test_p2_straight_connection_clean():
    ir = make_ir([_chip(), _conn()], {"USB_DP": ["U3.5", "J1.3"], "USB_DN": ["U3.6", "J1.2"]})
    assert hits(ir, "R02") == []


def test_p2_swapped_is_one_error_not_two():
    ir = make_ir([_chip(), _conn()], {"N1": ["U3.5", "J1.2"], "N2": ["U3.6", "J1.3"]})
    f = hits(ir, "R02")
    assert len(f) == 1 and f[0].severity == "ERROR" and f[0].title == "D+/D− 接反"
    assert f[0].refs == ["J1", "U3"] and f[0].nets == ["N1", "N2"]


def test_p2_swapped_against_typec_two_sided_pins():
    tc = part("J1", ["A6:DP1", "B6:DP2", "A7:DN1", "B7:DN2"], title="TYPE-C")
    ir = make_ir([tc, _chip()], {"N1": ["J1.A6", "J1.B6", "U3.6"], "N2": ["J1.A7", "J1.B7", "U3.5"]})
    assert [x.title for x in hits(ir, "R02")] == ["D+/D− 接反"]


def test_p2_half_swapped_reports_swap():
    """只有一根线交叉（D+ 对 D−，另一根各自悬到别处）也算接反。"""
    ir = make_ir([_chip(), _conn(), part("TP1", ["1:1"])], {"N1": ["U3.5", "J1.2"], "N2": ["U3.6", "TP1.1"]})
    assert titled(hits(ir, "R02"), "接反")


def test_p2_mcu_gpio_names_are_not_judged():
    mcu = part("U1", ["32:PA11", "33:PA12", "1:GND"], title="STM32F103C8T6")
    ir = make_ir([mcu, _conn()], {"N1": ["U1.33", "J1.2"], "N2": ["U1.32", "J1.3"]})
    assert hits(ir, "R02") == []


def test_p2_series_resistors_hide_the_swap_known_miss():
    ir = make_ir([_chip(), _conn(), res("R1", "22"), res("R2", "22")],
                 {"A": ["J1.3", "R1.1"], "B": ["R1.2", "U3.6"], "C": ["J1.2", "R2.1"], "D": ["R2.2", "U3.5"]})
    assert hits(ir, "R02") == []


def test_p2_short_reports_short_not_swap():
    ir = make_ir([_chip(), _conn()], {"N1": ["U3.5", "U3.6", "J1.2", "J1.3"]})
    f = hits(ir, "R02")
    assert titled(f, "短路") and not titled(f, "接反")


def test_p2_three_devices_each_bad_pair_once():
    hub = part("U4", ["1:D+", "2:D-"], title="ESD")
    ir = make_ir([_chip(), _conn(), hub], {"N1": ["U3.5", "J1.2", "U4.2"], "N2": ["U3.6", "J1.3", "U4.1"]})
    swaps = titled(hits(ir, "R02"), "接反")
    assert sorted(tuple(x.refs) for x in swaps) == [("J1", "U3"), ("U3", "U4")]


# ================================================================== ④ R04 LDO 方向
def _ldo():
    return part("U2", ["1:GND", "2:VOUT", "3:VIN"], title="AMS1117-3.3")


def _ldo_board(vin, vout, reg=None):
    return make_ir([reg or _ldo(), cap("C1", "10uF"), cap("C2", "10uF")],
                   {vin: ["U2.3", "C1.1"], vout: ["U2.2", "C2.1"], "GND": ["U2.1", "C1.2", "C2.2"]})


@pytest.mark.parametrize("vin,vout", [("3V3", "5V"), ("VCC_3V3", "USB_5V"), ("1V8", "3.3V"), ("5V", "+12V")])
def test_p4_reversed_with_explicit_voltages_is_error(vin, vout):
    f = hits(_ldo_board(vin, vout), "R04")
    assert len(f) == 1 and f[0].severity == "ERROR" and f[0].title == "稳压器 U2 输入输出可能接反"
    assert f[0].nets == [vin, vout]


@pytest.mark.parametrize("vin,vout", [("3V3", "VBUS"), ("VBAT", "5V")])
def test_p4_reversed_with_guessed_voltage_is_only_warn(vin, vout):
    f = hits(_ldo_board(vin, vout), "R04")
    assert [x.severity for x in f] == ["WARN"] and "接反" in f[0].title


@pytest.mark.parametrize("vin,vout", [("5V", "3V3"), ("VBUS", "3V3"), ("USB_5V", "VCC_3V3"), ("VBAT", "3V3"),
                                      ("5V", "5V0"), ("VIN", "3V3"), ("5V", "VOUT"), ("VIN", "VOUT"),
                                      ("-5V", "-12V"), ("N1", "N2")])
def test_p4_normal_or_unknowable_direction_is_silent(vin, vout):
    assert titled(hits(_ldo_board(vin, vout), "R04"), "接反") == []


def _tps60150():
    return part("U2", ["1:GND", "2:VIN", "3:VOUT", "4:CP+", "5:CP-", "6:ENA"], title="TPS60150DRVR")


def _pump_board(reg, vin="3V3", vout="5V"):
    """VIN/VOUT 各有 10µF，飞跨电容 C3 跨在 4/5 脚，使能脚接输入。"""
    return make_ir([reg, cap("C1", "10uF"), cap("C2", "10uF"), cap("C3", "1uF")],
                   {vin: ["U2.2", "U2.6", "C1.1"], vout: ["U2.3", "C2.1"], "GND": ["U2.1", "C1.2", "C2.2"],
                    "CFP": ["U2.4", "C3.1"], "CFN": ["U2.5", "C3.2"]})


def test_p4_tps60150_charge_pump_boost_is_silent():
    """复核必改②：TPS60150 是 3.3V→5V 电荷泵，没有 SW/LX 脚，外形像 LDO，但升压是它的本职。"""
    assert hits(_pump_board(_tps60150()), "R04") == []


@pytest.mark.parametrize("a,b", [("CP+", "CP-"), ("CP+", "CP−"), ("C+", "C-"), ("C1+", "C1-"), ("CAP+", "CAP-"),
                                 ("FLY+", "FLY-"), ("CFLY1", "CFLY2"), ("CPP", "CPN"), ("C1P", "C1N")])
def test_p4_flying_cap_pin_names_mark_a_charge_pump(a, b):
    reg = part("U2", ["1:GND", "2:VIN", "3:VOUT", "4:" + a, "5:" + b, "6:EN"], title="XX")
    assert hits(_pump_board(reg), "R04") == []


@pytest.mark.parametrize("title,desc", [("XX", "Charge Pump 5V 140mA"), ("XX", "电荷泵升压芯片"),
                                        ("ICL7660", ""), ("TPS60150", ""), ("XX", "Boost module 5V")])
def test_p4_charge_pump_or_boost_named_in_text_is_silent(title, desc):
    reg = part("U2", ["1:GND", "2:VOUT", "3:VIN"], title=title, Description=desc)
    assert hits(_ldo_board("3V3", "5V", reg=reg), "R04") == []


@pytest.mark.parametrize("pin", ["EN", "ADJ", "BP", "NC", "CE", "CTRL", "FB", "CC1", "CAP", "C1"])
def test_p4_ordinary_ldo_pins_do_not_look_like_flying_caps(pin):
    """五脚 LDO 的 EN/ADJ/BP 等脚不能被当成飞跨电容脚，接反照样报。"""
    reg = part("U2", ["1:GND", "2:VOUT", "3:VIN", "4:" + pin], title="AP2112K-3.3")
    assert [x.severity for x in titled(hits(_ldo_board("3V3", "5V", reg=reg), "R04"), "接反")] == ["ERROR"]


def test_p4_unnamed_in_out_gnd_chip_reversed_is_only_warn():
    """只凭 IN/OUT/GND 外形认出来、型号里没有 LDO 字样的芯片：可能是没写描述的升压件，方向只给 WARN。"""
    reg = part("U2", ["1:GND", "2:VOUT", "3:VIN"], title="XX1234")
    f = titled(hits(_ldo_board("3V3", "5V", reg=reg), "R04"), "接反")
    assert [x.severity for x in f] == ["WARN"]


@pytest.mark.parametrize("vin,vout", [("SYS_-5V", "SYS_-12V"), ("-5V", "SYS_-12V"), ("SYS_-12V", "-5V"),
                                      ("A_-3.3V", "A_-5V"), ("3V3", "SYS_-5V"), ("SYS_-5V", "12V")])
def test_p4_negative_rails_with_inner_minus_sign_are_silent(vin, vout):
    """复核建议③：SYS_-5V 这种负号在中间的负压网，不能丢了负号当正压比高低。"""
    assert titled(hits(_ldo_board(vin, vout), "R04"), "接反") == []


def test_p4_switching_regulator_is_not_judged():
    buck = part("U2", ["1:GND", "2:VOUT", "3:VIN", "4:SW"], title="MT3608")
    assert hits(_ldo_board("3V3", "5V", reg=buck), "R04") == []


def test_p4_direction_error_does_not_hide_missing_cap():
    ir = make_ir([_ldo(), cap("C1", "10uF")], {"3V3": ["U2.3", "C1.1"], "5V": ["U2.2"], "GND": ["U2.1", "C1.2"]})
    f = hits(ir, "R04", "ERROR")
    assert titled(f, "接反") and titled(f, "缺电容")


# ================================================================== ⑤ R05 限流必须真串联
def _led():
    return part("D1", ["1:A", "2:K"], title="LED-0603", **{"Illumination Color": "红"})


def _gpio_ic():
    return part("U1", ["1:PA0", "2:VCC", "3:GND"], title="XX")


def test_p5_resistor_hanging_on_rail_is_not_series():
    """LED 一端直连 5V、另一端直连芯片脚；5V 上另有一个不相干的上拉电阻——以前被当成限流，现在不算。"""
    ir = make_ir([_led(), _gpio_ic(), res("R9", "10k")],
                 {"5V": ["D1.1", "R9.1", "U1.2"], "LED_K": ["D1.2", "U1.1"], "NRST": ["R9.2"], "GND": ["U1.3"]})
    f = hits(ir, "R05")
    assert len(f) == 1 and f[0].severity == "WARN" and f[0].title == "D1 没有串联限流电阻"


def test_p5_resistor_hanging_on_ground_is_not_series():
    ir = make_ir([_led(), _gpio_ic(), res("R9", "10k")],
                 {"LED_A": ["D1.1", "U1.1"], "GND": ["D1.2", "R9.1", "U1.3"], "BOOT0": ["R9.2"], "5V": ["U1.2"]})
    f = hits(ir, "R05")
    assert [x.title for x in f] == ["D1 没有串联限流电阻"]


@pytest.mark.parametrize("rail", ["5V", "3V3", "VCC", "USB_5V"])
def test_p5_true_series_resistor_high_side_clean(rail):
    ir = make_ir([_led(), res("R1", "1k")], {rail: ["R1.1"], "N1": ["R1.2", "D1.1"], "GND": ["D1.2"]})
    assert hits(ir, "R05") == []


def test_p5_true_series_resistor_low_side_clean():
    ir = make_ir([_led(), res("R1", "1k")], {"5V": ["D1.1"], "N1": ["D1.2", "R1.1"], "GND": ["R1.2"]})
    assert hits(ir, "R05") == []


def test_p5_series_resistor_plus_unrelated_rail_resistor_clean():
    ir = make_ir([_led(), res("R1", "1k"), res("R9", "10k")],
                 {"5V": ["D1.1", "R9.1"], "N1": ["D1.2", "R1.1"], "GND": ["R1.2"], "X": ["R9.2"]})
    assert hits(ir, "R05") == []


def test_p5_both_ends_on_rails_still_error_even_with_rail_resistors():
    ir = make_ir([_led(), res("R9", "1k")], {"5V": ["D1.1", "R9.1"], "GND": ["D1.2"], "X": ["R9.2"]})
    f = hits(ir, "R05")
    assert [x.severity for x in f] == ["ERROR"] and f[0].title == "D1 没有限流电阻"


def test_p5_resistor_to_ground_beside_gpio_led_known_miss():
    """已知漏报（文档已写）：LED 直连 GPIO，同一网上另有一颗电阻到地（其实是下拉，不是串联限流）——仍静默。"""
    ir = make_ir([_led(), _gpio_ic(), res("R9", "10k")],
                 {"5V": ["D1.1", "U1.2"], "LED_K": ["D1.2", "U1.1", "R9.1"], "GND": ["R9.2", "U1.3"]})
    assert hits(ir, "R05") == []


def test_p5_low_side_tiny_resistor_overcurrent_known_miss():
    """已知漏报（文档已写）：电阻在低侧（LED 与地之间）时，电阻另一头是 GND，读不出电源电压，不估算电流。"""
    ir = make_ir([_led(), res("R1", "10")], {"5V": ["D1.1"], "N1": ["D1.2", "R1.1"], "GND": ["R1.2"]})
    assert hits(ir, "R05") == []


def test_p5_overcurrent_still_computed_through_series_resistor():
    ir = make_ir([_led(), res("R1", "10")], {"USB_5V": ["R1.1"], "N1": ["R1.2", "D1.1"], "GND": ["D1.2"]})
    f = hits(ir, "R05")
    assert [x.severity for x in f] == ["WARN"] and "偏小" in f[0].title


# ================================================================== ⑦ R07 复位/启动脚接死
def _stm():
    return part("U1", ["1:NRST", "2:BOOT0", "3:PA0"], title="STM32F103C8T6")


def _stm_board(parts, nets, boot0_ok=True):
    """NRST 那一侧由调用方给；BOOT0 默认按标准接法 10k 下拉，免得干扰断言。"""
    parts = [_stm()] + list(parts)
    nets = {k: list(v) for k, v in nets.items()}
    if boot0_ok:
        parts.append(res("R90", "10k"))
        nets.setdefault("BOOT0", []).extend(["U1.2", "R90.1"])
        nets.setdefault("GND", []).append("R90.2")
    return make_ir(parts, nets)


def test_p7_nrst_tied_straight_to_ground_is_error():
    ir = _stm_board([], {"GND": ["U1.1"]})
    f = hits(ir, "R07")
    assert len(f) == 1 and f[0].severity == "ERROR" and f[0].title == "U1 NRST 脚被永久拉低" and f[0].refs == ["U1"]


def test_p7_nrst_only_pulldown_is_error_and_names_the_resistor():
    ir = _stm_board([res("R1", "10k")], {"NRST": ["U1.1", "R1.1"], "GND": ["R1.2"]})
    f = hits(ir, "R07")
    assert len(f) == 1 and f[0].severity == "ERROR" and f[0].refs == ["U1", "R1"] and f[0].nets == ["NRST"]


def test_p7_nrst_pulldown_with_cap_is_still_stuck():
    ir = _stm_board([res("R1", "10k"), cap("C1")], {"NRST": ["U1.1", "R1.1", "C1.1"], "GND": ["R1.2", "C1.2"]})
    assert titled(hits(ir, "R07", "ERROR"), "永久拉低")


def test_p7_nrst_pullup_and_button_clean():
    ir = _stm_board([res("R1", "10k"), cap("C1"), part("SW1", ["1:1", "2:2"], title="KEY")],
                    {"NRST": ["U1.1", "R1.1", "C1.1", "SW1.1"], "3V3": ["R1.2"], "GND": ["C1.2", "SW1.2"]})
    assert hits(ir, "R07") == []


def test_p7_nrst_divider_up_and_down_clean():
    ir = _stm_board([res("R1", "10k"), res("R2", "100k")],
                    {"NRST": ["U1.1", "R1.1", "R2.1"], "3V3": ["R1.2"], "GND": ["R2.2"]})
    assert hits(ir, "R07") == []


@pytest.mark.parametrize("driver", [
    part("U9", ["1:RESET_OUT", "2:GND", "3:VCC"], title="TPS3823"),      # 复位芯片
    part("Q1", ["1:B", "2:C", "3:E"], title="S8050"),                    # 自动下载电路的三极管
    part("J9", ["1:1", "2:2"], title="HDR"),                             # 调试座
    part("JP1", ["1:1", "2:2"], title="JUMPER"),                         # 跳线
])
def test_p7_nrst_pulldown_with_possible_driver_is_silent(driver):
    ref = driver["ref"]
    ir = _stm_board([res("R1", "10k"), driver], {"NRST": ["U1.1", "R1.1", ref + ".1"], "GND": ["R1.2"]})
    assert titled(hits(ir, "R07"), "永久拉低") == []


@pytest.mark.parametrize("value,stuck", [("0", True), ("100", True), ("1k", True), ("4.7k", True), ("10k", True),
                                         ("10.1k", False), ("22k", False), ("47k", False), ("100k", False),
                                         ("101k", False), ("1M", False), ("NC", False)])
def test_p7_pulldown_value_boundary(value, stuck):
    """复核必改③：「永久拉低」ERROR 只给 ≤10kΩ 的强下拉。"""
    ir = _stm_board([res("R1", value)], {"NRST": ["U1.1", "R1.1"], "GND": ["R1.2"]})
    f = titled(hits(ir, "R07"), "永久拉低")
    assert bool(f) == stuck and all(x.severity == "ERROR" for x in f)


@pytest.mark.parametrize("value", ["10.1k", "22k", "47k", "100k"])
def test_p7_weak_pulldown_is_warn_not_error(value):
    """STM32F103 的 NRST 内部上拉 30–50kΩ：外部 100kΩ 下拉分压 2.2–2.54V，高于 V_IH(2V)，不能说永久拉低。"""
    ir = _stm_board([res("R1", value)], {"NRST": ["U1.1", "R1.1"], "GND": ["R1.2"]})
    assert hits(ir, "R07", "ERROR") == []
    f = hits(ir, "R07")
    assert len(f) == 1 and f[0].severity == "WARN" and f[0].title == "U1 NRST 脚只有弱下拉、没有上拉"
    assert f[0].refs == ["U1", "R1"]


@pytest.mark.parametrize("value", ["101k", "1M", "NC"])
def test_p7_very_weak_or_unreadable_pulldown_is_fully_silent(value):
    ir = _stm_board([res("R1", value)], {"NRST": ["U1.1", "R1.1"], "GND": ["R1.2"]})
    assert hits(ir, "R07") == []


def test_p7_stm32_internal_pullup_arithmetic_behind_the_threshold():
    """阈值理由自检：100k 对 30–50k 内部上拉 > 2V；10k 对最强 30k 内部上拉 < 2V。"""
    vdd, vih = 3.3, 2.0
    assert vdd * 100 / (100 + 50) > vih and vdd * 100 / (100 + 30) > vih
    assert vdd * 10 / (10 + 30) < vih


def test_p7_parallel_pulldowns_are_combined():
    """两颗 20k 并联 = 10k，算强下拉；两颗 47k 并联 = 23.5k，只算弱下拉。"""
    strong = _stm_board([res("R1", "20k"), res("R2", "20k")], {"NRST": ["U1.1", "R1.1", "R2.1"], "GND": ["R1.2", "R2.2"]})
    weak = _stm_board([res("R1", "47k"), res("R2", "47k")], {"NRST": ["U1.1", "R1.1", "R2.1"], "GND": ["R1.2", "R2.2"]})
    assert [x.severity for x in hits(strong, "R07")] == ["ERROR"]
    assert [x.severity for x in hits(weak, "R07")] == ["WARN"]


def _two_pulldowns(v1, v2, extra_parts=(), extra_nets=None):
    nets = {"NRST": ["U1.1", "R1.1", "R2.1"], "GND": ["R1.2", "R2.2"]}
    for k, v in (extra_nets or {}).items():
        nets.setdefault(k, []).extend(v)
    return _stm_board([res("R1", v1), res("R2", v2)] + list(extra_parts), nets)


@pytest.mark.parametrize("v1,v2", [("10k", "1M"),        # 9.90kΩ
                                   ("0", "1M"),          # 0Ω 短路
                                   ("11k", "110k"),      # 正好 10.0kΩ
                                   ("1M", "10k")])       # 顺序无关
def test_p7_extra_big_pulldown_does_not_mask_strong_pulldown(v1, v2):
    """Codex R2 必改：并联一颗 >100kΩ 的下拉，不能把确定的强下拉 ERROR 屏蔽掉。"""
    f = hits(_two_pulldowns(v1, v2), "R07")
    assert len(f) == 1 and f[0].severity == "ERROR" and f[0].title == "U1 NRST 脚被永久拉低"
    assert f[0].refs == ["U1", "R1", "R2"]


def test_p7_parallel_big_pulldowns_judged_by_combined_value():
    """200k || 200k = 100k → 仅 WARN；300k || 300k = 150k → 静默；10k || 1M 再加外部上拉/驱动器 → 不报。"""
    f = hits(_two_pulldowns("200k", "200k"), "R07")
    assert len(f) == 1 and f[0].severity == "WARN" and f[0].title == "U1 NRST 脚只有弱下拉、没有上拉"
    assert hits(_two_pulldowns("300k", "300k"), "R07") == []
    with_pullup = _two_pulldowns("10k", "1M", [res("R3", "10k")], {"NRST": ["R3.1"], "3V3": ["R3.2"]})
    assert hits(with_pullup, "R07") == []
    with_driver = _two_pulldowns("10k", "1M", [part("U9", ["1:RESET_OUT", "2:GND", "3:VCC"], title="TPS3823")],
                                 {"NRST": ["U9.1"]})
    assert hits(with_driver, "R07") == []


@pytest.mark.parametrize("v1,v2,refs", [("10k", "NC", ["U1", "R1"]),
                                        ("0", "NC", ["U1", "R1"]),
                                        ("NC", "0", ["U1", "R2"])])
def test_p7_unreadable_pulldown_does_not_mask_known_strong_pulldown(v1, v2, refs):
    """Codex R3 必改①：NC/读不出阻值的对地电阻最多提供 0 电导，不能把已确定的 10k/0Ω 下拉屏蔽掉。"""
    f = hits(_two_pulldowns(v1, v2), "R07")
    assert len(f) == 1 and f[0].severity == "ERROR" and f[0].title == "U1 NRST 脚被永久拉低"
    assert f[0].refs == refs


def test_p7_all_unreadable_pulldowns_stay_silent():
    assert hits(_two_pulldowns("NC", "NC"), "R07") == []


@pytest.mark.parametrize("v1,v2", [("125k", "500k"), ("150k", "300k"), ("180k", "225k"), ("112.5k", "900k")])
def test_p7_parallel_exactly_100k_is_warn_no_float_drift(v1, v2):
    """Codex R3 必改②：并联值精确等于 100kΩ，浮点会算成 100000.00000000001 而漏报，须用分数精确比较。"""
    f = hits(_two_pulldowns(v1, v2), "R07")
    assert len(f) == 1 and f[0].severity == "WARN" and f[0].title == "U1 NRST 脚只有弱下拉、没有上拉"
    assert f[0].refs == ["U1", "R1", "R2"]


@pytest.mark.parametrize("v1,v2", [("12.5k", "50k"), ("11k", "110k")])
def test_p7_parallel_exactly_10k_is_error_no_float_drift(v1, v2):
    f = hits(_two_pulldowns(v1, v2), "R07")
    assert len(f) == 1 and f[0].severity == "ERROR" and f[0].title == "U1 NRST 脚被永久拉低"


def test_p7_parallel_ohms_is_exact_fraction():
    from fractions import Fraction
    from lceda_preflight.rules.signals import _parallel_ohms
    for v1, v2, want in [("125k", "500k", 100000), ("150k", "300k", 100000), ("180k", "225k", 100000),
                         ("112.5k", "900k", 100000), ("12.5k", "50k", 10000), ("11k", "110k", 10000)]:
        got = _parallel_ohms([type("R", (), {"value": v1}), type("R", (), {"value": v2})])
        assert isinstance(got, Fraction) and got == want, (v1, v2, got)


@pytest.mark.parametrize("v1,v2", [("0.100625MΩ", "16.1MΩ"), ("16.1MΩ", "0.100625MΩ"),
                                   ("0.100625M", "16.1M"), ("16.1M", "0.100625M")])
def test_p7_parallel_exactly_100k_survives_unit_multiplier(v1, v2):
    """Codex R4 必改：16.1MΩ 用浮点乘倍率会变成 16100000.000000002，并联后略大于 100kΩ 而漏报；须从字符串起就精确。"""
    f = hits(_two_pulldowns(v1, v2), "R07")
    assert len(f) == 1 and f[0].severity == "WARN" and f[0].title == "U1 NRST 脚只有弱下拉、没有上拉"
    assert f[0].refs == ["U1", "R1", "R2"]


@pytest.mark.parametrize("v1,v2", [("10.0128kΩ", "7822.5kΩ"), ("7822.5kΩ", "10.0128kΩ"),
                                   ("10.0128k", "7822.5k"), ("7822.5k", "10.0128k")])
def test_p7_parallel_exactly_10k_survives_unit_multiplier(v1, v2):
    """Codex R4 必改：10.0128kΩ || 7822.5kΩ 精确等于 10kΩ，必须是 ERROR，不能被浮点尾数降成 WARN。"""
    f = hits(_two_pulldowns(v1, v2), "R07")
    assert len(f) == 1 and f[0].severity == "ERROR" and f[0].title == "U1 NRST 脚被永久拉低"
    assert f[0].refs == ["U1", "R1", "R2"]


def test_p7_parallel_ohms_exact_for_codex_r4_counterexamples():
    from fractions import Fraction
    from lceda_preflight.rules.signals import _parallel_ohms
    for v1, v2, want in [("0.100625MΩ", "16.1MΩ", 100000), ("16.1M", "0.100625M", 100000),
                         ("10.0128kΩ", "7822.5kΩ", 10000), ("7822.5k", "10.0128k", 10000)]:
        got = _parallel_ohms([type("R", (), {"value": v1}), type("R", (), {"value": v2})])
        assert isinstance(got, Fraction) and got == want, (v1, v2, got)


@pytest.mark.parametrize("text,want", [
    ("16.1MΩ", "16100000"), ("16.1M", "16100000"), ("0.100625MΩ", "100625"),
    ("10.0128kΩ", "10012.8"), ("10.0128k", "10012.8"), ("7822.5kΩ", "7822500"),
    ("4k7", "4700"), ("4K7", "4700"), ("4R7", "4.7"), ("0R", "0"), ("0", "0"), ("0Ω", "0"),
    ("10mΩ", "0.01"), ("5.1kΩ", "5100"), ("100", "100"), ("1M", "1000000"), ("10k ±1%", "10000"),
])
def test_units_ohms_exact_values(text, want):
    from fractions import Fraction
    from lceda_preflight import units
    got = units.ohms_exact(text)
    assert type(got) is Fraction and got == Fraction(want)
    assert units.ohms(text) == pytest.approx(float(Fraction(want)))      # 与浮点版认的是同一个值


@pytest.mark.parametrize("text", [None, "", "  ", "NC", "DNP", "abc", "4.7k7", "100nF", "10uF", "3.3V", "k", "-10k"])
def test_units_ohms_exact_rejects_what_ohms_rejects(text):
    from lceda_preflight import units
    assert units.ohms_exact(text) is None and units.ohms(text) is None


def test_units_ohms_keeps_float_return_type():
    """ohms() 向后兼容：仍返回 float（含它原有的浮点尾数），精确值只走 ohms_exact。"""
    from lceda_preflight import units
    assert type(units.ohms("10k")) is float and units.ohms("10k") == 10000.0
    assert units.ohms("16.1MΩ") == 16.1 * 1e6


# Codex R5 必改：欧姆符号 U+2126（"单位专用"码位）必须和希腊字母 U+03A9 认成同一个单位。
# 两个字肉眼一模一样，所以这里全部写成 \u 转义，不写字面字符。
@pytest.mark.parametrize("sign", ["\u2126", "\u03a9"])
def test_units_ohm_sign_u2126_and_greek_omega_u03a9_parse_the_same(sign):
    from fractions import Fraction
    from lceda_preflight import units
    assert units.ohms("10k" + sign) == 10000.0 and type(units.ohms("10k" + sign)) is float
    assert units.ohms_exact("10k" + sign) == Fraction(10000) and type(units.ohms_exact("10k" + sign)) is Fraction
    assert units.ohms("0R" + sign) == 0.0 and type(units.ohms("0R" + sign)) is float
    assert units.ohms_exact("0R" + sign) == Fraction(0) and type(units.ohms_exact("0R" + sign)) is Fraction


def test_units_ohm_sign_source_line_uses_explicit_escapes():
    """防再敲错：units.py 里那句归一必须是 U+2126 → U+03A9，而且两个码位确实不是同一个字。"""
    from lceda_preflight import units
    assert "\u2126" != "\u03a9"
    assert units._split("10k\u2126") == units._split("10k\u03a9") and units._split("10k\u2126") is not None


@pytest.mark.parametrize("sign", ["\u2126", "\u03a9"])
def test_p7_nrst_pulldown_10k_ohm_sign_parallel_nc_is_error(sign):
    """NRST 只有 10k 欧（U+2126 写法）下拉、并一个 NC：仍是永久拉低，不能因为单位符号读不出就漏报。"""
    ir = _two_pulldowns("10k" + sign, "NC")
    f = hits(ir, "R07", "ERROR")
    assert len(titled(f, "永久拉低")) == 1 and f[0].refs == ["U1", "R1"]


def test_p7_weak_pulldown_with_possible_driver_is_silent():
    ir = _stm_board([res("R1", "100k"), part("U9", ["1:RESET_OUT", "2:GND", "3:VCC"], title="TPS3823")],
                    {"NRST": ["U1.1", "R1.1", "U9.1"], "GND": ["R1.2"]})
    assert hits(ir, "R07") == []


def test_p7_resistor_to_signal_net_is_silent():
    ir = _stm_board([res("R1", "10k"), res("R2", "1k"), part("U9", ["1:DTR", "2:GND", "3:VCC"])],
                    {"NRST": ["U1.1", "R1.1", "R2.1"], "GND": ["R1.2"], "DTR": ["R2.2", "U9.1"]})
    assert titled(hits(ir, "R07"), "永久拉低") == []


def test_p7_shorted_resistor_is_ignored_real_pulldown_still_counts():
    ir = _stm_board([res("R1", "10k"), res("R2", "10k")],
                    {"NRST": ["U1.1", "R1.1", "R1.2", "R2.1"], "GND": ["R2.2"]})
    f = titled(hits(ir, "R07"), "永久拉低")
    assert len(f) == 1 and f[0].refs == ["U1", "R2"]


def test_p7_plain_rst_name_with_pulldown_is_legal_for_8051():
    """51 内核 RST 高有效：10k 下拉 + 10µF 到 VCC 是教科书接法，不能报。"""
    mcu = part("U1", ["9:RST", "40:VCC", "20:GND"], title="STC89C52RC 单片机")
    ir = make_ir([mcu, res("R1", "10k"), cap("C1", "10uF")],
                 {"RST": ["U1.9", "R1.1", "C1.1"], "GND": ["U1.20", "R1.2"], "VCC": ["U1.40", "C1.2"]})
    assert hits(ir, "R07") == []


def test_p7_plain_rst_name_tied_to_ground_is_silent():
    mcu = part("U1", ["9:RST", "40:VCC", "20:GND"], title="STC89C52RC 单片机")
    ir = make_ir([mcu], {"GND": ["U1.9", "U1.20"]})
    assert hits(ir, "R07") == []


@pytest.mark.parametrize("pin", ["EN", "CHIP_PU", "RSTN", "NRESET"])
def test_p7_other_active_low_names_tied_low_are_errors(pin):
    esp = part("U1", ["1:" + pin, "2:GND", "3:VDD"], title="ESP32-C3-MINI-1")
    ir = make_ir([esp], {"GND": ["U1.1", "U1.2"]})
    f = hits(ir, "R07")
    assert [x.severity for x in f] == ["ERROR"] and "永久拉低" in f[0].title


def test_p7_non_mcu_en_pin_tied_low_is_not_our_business():
    ldo = part("U2", ["1:EN", "2:GND", "3:VIN", "4:VOUT"], title="ME6211")
    assert hits(make_ir([ldo], {"GND": ["U2.1", "U2.2"]}), "R07") == []


def _boot_board(parts, nets):
    """BOOT0 那一侧由调用方给；NRST 按标准接法 10k 上拉。"""
    nets = {k: list(v) for k, v in nets.items()}
    nets.setdefault("NRST", []).extend(["U1.1", "R91.1"])
    nets.setdefault("3V3", []).append("R91.2")
    return make_ir([_stm(), res("R91", "10k")] + list(parts), nets)


def test_p7_boot0_tied_straight_to_power_is_warn():
    f = hits(_boot_board([], {"3V3": ["U1.2"]}), "R07")
    assert len(f) == 1 and f[0].severity == "WARN" and f[0].title == "U1 BOOT0 被固定拉高"


def test_p7_boot0_only_pullup_is_warn():
    f = hits(_boot_board([res("R1", "10k")], {"BOOT0": ["U1.2", "R1.1"], "3V3": ["R1.2"]}), "R07")
    assert [x.severity for x in f] == ["WARN"] and f[0].refs == ["U1", "R1"]


@pytest.mark.parametrize("extra", [
    part("SW1", ["1:1", "2:2"], title="KEY"),
    part("JP1", ["1:1", "2:2"], title="JUMPER"),
    part("J5", ["1:1", "2:2"], title="HDR-1x2"),
])
def test_p7_boot0_pullup_with_button_or_jumper_clean(extra):
    ref = extra["ref"]
    ir = _boot_board([res("R1", "10k"), extra],
                     {"BOOT0": ["U1.2", "R1.1", ref + ".1"], "3V3": ["R1.2"], "GND": [ref + ".2"]})
    assert hits(ir, "R07") == []


def test_p7_boot0_pullup_and_pulldown_clean():
    ir = _boot_board([res("R1", "10k"), res("R2", "10k")],
                     {"BOOT0": ["U1.2", "R1.1", "R2.1"], "3V3": ["R1.2"], "GND": ["R2.2"]})
    assert hits(ir, "R07") == []


def test_p7_boot0_tied_to_ground_or_pulled_down_clean():
    assert hits(_boot_board([cap("C9")], {"GND": ["U1.2", "C9.2"]}), "R07") == []     # 地网要有第二个脚，否则算悬空
    assert hits(_boot_board([res("R1", "10k")], {"BOOT0": ["U1.2", "R1.1"], "GND": ["R1.2"]}), "R07") == []


def _c3(title="ESP32-C3-MINI-1"):
    return part("U1", ["1:EN", "2:IO9", "3:IO0", "4:GND"], title=title)


def _c3_board(parts, nets, title="ESP32-C3-MINI-1"):
    nets = {k: list(v) for k, v in nets.items()}
    nets.setdefault("EN", []).extend(["U1.1", "R91.1"])
    nets.setdefault("3V3", []).append("R91.2")
    nets.setdefault("GND", []).append("U1.4")
    return make_ir([_c3(title), res("R91", "10k")] + list(parts), nets)


def test_p7_c3_io9_tied_to_ground_is_warn():
    f = hits(_c3_board([], {"GND": ["U1.2"]}), "R07")
    assert len(f) == 1 and f[0].severity == "WARN" and f[0].title == "U1 IO9 上电为低"


def test_p7_c3_io9_only_pulldown_is_warn():
    f = hits(_c3_board([res("R1", "10k")], {"IO9": ["U1.2", "R1.1"], "GND": ["R1.2"]}), "R07")
    assert [x.title for x in f] == ["U1 IO9 上电为低"]


def test_p7_c3_io9_floating_is_silent_and_io0_is_not_a_strap_on_c3():
    assert hits(_c3_board([], {}), "R07") == []


def test_p7_c3_io9_pullup_with_download_button_clean():
    ir = _c3_board([res("R1", "10k"), part("SW1", ["1:1", "2:2"], title="KEY")],
                   {"IO9": ["U1.2", "R1.1", "SW1.1"], "3V3": ["R1.2"], "GND": ["SW1.2"]})
    assert hits(ir, "R07") == []


def test_p7_io9_on_classic_esp32_is_ordinary_gpio():
    ir = _c3_board([res("R2", "10k")], {"GND": ["U1.2"], "IO0": ["U1.3", "R2.1"], "3V3": ["R2.2"]},
                   title="ESP32-WROOM-32E")
    assert hits(ir, "R07") == []


def test_p7_classic_esp32_io0_floating_still_warns():
    f = hits(_c3_board([], {}, title="ESP32-WROOM-32E"), "R07")
    assert [x.severity for x in f] == ["WARN"] and "IO0" in f[0].title


def test_p7_esp_substring_no_longer_makes_io0_a_strap():
    """以前用 "ESP" in 文本 判 ESP，会把名字里带 ESP 的别家 MCU 的 IO0 当启动脚。"""
    mcu = part("U1", ["1:IO0", "2:GND", "3:VDD"], title="RESPONDER MCU")
    assert hits(make_ir([mcu], {"GND": ["U1.2"]}), "R07") == []


# ================================================================== ⑥ R13 成对信号线短路
def _mcu(ref="U1", pins=("1:SDA", "2:SCL", "3:TXD", "4:RXD", "5:GND", "6:VCC")):
    return part(ref, list(pins), title="XX")


def test_p6_registered_as_r13_error_with_source():
    spec = RULES["R13"]
    assert spec.severity == "ERROR" and spec.source and "短路" in spec.name


def test_p6_sda_scl_shorted_on_one_chip_is_error():
    ir = make_ir([_mcu(), res("R1", "4.7k")], {"I2C": ["U1.1", "U1.2", "R1.1"], "3V3": ["R1.2"]})
    f = hits(ir, "R13")
    assert len(f) == 1 and f[0].severity == "ERROR" and f[0].title == "I²C 的 SDA 与 SCL 短路"
    assert f[0].refs == ["U1"] and f[0].nets == ["I2C"]


def test_p6_sda_of_one_chip_on_scl_of_another_is_error():
    ir = make_ir([_mcu("U1"), _mcu("U2")], {"SCL": ["U1.1", "U2.2"]})
    f = hits(ir, "R13")
    assert [x.severity for x in f] == ["ERROR"] and f[0].refs == ["U1", "U2"]


@pytest.mark.parametrize("a,b", [("I2C1_SDA", "I2C1_SCL"), ("SDA1", "SCL1"), ("I2C_SDA", "SCL"), ("sda", "scl")])
def test_p6_i2c_name_variants(a, b):
    ir = make_ir([_mcu(pins=("1:" + a, "2:" + b, "3:GND"))], {"N1": ["U1.1", "U1.2"]})
    assert [x.severity for x in hits(ir, "R13")] == ["ERROR"]


def test_p6_proper_i2c_bus_clean():
    ir = make_ir([_mcu("U1"), _mcu("U2")], {"SDA": ["U1.1", "U2.1"], "SCL": ["U1.2", "U2.2"]})
    assert hits(ir, "R13") == []


@pytest.mark.parametrize("rail", ["GND", "3V3", "VCC"])
def test_p6_unused_pins_tied_to_rail_are_silent(rail):
    ir = make_ir([_mcu()], {rail: ["U1.1", "U1.2", "U1.3", "U1.4"]})
    assert hits(ir, "R13") == []


def test_p6_uart_loopback_on_one_chip_is_warn():
    ir = make_ir([_mcu()], {"UART": ["U1.3", "U1.4"]})
    f = hits(ir, "R13")
    assert len(f) == 1 and f[0].severity == "WARN" and f[0].title == "串口的 TXD 与 RXD 短路" and f[0].refs == ["U1"]


def test_p6_uart_crossover_between_chips_is_clean():
    ir = make_ir([_mcu("U1"), _mcu("U2")], {"N1": ["U1.3", "U2.4"], "N2": ["U1.4", "U2.3"]})
    assert hits(ir, "R13") == []


@pytest.mark.parametrize("a,b", [("UART1_TX", "UART1_RX"), ("USART2_TXD", "USART2_RXD"), ("TX", "RX"), ("TXD0", "RXD0")])
def test_p6_uart_name_variants(a, b):
    ir = make_ir([_mcu(pins=("1:" + a, "2:" + b, "3:GND"))], {"N1": ["U1.1", "U1.2"]})
    assert [x.severity for x in hits(ir, "R13")] == ["WARN"]


def _two_uart_mcu():
    return part("U1", ["1:UART1_TX", "2:UART1_RX", "3:UART2_TX", "4:UART2_RX", "5:GND"], title="XX")


def test_p6_cross_channel_uart_on_one_chip_is_clean():
    """复核建议：同一芯片 UART1_TX→UART2_RX、UART2_TX→UART1_RX 是正常的跨串口互连，不是自环。"""
    ir = make_ir([_two_uart_mcu()], {"N1": ["U1.1", "U1.4"], "N2": ["U1.3", "U1.2"]})
    assert hits(ir, "R13") == []


def test_p6_same_channel_loopback_still_warns_with_two_uarts():
    ir = make_ir([_two_uart_mcu()], {"N1": ["U1.1", "U1.2"]})
    f = hits(ir, "R13")
    assert [x.severity for x in f] == ["WARN"] and f[0].refs == ["U1"]


@pytest.mark.parametrize("a,b", [("UART1_TX", "UART2_RX"), ("USART1_TXD", "USART3_RXD"), ("TXD0", "RXD1"),
                                 ("TX1", "RX2"), ("UART1_TX", "RXD")])
def test_p6_uart_different_or_unclear_channel_is_silent(a, b):
    ir = make_ir([_mcu(pins=("1:" + a, "2:" + b, "3:GND"))], {"N1": ["U1.1", "U1.2"]})
    assert hits(ir, "R13") == []


@pytest.mark.parametrize("a,b", [("TXEN", "RXD"), ("TXD", "RXER"), ("SDATA", "SCL"), ("SDA", "SCLK"), ("1", "2"),
                                 ("MOSI", "MISO")])
def test_p6_lookalike_names_are_silent(a, b):
    ir = make_ir([_mcu(pins=("1:" + a, "2:" + b, "3:GND"))], {"N1": ["U1.1", "U1.2"]})
    assert hits(ir, "R13") == []


def test_p6_usb_data_short_is_left_to_r02():
    ir = make_ir([part("U3", ["1:D+", "2:D-"])], {"N1": ["U3.1", "U3.2"]})
    assert hits(ir, "R13") == [] and titled(hits(ir, "R02"), "短路")


def test_p6_one_net_reports_each_pair_once():
    ir = make_ir([_mcu("U1"), _mcu("U2")], {"MESS": ["U1.1", "U1.2", "U2.1", "U2.2"]})
    f = hits(ir, "R13")
    assert len(f) == 1 and f[0].refs == ["U1", "U2"]


# ================================================================== 合起来：一块接对的板子 13 条规则全静音
def test_good_board_with_all_patched_features_is_silent():
    """把补丁涉及的器件按正确接法放在一块板上跑全部规则：不许因为补丁多出任何一条发现。"""
    typec = part("J1", ["A5:CC1", "B5:CC2", "A1:GND", "A4:VBUS", "A6:DP1", "B6:DP2", "A7:DN1", "B7:DN2"],
                 title="TYPE-C-16P")
    ch340 = part("U3", ["1:GND", "5:UD+", "6:UD-", "4:V3", "16:VCC", "2:TXD", "3:RXD"], title="CH340C")
    ldo = part("U2", ["1:GND", "2:VOUT", "3:VIN"], title="AMS1117-3.3")
    mcu = part("U1", ["1:NRST", "2:BOOT0", "3:PA0", "4:VDD", "5:VSS", "6:SDA", "7:SCL", "8:RX", "9:TX"],
               title="STM32F103C8T6")
    eeprom = part("U4", ["1:SDA", "2:SCL", "3:VCC", "4:GND"], title="AT24C02")
    led = part("D1", ["1:A", "2:K"], title="LED-0603", **{"Illumination Color": "红"})
    parts = [typec, ch340, ldo, mcu, eeprom, led,
             res("R1", "5.1k"), res("R2", "5.1k"), res("R3", "10k"), res("R4", "10k"), res("R5", "1k"),
             res("R6", "4.7k"), res("R7", "4.7k"),
             cap("C1", "10uF"), cap("C2", "10uF"), cap("C3"), cap("C4"), cap("C5"), cap("C6")]
    nets = {
        "CC1": ["J1.A5", "R1.1"], "CC2": ["J1.B5", "R2.1"],
        "USB_DP": ["J1.A6", "J1.B6", "U3.5"], "USB_DN": ["J1.A7", "J1.B7", "U3.6"],
        "VBUS": ["J1.A4", "U3.16", "U2.3", "C1.1"],
        "3V3": ["U2.2", "C2.1", "U1.4", "C3.1", "U4.3", "R3.2", "R5.1", "R6.2", "R7.2"],
        "V3": ["U3.4", "C4.1"],
        "NRST": ["U1.1", "R3.1", "C5.1"], "BOOT0": ["U1.2", "R4.1"],
        "LED_A": ["R5.2", "D1.1"],
        "SDA": ["U1.6", "U4.1", "R6.1"], "SCL": ["U1.7", "U4.2", "R7.1"],
        "UART_TX": ["U1.9", "U3.3"], "UART_RX": ["U1.8", "U3.2"],
        "PA0": ["U1.3", "C6.1"],
        "GND": ["J1.A1", "R1.2", "R2.2", "U3.1", "U2.1", "C1.2", "C2.2", "U1.5", "C3.2", "U4.4", "C4.2",
                "C5.2", "R4.2", "D1.2", "C6.2"],
    }
    f, ran = run_rules(make_ir(parts, nets))
    assert len(ran) == 13
    assert [(x.rule, x.severity, x.title) for x in f] == []
