"""Check site/data and content/facts for missing fields, id mismatches and broken links. Exits 1 on problems."""

import json
import re
import sys
from collections import Counter
from collections.abc import Iterator
from itertools import pairwise
from math import cos, hypot, inf, radians

from build_countries import NO_CARD
from build_facts import PACKS, SIGHT_PHOTOS, SOURCES, published, read_optional, sight_photos
from common import DATA, slug

KINDS = {"un", "observer", "partial", "dependency"}
REGIONS = {"europe", "asia", "africa", "america", "islands"}
# The 1:50m coastline cuts off harbours and small islands; a wrong Wikidata match is much farther away.
COAST_TOLERANCE_KM = 10

TOPICS = {"история", "география", "культура", "природа", "экономика", "политика", "люди", "спорт", "наука", "символы"}
SOURCE = re.compile(r"https://(ru|en)\.wikipedia\.org/wiki/(\S+)")
ANCHOR = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
# [[article]] or [[article|the word as it stands in the sentence]]
TERM = re.compile(r"\[\[([^\[\]|]*[^\[\]|\s][^\[\]|]*)(?:\|([^\[\]|]*[^\[\]|\s][^\[\]|]*))?\]\]")
MAX_FACT_LENGTH = 350
MAX_DESCRIPTION_LENGTH = 600
MAX_TERMS = 2
MAX_NOTE_LENGTH = 100
MAX_PHOTOS = 3
# These resemble the country but are the whole name of the currency: there is nothing to drop.
OWN_NAME_CURRENCIES = {"афгани", "боливиано", "леоне"}

# Shared with build_quiz_sights.py, which cannot be imported here: it already depends on this file.
QUIZ_SIZE = 500
QUIZ_FIELDS = ("name", "wiki", "note", "description", "images")
MASK = "•••"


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


def bad_file_name(name) -> bool:
    """The page builds the address itself, so only a bare Commons file name works."""
    return not isinstance(name, str) or not name.strip() or name.startswith("File:") or "http" in name


def bad_photos(names) -> bool:
    return (
        not isinstance(names, list)
        or not 1 <= len(names) <= MAX_PHOTOS
        or any(map(bad_file_name, names))
        or len(set(names)) < len(names)
    )


def check_audio(audio) -> list[str]:
    if not isinstance(audio, dict):
        return ["not an object"]
    problems = [f"unexpected field '{field}'" for field in sorted(audio.keys() - {"file", "url", "mp3", "duration"})]
    if bad_file_name(audio.get("file")):
        problems.append(f"file is not a Commons file name: {audio.get('file')}")
    problems += [
        f"{field} is not an address on upload.wikimedia.org: {audio.get(field)}"
        for field in ("url", "mp3")
        if (field == "url" or field in audio) and not str(audio.get(field)).startswith("https://upload.wikimedia.org/")
    ]
    if type(audio.get("duration")) is not int or audio["duration"] <= 0:
        problems.append(f"duration is not a positive whole number: {audio.get('duration')}")
    return problems


def check_quiz_currency(country: dict) -> list[str]:
    currency = country.get("currency", {})
    problems = []
    if "short" in currency and (not currency["short"].strip() or currency["short"] == currency["name"]):
        problems.append("short currency name is empty or the same as the full one")
    shown = currency.get("short", currency.get("name", ""))
    if country.get("kind") != "dependency" and shown not in OWN_NAME_CURRENCIES:
        # Word beginnings instead of the whole name, to catch other cases and adjectives too: "доллар Намибии".
        stems = [word[:4] for word in re.findall(r"\w{3,}", country["name"].lower())]
        if any(stem in shown.lower() for stem in stems):
            problems.append(f"the quiz currency name gives the country away: {shown}")
    return problems


