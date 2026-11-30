"""Derive station usage from the KEPCO charger code snapshot."""

import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile


DATA = Path(__file__).resolve().parents[2] / "data" / "ev"


def prepare_usage(chargers: Path, codes: Path, output: Path) -> Counter:
    if output.resolve() in {chargers.resolve(), codes.resolve()}:
        raise ValueError("The output must differ from both input files.")

    charger_usage = defaultdict(set)
    with codes.open(encoding="cp949", newline="") as stream:
        for row in csv.DictReader(stream):
            key = row["충전소ID"].strip(), row["충전기ID"].strip()
            label = row["충전소용도"].strip()
            if all(key) and label:
                charger_usage[key].add(label)

    station_labels = defaultdict(set)
    charger_counts = Counter()
    known_counts = Counter()
    public_counts = Counter()
    with chargers.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            station_id = row["station_id"]
            labels = charger_usage.get((station_id, row["charger_id"]), set())
            station_labels[station_id].update(labels)
            charger_counts[station_id] += 1
            known_counts[station_id] += bool(labels)
            public_counts[station_id] += labels == {"공용"}

    output.parent.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    with NamedTemporaryFile(dir=output.parent, mode="w", encoding="utf-8-sig", newline="", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(("station_id", "usage", "public_charger_count", "known_charger_count", "charger_count"))
            for station_id in sorted(station_labels, key=int):
                labels = station_labels[station_id]
                known = known_counts[station_id]
                total = charger_counts[station_id]
                if len(labels) > 1:
                    usage = "혼합"
                elif known < total:
                    usage = "미확인"
                else:
                    usage = next(iter(labels))
                counts[usage] += 1
                writer.writerow((station_id, usage, public_counts[station_id], known, total))
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise

    try:
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chargers", type=Path, default=DATA / "processed/kepco-chargers-with-coordinates.csv")
    parser.add_argument("--codes", type=Path, default=DATA / "raw/chargers/kepco-charger-codes-20230531.csv")
    parser.add_argument("--output", type=Path, default=DATA / "processed/kepco-station-usage.csv")
    args = parser.parse_args()
    counts = prepare_usage(args.chargers, args.codes, args.output)
    print(f"Wrote usage for {counts.total():,} stations to {args.output}")


if __name__ == "__main__":
    main()
