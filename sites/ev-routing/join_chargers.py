"""Join KEPCO station coordinates and charger power by station ID."""

import argparse
import csv
import io
import math
from pathlib import Path
from tempfile import NamedTemporaryFile


DATA = Path(__file__).resolve().parents[2] / "data/ev"
STATIONS = DATA / "raw/chargers/kepco-stations-20251231.csv"
CAPACITY = DATA / "raw/chargers/kepco-charger-capacity-20240603.csv"
OUTPUT = DATA / "processed/kepco-chargers-with-coordinates.csv"
STATION_FIELDS = ("충전소 아이디", "충전소명", "충전소주소", "위도", "경도")
CHARGER_FIELDS = ("충전소ID", "충전기ID", "충전기용량(kw)", "충전기명")
OUTPUT_FIELDS = ("station_id", "charger_id", "station_name", "station_address",
                 "latitude", "longitude", "rated_power_kw", "charger_label")


def records(path, fields):
    raw = path.read_bytes()
    try:
        contents = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        contents = raw.decode("cp949")
    reader = csv.DictReader(io.StringIO(contents, newline=""))
    missing = set(fields) - set(reader.fieldnames or ())
    if missing:
        raise ValueError(f"{path.name}: missing columns {', '.join(sorted(missing))}")
    for row in reader:
        if None in row or any(not (row[field] or "").strip() for field in fields):
            raise ValueError(f"{path.name}, line {reader.line_num}: empty field or unexpected column")
        yield tuple(row[field] for field in fields)


def join_chargers(stations: Path, capacity: Path, output: Path) -> tuple[int, int, int]:
    """Return matched station count, matched charger count and unmatched charger count."""
    if output.resolve() in {stations.resolve(), capacity.resolve()}:
        raise ValueError("The output must differ from both input files.")
    locations = {}
    for key, name, address, lat, lon in records(stations, STATION_FIELDS):
        key = key.strip()
        if key in locations:
            raise ValueError(f"Duplicate station ID {key} in {stations.name}")
        if not (-90 <= float(lat) <= 90 and -180 <= float(lon) <= 180):
            raise ValueError(f"Invalid coordinates at station {key}")
        locations[key] = (name, address, lat, lon)

    seen_chargers, matched = set(), set()
    skipped = written = 0
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile("w", encoding="utf-8-sig", newline="", dir=output.parent,
                                delete=False) as stream:
            temporary = Path(stream.name)
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(OUTPUT_FIELDS)
            for key, charger, power, label in records(capacity, CHARGER_FIELDS):
                key, charger = key.strip(), charger.strip()
                if (key, charger) in seen_chargers:
                    raise ValueError(f"Duplicate charger ({key}, {charger}) in {capacity.name}")
                seen_chargers.add((key, charger))
                if key not in locations:
                    skipped += 1
                    continue
                kw = float(power)
                if not math.isfinite(kw) or kw <= 0:
                    raise ValueError(f"Invalid power for charger ({key}, {charger})")
                writer.writerow((key, charger, *locations[key], power, label))
                matched.add(key)
                written += 1
            if not written:
                raise ValueError("No charger matched a station by ID.")
        temporary.replace(output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return len(matched), written, skipped


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stations", type=Path, default=STATIONS)
    parser.add_argument("--capacity", type=Path, default=CAPACITY)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    try:
        stations, chargers, skipped = join_chargers(args.stations, args.capacity, args.output)
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(1, f"{error}\n")
    print(f"Wrote {chargers:,} chargers at {stations:,} stations to {args.output}. "
          f"Skipped {skipped:,} chargers without a matching station ID.")


if __name__ == "__main__":
    main()