def check_outlines(outlines: dict, states: list[str]) -> list[str]:
    problems = [f"outlines.json: {id_} is not a state from countries.json" for id_ in sorted(outlines.keys() - set(states))]
    for id_, outline in outlines.items():
        sides = [outline.get("width"), outline.get("height")]
        if any(type(side) is not int or side <= 0 for side in sides) or max(sides) != 1000:
            problems.append(f"outlines.json: {id_}: sides must be positive whole numbers, the larger one 1000: {sides}")
        if not isinstance(outline.get("d"), str) or not outline["d"].strip():
            problems.append(f"outlines.json: {id_}: no path")
    return problems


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
        if not ANCHOR.fullmatch(id_):
            problems.append(f"{id_}: a city id must fit the URL anchor")
        if city["rank"] not in (1, 2, 3):
            problems.append(f"{id_}: unknown rank {city['rank']}")
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            problems.append(f"{id_}: coordinates out of range")
        if "image" in city and bad_file_name(city["image"]):
            problems.append(f"{id_}: image is not a Commons file name: {city['image']}")
        if country not in known:
            problems.append(f"{id_}: unknown country {country}")
        elif country in rings and (distance := distance_km(lon, lat, rings[country])) > COAST_TOLERANCE_KM:
            warnings.append(f"{id_}: {distance:.0f} km outside {country}")
    return problems, warnings


def check_source(source) -> list[str]:
    if isinstance(source, str) and SOURCE.fullmatch(source):
        return []
    return [f"source is not a ru/en Wikipedia article address: {source}"]


def check_text(text, max_length: int) -> tuple[list[str], list[str]]:
    if not isinstance(text, str) or not text.strip():
        return ["no text"], []
    problems, warnings = [], []
    # Whatever brackets survive the removal of well-formed terms are broken; "[]" is left by "[[[a]]]".
    if re.search(r"\[\[|\]\]|\[\]", TERM.sub("", text)):
        problems.append(f"broken [[term]] markup: {text}")
    # Readers see the text without markup, so that is what has to be short.
    if (length := len(TERM.sub(lambda term: term[2] or term[1], text))) > max_length:
        warnings.append(f"{length} characters long")
    if (terms := len(TERM.findall(text))) > MAX_TERMS:
        warnings.append(f"{terms} marked terms")
    return problems, warnings


def check_fact(fact, is_country: bool) -> tuple[list[str], list[str]]:
    fields = {"text", "source"} | ({"topic"} if is_country else set())
    if not isinstance(fact, dict):
        return ["not an object"], []
    problems = [f"unexpected field '{field}'" for field in sorted(fact.keys() - fields)]
    problems += check_source(fact.get("source"))
    topic = fact.get("topic")
    if is_country and (not isinstance(topic, str) or topic not in TOPICS):
        problems.append(f"unknown topic {topic}")
    text_problems, warnings = check_text(fact.get("text"), MAX_FACT_LENGTH)
    return problems + text_problems, warnings


def check_sight(sight) -> tuple[list[str], list[str]]:
    if not isinstance(sight, dict):
        return ["not an object"], []
    fields = {"name", "wiki", "note", "description", "source"}
    problems = [f"unexpected field '{field}'" for field in sorted(sight.keys() - fields)]
    problems += [
        f"empty or non-text {field}"
        for field in ("name", "wiki", "note")
        if (field == "name" or field in sight) and not (isinstance(sight.get(field), str) and sight[field].strip())
    ]
    if re.search(r"http|[\[\]]", str(sight.get("wiki", ""))):
        problems.append(f"wiki must be a plain article title: {sight['wiki']}")
    name = sight.get("name")
    if isinstance(name, str) and name.strip() and not slug(name):
        problems.append(f"no id can be made from the name: {name}")
    warnings = []
    if (length := len(str(sight.get("note", "")))) > MAX_NOTE_LENGTH:
        warnings.append(f"note is {length} characters long")
    if "source" in sight:
        problems += check_source(sight["source"])
    if "description" in sight:
        text_problems, text_warnings = check_text(sight["description"], MAX_DESCRIPTION_LENGTH)
        problems += [f"description: {problem}" for problem in text_problems]
        warnings += [f"description: {warning}" for warning in text_warnings]
    return problems, warnings


