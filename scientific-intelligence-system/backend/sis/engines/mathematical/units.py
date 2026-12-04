"""Unit conversion and dimensional checks (Pint). Every physical input states its unit."""

import re
from collections.abc import Sequence

import numpy as np
import pint
from numpy.typing import NDArray

_ureg = pint.UnitRegistry()

# Physical kinds accepted by the engines and their required dimensionality.
DIMENSIONS: dict[str, str] = {
    "shear_rate": "1/[time]",
    "viscosity": "[mass]/[length]/[time]",
    "stress": "[mass]/[length]/[time]**2",
    "pressure": "[mass]/[length]/[time]**2",
    "length": "[length]",
    "time": "[time]",
    "temperature": "[temperature]",
    "flow_rate": "[length]**3/[time]",
    "velocity": "[length]/[time]",
    "density": "[mass]/[length]**3",
    "diffusivity": "[length]**2/[time]",
}

_SAFE_UNIT = re.compile(r"^[A-Za-zµμ0-9_*/^.\-\s()·]{1,40}$")


class UnitError(ValueError):
    """Unknown unit or dimensional inconsistency."""


def to_si(values: float | Sequence[float], unit: str, kind: str) -> NDArray[np.float64]:
    """Convert ``values`` in ``unit`` to SI base units, checking they are of ``kind``."""
    if kind not in DIMENSIONS:
        raise UnitError(f"unknown physical kind '{kind}'")
    if not _SAFE_UNIT.match(unit):
        raise UnitError(f"invalid unit string '{unit[:40]}'")
    try:
        quantity = _ureg.Quantity(np.asarray(values, dtype=float), unit.replace("·", "*"))
    except Exception as exc:  # pint raises several unrelated exception types on bad input
        raise UnitError(f"cannot interpret unit '{unit}': {exc}") from exc
    if not quantity.check(DIMENSIONS[kind]):
        raise UnitError(
            f"dimensional inconsistency: '{unit}' has dimensions {quantity.dimensionality}, "
            f"but a {kind} requires {DIMENSIONS[kind]}"
        )
    return np.asarray(quantity.to_base_units().magnitude, dtype=float)


def scalar_to_si(value: float, unit: str, kind: str) -> float:
    return float(to_si(value, unit, kind))


def is_known_unit(unit: str) -> bool:
    """True when the unit engine can interpret ``unit``. Used for variables of arbitrary
    physical kind (e.g. regression inputs), where no dimensional check is possible but an
    unrecognised unit should still be reported to the user."""
    if unit.strip().lower() == "dimensionless":
        return True
    if not _SAFE_UNIT.match(unit):
        return False
    try:
        _ureg.Quantity(1.0, unit.replace("·", "*"))
    except Exception:  # pint raises several unrelated exception types on bad input
        return False
    return True

def convert(value: float, from_unit: str, to_unit: str) -> float:
    """Convert between two units of the same physical dimension. Identical unit strings
    pass through unchanged (so labels the unit engine does not know can still be compared
    with themselves); anything else must be interpretable and dimensionally compatible."""
    if from_unit.strip() == to_unit.strip():
        return float(value)
    if not (is_known_unit(from_unit) and is_known_unit(to_unit)):
        raise UnitError(
            f"cannot convert '{from_unit[:40]}' to '{to_unit[:40]}': not both are units the "
            "unit engine recognises"
        )
    try:
        quantity = _ureg.Quantity(float(value), from_unit.replace("·", "*"))
        return float(quantity.to(to_unit.replace("·", "*")).magnitude)
    except Exception as exc:  # pint raises several unrelated exception types
        raise UnitError(
            f"dimensional inconsistency: '{from_unit}' cannot be converted to '{to_unit}'"
        ) from exc
