"""Check site/data and content/facts for missing fields, id mismatches and broken links. Exits 1 on problems."""

import json
import re
import sys
from itertools import pairwise
from math import cos, hypot, inf, radians

from build_countries import NO_CARD
from build_facts import PACKS, SOURCES, published, sight_images
from common import DATA

KINDS = {"un", "observer", "partial", "dependency"}
# The 1:50m coastline cuts off harbours and small islands; a wrong Wikidata match is much farther away.
COAST_TOLERANCE_KM = 10

TOPICS = {"история", "география", "культура", "природа", "экономика", "политика", "люди", "спорт", "наука", "символы"}
SOURCE = re.compile(r"https://(ru|en)\.wikipedia\.org/wiki/(\S+)")
# [[article]] or [[article|the word as it stands in the sentence]]
TERM = re.compile(r"\[\[([^\[\]|]*[^\[\]|\s][^\[\]|]*)(?:\|([^\[\]|]*[^\[\]|\s][^\[\]|]*))?\]\]")
MAX_FACT_LENGTH = 350
MAX_TERMS = 2
MAX_NOTE_LENGTH = 100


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


def bad_image(image) -> bool:
    """The page builds the address itself, so only a bare Commons file name works."""
    return not isinstance(image, str) or not image.strip() or image.startswith("File:") or "http" in image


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
        if "image" in city and bad_image(city["image"]):
            problems.append(f"{id_}: image is not a Commons file name: {city['image']}")
        if country not in known:
            problems.append(f"{id_}: unknown country {country}")
        elif country in rings and (distance := distance_km(lon, lat, rings[country])) > COAST_TOLERANCE_KM:
            warnings.append(f"{id_}: {distance:.0f} km outside {country}")
    return problems, warnings


def check_fact(fact, is_country: bool) -> tuple[list[str], list[str]]:
    fields = {"text", "source"} | ({"topic"} if is_country else set())
    if not isinstance(fact, dict):
        return ["not an object"], []
    problems = [f"unexpected field '{field}'" for field in sorted(fact.keys() - fields)]
    text, source, topic = fact.get("text"), fact.get("source"), fact.get("topic")
    if not isinstance(source, str) or not SOURCE.fullmatch(source):
        problems.append(f"source is not a ru/en Wikipedia article address: {source}")
    if is_country and (not isinstance(topic, str) or topic not in TOPICS):
        problems.append(f"unknown topic {topic}")
    if not isinstance(text, str) or not text.strip():
        return [*problems, "no text"], []
    # Whatever brackets survive the removal of well-formed terms are broken; "[]" is left by "[[[a]]]".
    if re.search(r"\[\[|\]\]|\[\]", TERM.sub("", text)):
        problems.append(f"broken [[term]] markup: {text}")
    warnings = []
    # Readers see the text without markup, so that is what has to be short.
    if (length := len(TERM.sub(lambda term: term[2] or term[1], text))) > MAX_FACT_LENGTH:
        warnings.append(f"{length} characters long")
    if (terms := len(TERM.findall(text))) > MAX_TERMS:
        warnings.append(f"{terms} marked terms")
    return problems, warnings


def check_sight(sight) -> tuple[list[str], list[str]]:
    if not isinstance(sight, dict):
        return ["not an object"], []
    problems = [f"unexpected field '{field}'" for field in sorted(sight.keys() - {"name", "wiki", "note"})]
    problems += [
        f"empty or non-text {field}"
        for field in ("name", "wiki", "note")
        if (field == "name" or field in sight) and not (isinstance(sight.get(field), str) and sight[field].strip())
    ]
    if re.search(r"http|[\[\]]", str(sight.get("wiki", ""))):
        problems.append(f"wiki must be a plain article title: {sight['wiki']}")
    length = len(str(sight.get("note", "")))
    return problems, [f"note is {length} characters long"] if length > MAX_NOTE_LENGTH else []


