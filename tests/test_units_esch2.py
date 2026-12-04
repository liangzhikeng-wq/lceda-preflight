import pytest

from lceda_preflight import esch2, units
from lceda_preflight.errors import ProjectParseError


@pytest.mark.parametrize("text,expect", [
    ("5.1kΩ", 5100.0), ("5.1k", 5100.0), ("4K7", 4700.0), ("4k7", 4700.0), ("330Ω", 330.0), ("10", 10.0),
    ("100kΩ", 1e5), ("1M", 1e6), ("0R", 0.0), ("4R7", 4.7),
])
def test_ohms(text, expect):
    assert units.ohms(text) == pytest.approx(expect)


@pytest.mark.parametrize("text,expect", [
    ("100nF", 100e-9), ("10uF", 10e-6), ("10µF", 10e-6), ("22pF", 22e-12), ("0.1uF", 0.1e-6), ("1u", 1e-6),
    ("100nF ±10%", 100e-9),
])
def test_farads(text, expect):
    assert units.farads(text) == pytest.approx(expect)


@pytest.mark.parametrize("text", ["", None, "abc", "N/A", "-"])
def test_unparseable_values_return_none(text):
    assert units.ohms(text) is None and units.farads(text) is None and units.volts(text) is None


def test_volts_and_close():
    assert units.volts("3.3V") == pytest.approx(3.3)
    assert units.volts("10uF") is None
    assert units.close(5100, 5000, 0.05) and not units.close(5100, 10000, 0.05)


# ---- .esch2 解析
GOOD = ('{"type":"DOCHEAD"}||{"docType":"SCH_PAGE","uuid":"abc"}|\n'
        '{"type":"META","id":"m1"}||{"title":"P1"}|\n'
        '{"type":"WIRE","id":"w1"}||{"x":1}|\n')


def test_parse_good_text():
    docs = esch2.parse_text(GOOD, "t.esch2")
    assert len(docs) == 1 and docs[0].doc_type == "SCH_PAGE" and docs[0].uuid == "abc"
    assert ("WIRE", "w1") in docs[0].latest()


def test_later_record_overrides_and_empty_body_is_tombstone():
    text = GOOD + '{"type":"WIRE","id":"w1"}||{"x":2}|\n{"type":"META","id":"m1"}||{}|\n'
    st = esch2.parse_text(text, "t")[0].latest()
    assert st[("WIRE", "w1")]["x"] == 2
    assert ("META", "m1") not in st


def test_bad_json_line_reports_line_number():
    bad = GOOD + '{"type":"WIRE","id":"w2"}||{"x":\n'
    with pytest.raises(ProjectParseError) as ei:
        esch2.parse_text(bad, "t.esch2")
    assert ei.value.issues and ei.value.issues[0]["line"] == 4


def test_no_dochead_is_error():
    with pytest.raises(ProjectParseError):
        esch2.parse_text("this is not a schematic\n", "t.esch2")
