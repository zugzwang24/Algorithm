"""Join published KEPCO member guide rates to the existing charger snapshot."""

from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CHARGER_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "ev" / "processed" / "kepco-chargers-with-coordinates.csv"
)
_TARIFF = json.loads((Path(__file__).with_name("web") / "charging-tariff.json").read_text(encoding="utf-8"))
TARIFF_SOURCE_URL = _TARIFF["sourceUrl"]
TARIFF_AS_OF = _TARIFF["asOf"]
TARIFF_OPERATOR = _TARIFF["operator"]
TARIFF_PAYMENT_PROFILE = _TARIFF["paymentProfile"]
TARIFF_TIERS = tuple((tier["ratedKwBelow"], tier["tenthsOfWonPerKwh"]) for tier in _TARIFF["tiers"])


@dataclass(frozen=True)
class Charger:
    station_id: str
    charger_id: str
    rated_power_kw: float
    price_tenths_per_kwh: int

    def wait_seconds(self, seed: int | None) -> int:
        from route_engine import wait_seconds

        return wait_seconds(seed, f"charger:{self.station_id}:{self.charger_id}")


def tariff_tenths_per_kwh(rated_power_kw: float) -> int:
    if not math.isfinite(rated_power_kw) or rated_power_kw <= 0:
        raise ValueError("Rated charging power must be positive and finite")
    return next(price for upper_bound, price in TARIFF_TIERS if upper_bound is None or rated_power_kw < upper_bound)


def load_chargers(path: Path = DEFAULT_CHARGER_PATH) -> dict[str, tuple[Charger, ...]]:
    """Return each charger option grouped by the snapshot's station ID."""
    by_station: dict[str, dict[str, Charger]] = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        required = {"station_id", "charger_id", "rated_power_kw"}
        if not required.issubset(rows.fieldnames or ()):
            raise ValueError(f"{path}: expected columns {', '.join(sorted(required))}")
        for row in rows:
            station_id = (row["station_id"] or "").strip()
            charger_id = (row["charger_id"] or "").strip()
            if not station_id or not charger_id:
                raise ValueError(f"{path}:{rows.line_num}: missing station or charger ID")
            try:
                rated_power_kw = float(row["rated_power_kw"] or "")
                price = tariff_tenths_per_kwh(rated_power_kw)
            except ValueError as error:
                raise ValueError(f"{path}:{rows.line_num}: invalid rated power") from error
            station_chargers = by_station.setdefault(station_id, {})
            if charger_id in station_chargers:
                raise ValueError(f"{path}:{rows.line_num}: duplicate charger {station_id}/{charger_id}")
            station_chargers[charger_id] = Charger(station_id, charger_id, rated_power_kw, price)

    return {station_id: tuple(chargers[key] for key in sorted(chargers)) for station_id, chargers in by_station.items()}
