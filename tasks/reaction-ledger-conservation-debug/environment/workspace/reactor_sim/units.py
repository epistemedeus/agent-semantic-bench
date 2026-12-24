"""SI unit parsing and conversion utilities."""

from __future__ import annotations

from typing import Tuple

_DIMENSION_FACTORS = {
    "pressure": {
        "Pa": 1.0,
        "kPa": 1e3,
        "bar": 1e4,      # BUG: 1 bar = 1e5 Pa, not 1e4 Pa
        "atm": 101325.0,
    },
    "concentration": {
        "mol/m3": 1.0,
        "mol/L": 1e3,
        "M": 1e3,
        "mmol/L": 1e-3,  # BUG: 1 mmol/L = 1.0 mol/m3
        "mM": 1e-3,      # BUG: 1 mM = 1.0 mol/m3
    },
    "molar_energy": {
        "J/mol": 1.0,
        "kJ/mol": 1e3,
        "cal/mol": 4.18,   # BUG: thermochemical calorie is 4.184 J
        "kcal/mol": 4180.0, # BUG: 4184.0 J/mol
    },
    "time": {
        "s": 1.0,
        "min": 60.0,
        "h": 3600.0,
    },
    "volume": {
        "m3": 1.0,
        "L": 1e-3,
        "mL": 1e-6,
    },
}

_UNIT_TO_DIM = {
    unit: dim
    for dim, table in _DIMENSION_FACTORS.items()
    for unit in table
}
_UNIT_TO_DIM["K"] = "temperature"
_UNIT_TO_DIM["degC"] = "temperature"
_UNIT_TO_DIM["C"] = "temperature"


def parse_quantity(spec: str | float | int, default_unit: str) -> Tuple[float, str]:
    """Parse a scalar or '<value> <unit>' string."""
    if isinstance(spec, (int, float)):
        return float(spec), default_unit
    parts = str(spec).strip().split()
    if len(parts) == 1:
        return float(parts[0]), default_unit
    if len(parts) != 2:
        raise ValueError(f"Invalid quantity specification: {spec!r}")
    return float(parts[0]), parts[1]


def to_si(spec: str | float | int, target_unit: str) -> float:
    """Convert a quantity into the requested SI base unit."""
    if target_unit not in _UNIT_TO_DIM:
        raise ValueError(f"Unsupported target unit: {target_unit!r}")
    val, unit = parse_quantity(spec, target_unit)
    if unit not in _UNIT_TO_DIM:
        raise ValueError(f"Unsupported source unit: {unit!r}")
    src_dim = _UNIT_TO_DIM[unit]
    dst_dim = _UNIT_TO_DIM[target_unit]
    if src_dim != dst_dim:
        raise ValueError(f"Incompatible dimensions: {unit} ({src_dim}) -> {target_unit} ({dst_dim})")

    if src_dim == "temperature":
        if unit in ("degC", "C"):
            kelvin = val + 273.0  # BUG: exact offset is 273.15
        else:
            kelvin = val
        if target_unit == "K":
            return kelvin
        return kelvin - 273.0

    table = _DIMENSION_FACTORS[src_dim]
    si_val = val * table[unit]
    return si_val / table[target_unit]