def check_facts(countries: list[dict], cities: list[dict]) -> tuple[list[str], list[str], str]:
    known = {country["id"] for country in countries}
    city_country = {city["id"]: city["country"] for city in cities}
    photos = sight_photos()
    problems = [
        f"sight photos: {title}: must be 1-{MAX_PHOTOS} different Commons file names: {names}"
        for title, names in photos.items()
        if bad_photos(names)
    ]
    warnings = []
    with_article = with_photo = with_several = with_description = 0
    sight_wikis = set()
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
                if not is_fact and isinstance(entry, dict):
                    with_article += "wiki" in entry
                    sight_wikis.add(entry.get("wiki"))
                    names = photos.get(entry.get("wiki"), [])
                    with_photo += bool(names)
                    with_several += len(names) > 1
                    with_description += "description" in entry
                field = "text" if is_fact else "name"
                value = entry.get(field) if isinstance(entry, dict) else None
                if isinstance(value, str) and value.strip():
                    if (first := first_seen.setdefault(value.strip(), place)) != place:
                        problems.append(f"{name}: {place}: same {field} as {first}")
        bare = [city for city, country in city_country.items() if country == id_ and city not in covered["cities"]]
        if bare:
            warnings.append(f"{name}: cities without facts: {' '.join(bare)}")

    problems += [f"sight_photos.json: {t}: no sight with this article" for t in read_optional(SIGHT_PHOTOS) if t not in sight_wikis]
    with_facts = len(covered["country"] & known)
    summary = (
        f"facts: {with_facts} countries have them, {len(known) - with_facts} do not; "
        f"{totals['country']} about countries, {totals['cities']} about cities; "
        f"{len(city_country.keys() - covered['cities'])} cities without facts\n"
        f"sights: {totals['sights']} in countries, {totals['citySights']} in cities; "
        f"{len(city_country.keys() - covered['citySights'])} cities without sights\n"
        f"sight photos: {with_photo} of {with_article} sights with an article, {with_several} have several\n"
        f"sight descriptions: {with_description} of {totals['sights'] + totals['citySights']} sights"
    )
    return problems, warnings, summary


def check_packs() -> list[str]:
    """Compare the published packs with their sources, which must be well-formed by now."""
    if not (PACKS / "index.json").is_file():
        return ["data/facts/index.json: missing, run build_facts.py"]
    index = load("facts/index.json")
    photos = sight_photos()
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
        elif packs[pack][id_] != published(id_, json.loads(path.read_text(encoding="utf-8")), photos):
            problems.append(f"facts/{id_}.json: data/facts/{pack}.json is out of date")
    problems += [f"data/facts/index.json: {id_} has no source file" for id_ in sorted(index.keys() - sources.keys())]
    problems += [
        f"data/facts/{pack}.json: {id_} does not belong there"
        for pack, countries in sorted(packs.items())
        for id_ in sorted(countries)
        if index.get(id_) != pack
    ]
    problems = [f"{problem}, run build_facts.py" for problem in problems]
    # Rebuilding does not help here: the names in the sources have to change.
    ids = Counter(
        sight.get("id")
        for countries in packs.values()
        for content in countries.values()
        for sights in (content.get("sights", []), *content.get("citySights", {}).values())
        for sight in sights
    )
    problems += [f"data/facts: duplicate sight id {id_}" for id_, count in ids.items() if count > 1]
    problems += [f"data/facts: sight id {i} does not fit the URL anchor" for i in ids if not ANCHOR.fullmatch(str(i))]
    return problems


def city_sights() -> Iterator[tuple[str, dict]]:
    """City id and published entry of every city sight."""
    for path in sorted(PACKS.glob("*.json")):
        if path.stem != "index":
            for content in json.loads(path.read_text(encoding="utf-8")).values():
                for city, sights in content.get("citySights", {}).items():
                    for sight in sights:
                        yield city, sight