def check_facts(countries: list[dict], cities: list[dict]) -> tuple[list[str], list[str], str]:
    known = {country["id"] for country in countries}
    city_country = {city["id"]: city["country"] for city in cities}
    images = sight_images()
    problems = [f"sight_images.json: {title}: bad file name {name}" for title, name in images.items() if bad_image(name)]
    warnings = []
    with_article = with_image = 0
    totals = dict.fromkeys(("country", "cities", "sights", "citySights"), 0)
    # Which countries or cities have at least one entry under each key.
    covered = {key: set() for key in totals}
    for path in sorted(SOURCES.glob("*.json")):
        id_, name = path.stem, f"facts/{path.name}"
        if id_ not in known:
            problems.append(f"{name}: unknown country {id_}")
        try:
            content = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as error:
            problems.append(f"{name}: not valid JSON: {error}")
            continue
        if not isinstance(content, dict):
            problems.append(f"{name}: the top level must be an object")
            continue
        problems += [f"{name}: unexpected key '{key}'" for key in sorted(content.keys() - totals.keys())]

        groups = [(key, id_, key, content[key]) for key in ("country", "sights") if key in content]
        for key in ("cities", "citySights"):
            by_city = content.get(key, {})
            if not isinstance(by_city, dict):
                problems.append(f"{name}: '{key}' must be an object")
                continue
            for city, entries in by_city.items():
                if city not in city_country:
                    problems.append(f"{name}: {key}: unknown city {city}")
                elif city_country[city] != id_:
                    problems.append(f"{name}: {key}: city {city} belongs to {city_country[city]}")
                groups.append((key, city, f"{key}.{city}", entries))

        fact_places = {}
        for key, owner, label, entries in groups:
            if not isinstance(entries, list):
                problems.append(f"{name}: {label}: must be a list")
                continue
            totals[key] += len(entries)
            if entries:
                covered[key].add(owner)
            is_fact = key in ("country", "cities")
            # A fact must not repeat anywhere in the file; namesake sights in different cities are fine.
            first_seen = fact_places if is_fact else {}
            for number, entry in enumerate(entries, 1):
                place = f"{label} #{number}"
                entry_problems, entry_warnings = check_fact(entry, key == "country") if is_fact else check_sight(entry)
                problems += [f"{name}: {place}: {problem}" for problem in entry_problems]
                warnings += [f"{name}: {place}: {warning}" for warning in entry_warnings]
                if not is_fact and isinstance(entry, dict) and "wiki" in entry:
                    with_article += 1
                    with_image += entry["wiki"] in images
                field = "text" if is_fact else "name"
                value = entry.get(field) if isinstance(entry, dict) else None
                if isinstance(value, str) and value.strip():
                    if (first := first_seen.setdefault(value.strip(), place)) != place:
                        problems.append(f"{name}: {place}: same {field} as {first}")
        bare = [city for city, country in city_country.items() if country == id_ and city not in covered["cities"]]
        if bare:
            warnings.append(f"{name}: cities without facts: {' '.join(bare)}")

    with_facts = len(covered["country"] & known)
    summary = (
        f"facts: {with_facts} countries have them, {len(known) - with_facts} do not; "
        f"{totals['country']} about countries, {totals['cities']} about cities; "
        f"{len(city_country.keys() - covered['cities'])} cities without facts\n"
        f"sights: {totals['sights']} in countries, {totals['citySights']} in cities; "
        f"{len(city_country.keys() - covered['citySights'])} cities without sights\n"
        f"sight photos: {with_image} of {with_article} sights with an article"
    )
    return problems, warnings, summary


def check_packs() -> list[str]:
    """Compare the published packs with their sources, which must be well-formed by now."""
    if not (PACKS / "index.json").is_file():
        return ["data/facts/index.json: missing, run build_facts.py"]
    index = load("facts/index.json")
    images = sight_images()
    packs = {path.stem: load(f"facts/{path.name}") for path in PACKS.glob("*.json") if path.stem != "index"}
    sources = {path.stem: path for path in sorted(SOURCES.glob("*.json"))}
    problems = []
    for id_, path in sources.items():
        pack = index.get(id_)
        if pack is None:
            problems.append(f"facts/{id_}.json: not in data/facts/index.json")
        elif pack not in packs:
            problems.append(f"facts/{id_}.json: pack data/facts/{pack}.json does not exist")
        elif id_ not in packs[pack]:
            problems.append(f"facts/{id_}.json: not in its pack data/facts/{pack}.json")
        elif packs[pack][id_] != published(json.loads(path.read_text(encoding="utf-8")), images):
            problems.append(f"facts/{id_}.json: data/facts/{pack}.json is out of date")
    problems += [f"data/facts/index.json: {id_} has no source file" for id_ in sorted(index.keys() - sources.keys())]
    problems += [
        f"data/facts/{pack}.json: {id_} does not belong there"
        for pack, countries in sorted(packs.items())
        for id_ in sorted(countries)
        if index.get(id_) != pack
    ]
    return [f"{problem}, run build_facts.py" for problem in problems]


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
        if "anthem" in country and not str(country["anthem"].get("name") or "").strip():
            problems.append(f"{id_}: anthem without a name")

    if (un_members := sum(c.get("kind") == "un" for c in countries)) != 193:
        problems.append(f"{un_members} UN members instead of 193")

    city_problems, warnings = check_cities(cities, countries, topology)
    fact_problems, fact_warnings, facts_summary = check_facts(countries, cities)
    # Malformed sources cannot be packed, so they are reported first.
    problems += city_problems + (fact_problems or check_packs())
    warnings += fact_warnings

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
    anthems = [c["anthem"] for c in countries if "anthem" in c]
    print(f"anthems: {len(anthems)} countries, {sum('wikidata' in a for a in anthems)} with an article")
    print(f"city photos: {sum('image' in c for c in cities)} of {len(cities)}")
    print(facts_summary)
    sys.exit(bool(problems))


if __name__ == "__main__":
    main()
