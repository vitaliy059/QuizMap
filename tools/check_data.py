"""Check site/data for missing fields, id mismatches and broken links. Exits 1 on problems."""

import json
import sys

from build_countries import NO_CARD
from common import DATA

KINDS = {"un", "observer", "partial", "dependency"}


def load(name: str):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def main() -> None:
    problems = []
    countries = load("countries.json")["countries"]
    ids = [country["id"] for country in countries]
    known = set(ids)
    shapes = [g["id"] for g in load("world.topo.json")["objects"]["countries"]["geometries"]]

    for name, values in (("countries.json", ids), ("world.topo.json", shapes)):
        problems += [f"{name}: duplicate id {i}" for i in sorted({i for i in values if values.count(i) > 1})]
    problems += [f"{i}: on the map but not in countries.json" for i in sorted(set(shapes) - known - NO_CARD)]
    problems += [f"{i}: in countries.json but not on the map" for i in sorted(known - set(shapes))]

    for country in countries:
        id_, kind = country["id"], country.get("kind")
        if not country.get("name"):
            problems.append(f"{id_}: no name")
        if kind not in KINDS:
            problems.append(f"{id_}: unknown kind {kind}")
        if kind == "un" and not country.get("capital"):
            problems.append(f"{id_}: no capital")
        if (kind == "dependency") != ("sovereign" in country):
            problems.append(f"{id_}: 'sovereign' must be present for dependencies and only for them")
        if "sovereign" in country and country["sovereign"] not in known:
            problems.append(f"{id_}: unknown sovereign {country['sovereign']}")
        for field in ("population", "gdpPerCapita"):
            if field in country and not (country[field]["value"] > 0 and country[field]["year"] > 1990):
                problems.append(f"{id_}: implausible {field}")

    if (un_members := sum(c.get("kind") == "un" for c in countries)) != 193:
        problems.append(f"{un_members} UN members instead of 193")

    for id_, files in load("media.json").items():
        if id_ not in known:
            problems.append(f"media.json: unknown country {id_}")
        for path in files.values():
            if not (DATA.parent / path).is_file():
                problems.append(f"media.json: {id_}: missing file {path}")

    print("\n".join(problems) or f"OK: {len(ids)} countries, {len(shapes)} shapes")
    for field in ("capital", "currency", "population", "gdpPerCapita"):
        missing = [c["id"] for c in countries if field not in c]
        print(f"without {field} ({len(missing)}): {' '.join(missing)}")
    sys.exit(bool(problems))


if __name__ == "__main__":
    main()
