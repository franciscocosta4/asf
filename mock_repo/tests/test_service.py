import pytest

from app.service import apply_discount, total


def test_apply_discount():
    assert apply_discount(100, 10) == 90.0


def test_apply_discount_sem_desconto():
    assert apply_discount(50, 0) == 50.0


def test_apply_discount_invalido():
    with pytest.raises(ValueError):
        apply_discount(100, 150)


def test_total():
    assert total([10.5, 20.25]) == 30.75
