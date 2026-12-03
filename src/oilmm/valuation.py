"""European futures options in USD/barrel with explicit Black and normal domains."""

from math import exp, isfinite, log, pi, sqrt
from scipy.optimize import brentq
from scipy.special import ndtr


def price(future: float, strike: float, years: float, vol: float, discount: float, *,
          right: str, model: str) -> float:
    if (not all(isfinite(value) for value in (future, strike, years, vol, discount))
            or years < 0 or vol < 0 or discount <= 0 or right not in {"call", "put"}
            or model not in {"black76", "normal"}):
        raise ValueError("invalid European futures option inputs")
    if model == "black76" and min(future, strike) <= 0:
        raise ValueError("Black-76 requires positive future and strike")
    sign = 1 if right == "call" else -1
    spread = future - strike
    width = vol * sqrt(years)
    if width == 0:
        return discount * max(sign * spread, 0)
    if model == "normal":
        z = sign * spread / width
        return max(0., discount * (sign * spread * ndtr(z) + width * exp(-z*z/2) / sqrt(2*pi)))
    d1 = (log(future) - log(strike)) / width + width / 2
    d2 = d1 - width
    return max(0., discount * sign * (future * ndtr(sign * d1) - strike * ndtr(sign * d2)))


def implied(
    premium: float, future: float, strike: float, years: float, discount: float, *, right: str, model: str,
) -> float:
    floor = price(future, strike, years, 0., discount, right=right, model=model)
    if not isfinite(premium) or premium < floor or years <= 0:
        raise ValueError("implied volatility requires a valid premium and positive tenor")
    if model == "black76" and premium >= discount * (future if right == "call" else strike):
        raise ValueError("premium at or above the Black-76 upper bound")
    if premium == floor:
        return 0.
    def error(vol: float) -> float:
        return price(future, strike, years, vol, discount, right=right, model=model) - premium
    high = 1.0
    while high < 1e7 and error(high) < 0:
        high *= 2
    if error(high) < 0:
        raise ArithmeticError("could not bracket implied volatility")
    return float(brentq(error, 0, high, xtol=1e-12))


def delta(future: float, strike: float, years: float, vol: float, discount: float, *,
          right: str, model: str) -> float:
    price(future, strike, years, vol, discount, right=right, model=model)
    width = vol * sqrt(years)
    if width <= 0:
        raise ValueError("smooth delta requires positive total volatility")
    sign = 1 if right == "call" else -1
    d = (future - strike) / width if model == "normal" else (log(future) - log(strike)) / width + width/2
    return float(discount * sign * ndtr(sign * d))
