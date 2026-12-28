import math

import pytest

from replicaudit.numeric import AGREE, DIFFER, UNDETERMINED, compare, compare_count, p_value, parse, sign_of


@pytest.mark.parametrize("text,value,ulp", [
    ("-.042", -0.042, 0.001), ("\u2212.042", -0.042, 0.001), ("\u20130.5", -0.5, 0.1), ("1,234.5", 1234.5, 0.1), ("(0.011)", 0.011, 0.001),
    ("[0.011]", 0.011, 0.001), ("0.05**", 0.05, 0.01), ("1.2e-05", 1.2e-5, 1e-6), ("1.2 \u00d7 10\u22125", 1.2e-5, 1e-6), ("1.2 x 10^-5", 1.2e-5, 1e-6),
    ("1.2\u00d710\u207b\u2075", 1.2e-5, 1e-6), ("12", 12, 1), ("+3.10", 3.1, 0.01), ("5.", 5, 1)])
def test_parse(text, value, ulp):
    p = parse(text)
    assert float(p.value) == pytest.approx(value) and float(p.ulp) == pytest.approx(ulp)


@pytest.mark.parametrize("text", ["", "NA", "n/a", "nan", "inf", "-Inf", ".", "--", "abc", "1.2.3", "12,34.5", None, float("nan"), float("inf"), True])
def test_unusable_values_are_not_numbers(text):
    assert parse(text) is None
    assert compare("0.5", text) == UNDETERMINED


def test_marks_and_units():
    assert parse("0.05**").stars == "**" and parse("12.5%").unit == "percent" and parse("25 bp").unit == "bp"
    assert parse("<0.001").inequality == "<" and parse("\u2264 .05").inequality == "<="


@pytest.mark.parametrize("paper,value,want", [
    ("-.042", -0.04213, AGREE), ("-.042", -0.0425, AGREE), ("-.042", -0.0415, AGREE), ("-.042", -0.042501, DIFFER), ("-.042", 0.042, DIFFER),
    ("0.05", 0.0549999, AGREE), ("0.050", 0.0549999, DIFFER), ("1,234.5", 1234.549, AGREE), ("1.2e-05", 1.24e-5, AGREE), ("1.2e-05", 1.26e-5, DIFFER),
    ("<0.001", 0.0004, AGREE), ("<0.001", 0.002, DIFFER), (">0.1", 0.3, AGREE)])
def test_rounding_interval(paper, value, want):
    assert compare(paper, value) == want


def test_five_percent_off_is_not_close():
    assert compare("0.100", 0.1049) == DIFFER   # protocol v1 called this "close"


def test_coarser_output_cannot_confirm():
    assert compare("0.0501", "0.05") == UNDETERMINED
    assert compare("0.0501", "0.07") == DIFFER


def test_floating_point_noise():
    assert compare("0.3", 0.1 + 0.2) == AGREE and compare("0.15", 0.145) == AGREE and compare("2.675", 2.675) == AGREE


def test_sample_sizes_are_exact():
    assert compare_count("1,200", 1200) == AGREE and compare_count("1200", "1201") == DIFFER
    assert compare_count("1200", None) == UNDETERMINED and compare_count("1200.5", 1200) == UNDETERMINED


def test_sign_needs_to_survive_rounding():
    assert sign_of("0.00") == 0 and sign_of("-0.01") == -1 and not parse("0.000").informative


def test_p_values_need_a_known_distribution():
    assert p_value(2.0) is None and p_value(2.0, "t") is None and p_value("x", "z") is None
    assert p_value(1.959964, "z") == pytest.approx(.05, abs=1e-6)
    assert p_value(2.228139, "t", 10) == pytest.approx(.05, abs=1e-6)
    assert p_value(math.inf, "z") is None
