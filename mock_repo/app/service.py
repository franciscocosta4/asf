"""Funções de preço do serviço de exemplo."""


def apply_discount(price: float, percent: float) -> float:
    """Aplica uma percentagem de desconto a um preço."""
    if percent < 0 or percent > 100:
        raise ValueError("a percentagem tem de estar entre 0 e 100")
    return round(price * (1 - percent / 100), 2)


def total(prices: list[float]) -> float:
    """Soma uma lista de preços, arredondada a dois decimais."""
    return round(sum(prices), 2)
