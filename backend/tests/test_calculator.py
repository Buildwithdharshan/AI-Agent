import pytest

from app.services.calculator_service import CalculationError, safe_calculate


def test_basic_arithmetic():
    assert safe_calculate("2 + 3 * 4")["result"] == 14
    assert safe_calculate("(2 + 3) * 4")["result"] == 20
    assert safe_calculate("10 / 4")["result"] == 2.5
    assert safe_calculate("10 // 3")["result"] == 3
    assert safe_calculate("10 % 3")["result"] == 1
    assert safe_calculate("2^8")["result"] == 256


def test_functions_and_percentages():
    assert safe_calculate("sqrt(144) + 15% of 200")["result"] == 42
    assert safe_calculate("factorial(5)")["result"] == 120
    assert safe_calculate("round(pi, 2)")["result"] == 3.14
    assert safe_calculate("square root of 81")["result"] == 9


def test_rejects_unsafe_code():
    unsafe_inputs = [
        "__import__('os').system('echo hi')",
        "open('/etc/passwd')",
        "eval('1+1')",
        "[x for x in range(10)]",
        "10 ** 5000",
        "1 / 0",
    ]
    for expr in unsafe_inputs:
        with pytest.raises(CalculationError):
            safe_calculate(expr)
