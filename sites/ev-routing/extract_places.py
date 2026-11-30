"""Extract named places for the local EV planner's location search."""

import argparse
import csv
from pathlib import Path
from tempfile import NamedTemporaryFile

import osmium


DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "ev"
PLACE_TYPES = {
    ("place", "city"): "도시",
    ("place", "town"): "시내",
    ("place", "village"): "마을",
    ("place", "hamlet"): "마을",
    ("place", "suburb"): "지역",
    ("place", "quarter"): "지역",
    ("place", "neighbourhood"): "동네",
    ("railway", "station"): "철도역",
    ("railway", "halt"): "철도역",
    ("amenity", "bus_station"): "버스 터미널",
    ("amenity", "townhall"): "공공청사",
    ("amenity", "university"): "대학교",
    ("amenity", "hospital"): "병원",
    ("amenity", "library"): "도서관",
    ("aeroway", "aerodrome"): "공항",
    ("tourism", "attraction"): "명소",
}


class PlaceWriter(osmium.SimpleHandler):
    def __init__(self, writer):
        super().__init__()
        self.writer = writer
        self.count = 0

    def node(self, node):
        if not node.location.valid():
            return
        tags = node.tags
        name = (tags.get("name:ko") or tags.get("name") or "").strip()
        if not name:
            return
        detail = next((category for (key, value), category in PLACE_TYPES.items() if tags.get(key) == value), None)
        if detail is None:
            return
        aliases = set()
        for key in ("name", "name:ko", "name:en", "alt_name", "official_name"):
            aliases.update(part.strip() for part in (tags.get(key) or "").split(";") if part.strip())
        aliases.discard(name)
        self.writer.writerow((node.location.lat, node.location.lon, name, detail, "|".join(sorted(aliases))))
        self.count += 1


def extract_places(osm_path: Path, output: Path) -> int:
    if osm_path.resolve() == output.resolve():
        raise ValueError("Input and output must differ.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, mode="w", encoding="utf-8-sig", newline="", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(("lat", "lon", "label", "detail", "aliases"))
            places = PlaceWriter(writer)
            places.apply_file(str(osm_path), filters=[
                osmium.filter.KeyFilter("name", "name:ko"),
                osmium.filter.TagFilter(*PLACE_TYPES),
            ])
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    return places.count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--osm", type=Path, default=DATA_DIR / "raw/osm/south-korea-261128.osm.pbf")
    parser.add_argument("--output", type=Path, default=DATA_DIR / "processed/osm-places.csv")
    args = parser.parse_args()
    print(f"Wrote {extract_places(args.osm, args.output):,} named places to {args.output}")


if __name__ == "__main__":
    main()
