"""Pack content/facts/<id>.json into a few regional files in site/data/facts.

An artifact version holds at most 512 files, so a file per country does not fit.
"""

import json
import sys

from common import DATA, ROOT, natural_earth_features, write_json

SOURCES = ROOT / "content" / "facts"
PACKS = DATA / "facts"
MAX_PACK_KB = 350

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
    "Northern Africa": "africa",
    "Western Africa": "africa",
    "Middle Africa": "africa",
    "Eastern Africa": "africa",
    "Southern Africa": "africa",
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
PACK_BY_ID = {"gs": "america-south", "hm": "africa", "io": "africa", "ioa": "asia-south", "tf": "africa"}


def published(content: dict) -> dict:
    """The facts without their sources: the page does not show them, and anyone can read what is in the artifact."""

    def strip(facts: list[dict]) -> list[dict]:
        return [{key: value for key, value in fact.items() if key != "source"} for fact in facts]

    result = dict(content)
    if "country" in content:
        result["country"] = strip(content["country"])
    if "cities" in content:
        result["cities"] = {city: strip(facts) for city, facts in content["cities"].items()}
    return result


def main() -> None:
    subregions = {feature["id"]: feature["properties"]["SUBREGION"] for feature in natural_earth_features()}
    index, packs = {}, {}
    for path in sorted(SOURCES.glob("*.json")):
        id_ = path.stem
        index[id_] = PACK_BY_ID.get(id_) or PACK_BY_SUBREGION[subregions[id_]]
        packs.setdefault(index[id_], {})[id_] = published(json.loads(path.read_text(encoding="utf-8")))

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
