"""Pack content/facts/<id>.json into a few regional files in site/data/facts.

An artifact version holds at most 512 files, so a file per country does not fit.
"""

import json
import sys
from collections import defaultdict
from pathlib import Path

from common import DATA, ROOT, natural_earth_features, slug, write_json

SOURCES = ROOT / "content" / "facts"
SIGHT_IMAGES = ROOT / "content" / "sight_images.json"  # generated: article title -> one file
SIGHT_PHOTOS = ROOT / "content" / "sight_photos.json"  # reviewed: article title -> up to three files, the main one first
PACKS = DATA / "facts"
MAX_PACK_KB = 600

# Neighbours share a pack: whoever browses a region downloads it once.
PACK_BY_SUBREGION = {
    "Northern Europe": "europe-west",
    "Western Europe": "europe-west",
    "Southern Europe": "europe-south",
    "Eastern Europe": "europe-east",
    "Western Asia": "asia-west",
    "Central Asia": "asia-central",
    "Eastern Asia": "asia-central",
    "Southern Asia": "asia-south",
    "South-Eastern Asia": "asia-south",
    "Northern Africa": "africa-north-west",
    "Western Africa": "africa-north-west",
    "Middle Africa": "africa-south-east",
    "Eastern Africa": "africa-south-east",
    "Southern Africa": "africa-south-east",
    "Northern America": "america-north",
    "Central America": "america-north",
    "Caribbean": "america-north",
    "South America": "america-south",
    "Australia and New Zealand": "oceania",
    "Melanesia": "oceania",
    "Micronesia": "oceania",
    "Polynesia": "oceania",
}
# Natural Earth files these islands under "Seven seas" instead of a subregion.
PACK_BY_ID = {
    "gs": "america-south",
    "hm": "africa-south-east",
    "io": "africa-south-east",
    "ioa": "asia-south",
    "tf": "africa-south-east",
}


def read_optional(path: Path) -> dict:
    """Facts can be packed before images are collected or reviewed."""
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def sight_photos() -> dict[str, list[str]]:
    """Commons files by article title. The reviewed list replaces the generated photo: that one may be a bad choice."""
    return {title: [name] for title, name in read_optional(SIGHT_IMAGES).items()} | read_optional(SIGHT_PHOTOS)


def sight_ids(country: str, content: dict) -> dict[tuple[str | None, str], str]:
    """Ids for the page address, by city (None for the country's own sights) and name.

    They depend on names only, never on the order in the file: a link must survive an edit of the list.
    """
    by_slug = defaultdict(list)
    for city, sights in ((None, content.get("sights", [])), *content.get("citySights", {}).items()):
        for sight in sights:
            if not (name_slug := slug(sight["name"])):
                sys.exit(f"facts/{country}.json: cannot make an id from the sight name '{sight['name']}'")
            by_slug[name_slug].append((city, sight["name"]))
    by_id = defaultdict(list)
    for name_slug, places in by_slug.items():
        for city, name in places:
            # All namesakes get their city, not just the second one: "second" would depend on the order.
            suffix = f"-{city}" if city and len(places) > 1 else ""
            by_id[f"{country}-{name_slug}{suffix}"].append((city, name))
    return {
        place: id_ if number == 1 else f"{id_}-{number}"
        for id_, places in by_id.items()
        for number, place in enumerate(sorted(places, key=lambda place: place[1]), 1)
    }


def published(country: str, content: dict, photos: dict[str, list[str]]) -> dict:
    """The entries without their sources, which the page does not show; the sights also get ids and photos."""
    ids = sight_ids(country, content)

    def strip(entries: list[dict]) -> list[dict]:
        return [{key: value for key, value in entry.items() if key != "source"} for entry in entries]

    def complete(sights: list[dict], city: str | None = None) -> list[dict]:
        return [
            {"id": ids[city, s["name"]]} | s | ({"images": photos[s["wiki"]]} if s.get("wiki") in photos else {})
            for s in strip(sights)
        ]

    result = dict(content)
    if "country" in content:
        result["country"] = strip(content["country"])
    if "cities" in content:
        result["cities"] = {city: strip(facts) for city, facts in content["cities"].items()}
    if "sights" in content:
        result["sights"] = complete(content["sights"])
    if "citySights" in content:
        result["citySights"] = {city: complete(sights, city) for city, sights in content["citySights"].items()}
    return result


def main() -> None:
    subregions = {feature["id"]: feature["properties"]["SUBREGION"] for feature in natural_earth_features()}
    photos = sight_photos()
    index, packs = {}, {}
    for path in sorted(SOURCES.glob("*.json")):
        id_ = path.stem
        index[id_] = PACK_BY_ID.get(id_) or PACK_BY_SUBREGION[subregions[id_]]
        packs.setdefault(index[id_], {})[id_] = published(id_, json.loads(path.read_text(encoding="utf-8")), photos)

    # Packs of an earlier grouping would stay published otherwise.
    for path in PACKS.glob("*.json"):
        path.unlink()
    write_json(PACKS / "index.json", index, separators=(",", ":"))
    too_big = False
    for name, countries in sorted(packs.items()):
        path = PACKS / f"{name}.json"
        write_json(path, countries, separators=(",", ":"))
        size = path.stat().st_size / 1024
        too_big |= size > MAX_PACK_KB
        print(f"{name}: {len(countries)} countries, {size:.0f} KB{' - TOO BIG, split it' if size > MAX_PACK_KB else ''}")
    sys.exit(too_big)


if __name__ == "__main__":
    main()
