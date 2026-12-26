"""Check site/data for missing fields, id mismatches and broken links. Exits 1 on problems."""

import json
import re
import sys
from itertools import pairwise
from math import cos, hypot, inf, radians

from build_countries import NO_CARD
from common import DATA

KINDS = {"un", "observer", "partial", "dependency"}
# The 1:50m coastline cuts off harbours and small islands; a wrong Wikidata match is much farther away.
COAST_TOLERANCE_KM = 10


def load(name: str):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def country_rings(topology: dict) -> dict[str, list[list[tuple[float, float]]]]:
    """Decode the borders into rings of (lon, lat), holes included."""
    (scale_x, scale_y), (left, top) = topology["transform"]["scale"], topology["transform"]["translate"]
    arcs = []
    for deltas in topology["arcs"]:
        x = y = 0
        arc = []
        for dx, dy in deltas:
            x, y = x + dx, y + dy
            arc.append((x * scale_x + left, y * scale_y + top))
        arcs.append(arc)
    rings = {}
    for geometry in topology["objects"]["countries"]["geometries"]:
        polygons = [geometry["arcs"]] if geometry["type"] == "Polygon" else geometry["arcs"]
        rings[geometry["id"]] = [
            [point for index in ring for point in (arcs[index] if index >= 0 else arcs[~index][::-1])]
            for polygon in polygons
            for ring in polygon
        ]
    return rings


def distance_km(lon: float, lat: float, rings: list[list[tuple[float, float]]]) -> float:
    """Distance from a point to a country, 0 inside. Flat approximation, good enough near the border."""
    inside, nearest = False, inf
    shrink = cos(radians(lat))
    for ring in rings:
        for (x1, y1), (x2, y2) in pairwise(ring):
            if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) / (y2 - y1) * (x2 - x1):
                inside = not inside
            ax, ay, dx, dy = (x1 - lon) * shrink, y1 - lat, (x2 - x1) * shrink, y2 - y1
            along = max(0, min(1, -(ax * dx + ay * dy) / ((dx * dx + dy * dy) or 1)))
            nearest = min(nearest, hypot(ax + along * dx, ay + along * dy))
    return 0 if inside else nearest * 111.2


def check_cities(cities: list[dict], countries: list[dict], topology: dict) -> tuple[list[str], list[str]]:
    rings = country_rings(topology)
    known = {country["id"] for country in countries}
    ids = [city["id"] for city in cities]
    with_capital = {city["country"] for city in cities if city["capital"]}
    problems = [f"cities.json: duplicate id {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    problems += [
        f"{c['id']}: no city marked as capital"
        for c in countries
        if c.get("kind") != "dependency" and c.get("capital") and c["id"] not in with_capital
    ]
    warnings = []
    for city in cities:
        id_, country, lat, lon = city["id"], city["country"], city["lat"], city["lon"]
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", id_):
            problems.append(f"{id_}: a city id must fit the URL anchor")
        if city["rank"] not in (1, 2, 3):
            problems.append(f"{id_}: unknown rank {city['rank']}")
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            problems.append(f"{id_}: coordinates out of range")
        if country not in known:
            problems.append(f"{id_}: unknown country {country}")
        elif country in rings and (distance := distance_km(lon, lat, rings[country])) > COAST_TOLERANCE_KM:
            warnings.append(f"{id_}: {distance:.0f} km outside {country}")
    return problems, warnings


def main() -> None:
    problems = []
    countries = load("countries.json")["countries"]
    ids = [country["id"] for country in countries]
    known = set(ids)
    topology = load("world.topo.json")
    shapes = [g["id"] for g in topology["objects"]["countries"]["geometries"]]
    cities = load("cities.json")["cities"]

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

    city_problems, warnings = check_cities(cities, countries, topology)
    problems += city_problems

    for id_, files in load("media.json").items():
        if id_ not in known:
            problems.append(f"media.json: unknown country {id_}")
        for path in files.values():
            if not (DATA.parent / path).is_file():
                problems.append(f"media.json: {id_}: missing file {path}")

    print("\n".join(problems) or f"OK: {len(ids)} countries, {len(shapes)} shapes, {len(cities)} cities")
    for warning in warnings:
        print(f"warning: {warning}")
    for field in ("capital", "currency", "population", "gdpPerCapita"):
        missing = [c["id"] for c in countries if field not in c]
        print(f"without {field} ({len(missing)}): {' '.join(missing)}")
    sys.exit(bool(problems))


if __name__ == "__main__":
    main()