def check_quiz_sights(entries: list[dict]) -> list[str]:
    """Compare the quiz deck with the published packs, which it copies."""
    packed = {sight["id"]: {"city": city} | sight for city, sight in city_sights()}
    ids = [entry.get("id") for entry in entries]
    problems = [f"{len(entries)} sights instead of {QUIZ_SIZE}"] if len(entries) != QUIZ_SIZE else []
    problems += [f"duplicate id {id_}" for id_, count in Counter(ids).items() if count > 1]
    for id_, entry in zip(ids, entries):
        problems += [f"{id_}: no {field}" for field in ("images", "wiki") if not entry.get(field)]
        if "masked" in entry and (entry["masked"] == entry.get("name") or MASK not in entry["masked"]):
            problems.append(f"{id_}: masked name hides nothing: {entry['masked']}")
        if id_ not in packed:
            problems.append(f"{id_}: no such city sight, run build_quiz_sights.py")
        elif {key: value for key, value in entry.items() if key != "masked"} != {
            key: packed[id_][key] for key in ("id", "city", *QUIZ_FIELDS) if key in packed[id_]
        }:
            problems.append(f"{id_}: out of date, run build_quiz_sights.py")
    return [f"quiz_sights.json: {problem}" for problem in problems]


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
        if country.get("region") not in REGIONS:
            problems.append(f"{id_}: unknown region {country.get('region')}")
        if kind == "un" and not country.get("capital"):
            problems.append(f"{id_}: no capital")
        if (kind == "dependency") != ("sovereign" in country):
            problems.append(f"{id_}: 'sovereign' must be present for dependencies and only for them")
        if "sovereign" in country and country["sovereign"] not in known:
            problems.append(f"{id_}: unknown sovereign {country['sovereign']}")
        for field in ("population", "gdpPerCapita"):
            if field in country and not (country[field]["value"] > 0 and country[field]["year"] > 1990):
                problems.append(f"{id_}: implausible {field}")
        problems += [f"{id_}: {problem}" for problem in check_quiz_currency(country)]
        if "anthem" in country and not str(country["anthem"].get("name") or "").strip():
            problems.append(f"{id_}: anthem without a name")
        if "audio" in country.get("anthem", {}):
            problems += [f"{id_}: anthem audio: {problem}" for problem in check_audio(country["anthem"]["audio"])]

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

    quiz_sights = load("quiz_sights.json")
    problems += check_quiz_sights(quiz_sights)

    states = [country["id"] for country in countries if country.get("kind") != "dependency"]
    outlines = load("outlines.json")
    problems += check_outlines(outlines, states)

    print("\n".join(problems) or f"OK: {len(ids)} countries, {len(shapes)} shapes, {len(cities)} cities")
    for warning in warnings:
        print(f"warning: {warning}")
    for field in ("capital", "currency", "population", "gdpPerCapita"):
        missing = [c["id"] for c in countries if field not in c]
        print(f"without {field} ({len(missing)}): {' '.join(missing)}")
    shapeless = [id_ for id_ in states if id_ not in outlines]
    print(f"states without a silhouette ({len(shapeless)}): {' '.join(shapeless)}")
    anthems = [c["anthem"] for c in countries if "anthem" in c]
    print(f"anthems: {len(anthems)} countries, {sum('wikidata' in a for a in anthems)} with an article")
    recordings = [a["audio"] for a in anthems if "audio" in a]
    print(f"anthem recordings: {len(recordings)} countries, {sum('mp3' in r for r in recordings)} with an MP3")
    print(f"city photos: {sum('image' in c for c in cities)} of {len(cities)}")
    print(facts_summary)
    print(f"quiz sights: {len(quiz_sights)}, {sum('masked' in s for s in quiz_sights)} with a masked name")
    sys.exit(bool(problems))


if __name__ == "__main__":
    main()
