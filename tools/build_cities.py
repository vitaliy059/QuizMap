"""Build site/data/cities.json from content/cities.csv, Wikipedia, Wikidata and city_overrides.json."""

import csv
import hashlib
import json
import re
import time
import unicodedata
import urllib.parse
from collections import Counter
from itertools import batched

from build_countries import best_ranked, latest
from common import CACHE, DATA, ROOT, fetch, write_json

BATCH = 50  # the Wikipedia API takes no more titles per request
TITLES_URL = (
    "https://en.wikipedia.org/w/api.php?action=query&format=json&formatversion=2"
    "&prop=pageprops&ppprop=wikibase_item|disambiguation&redirects=1&titles="
)
# A population that only covers part of the place (urban area, one municipality) is left out.
# Q10279808 is "permanent population": Chinese census figures carry it in the same qualifier.
QUERY = """
    SELECT ?item ?point ?rank ?value ?date WHERE {
      VALUES ?item { %s }
      { ?item wdt:P625 ?point } UNION {
        ?item p:P1082 ?s. ?s ps:P1082 ?value; pq:P585 ?date; wikibase:rank ?rank.
        FILTER(?rank != wikibase:DeprecatedRank)
        FILTER NOT EXISTS { ?s pq:P518 ?part FILTER(?part != wd:Q10279808) }
      }
    }"""
# Apart from QUERY: a change there would throw away the cached populations that the overrides were checked against.
IMAGE_BATCH = 200
IMAGE_QUERY = """
    SELECT ?item ?image ?rank WHERE {
      VALUES ?item { %s }
      ?item p:P18 ?s. ?s ps:P18 ?image; wikibase:rank ?rank.
      FILTER(?rank != wikibase:DeprecatedRank)
    }"""
PAUSE = 1  # seconds between requests
# Letters that have no decomposition into a Latin letter and a diacritic.
LETTERS = str.maketrans({"ı": "i", "ł": "l", "ø": "o", "đ": "d", "ß": "ss", "æ": "ae", "'": "", "’": "", "ʻ": ""})


def fetch_batch(kind: str, url: str) -> dict:
    # The hash ties the cached answer to the question: editing the list refetches only what changed.
    name = f"cities_{kind}_{hashlib.sha1(url.encode()).hexdigest()[:12]}.json"
    if not (CACHE / name).exists():
        time.sleep(PAUSE)
    return json.loads(fetch(url, name))


def find_items(titles: list[str]) -> dict[str, str]:
    """Wikidata ids by English Wikipedia title, following redirects."""
    items = {}
    for batch in batched(titles, BATCH):
        query = fetch_batch("titles", TITLES_URL + urllib.parse.quote("|".join(batch)))["query"]
        moved = {r["from"]: r["to"] for key in ("normalized", "redirects") for r in query.get(key, [])}
        pages = {page["title"]: page.get("pageprops", {}) for page in query["pages"]}
        for title in batch:
            target = title
            while target in moved:
                target = moved[target]
            props = pages[target]
            if "wikibase_item" not in props or "disambiguation" in props:
                raise SystemExit(f"cities.csv: no city article for '{title}'")
            items[title] = props["wikibase_item"]
    return items


def query_wikidata(kind: str, query: str, qids: list[str], size: int) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {qid: [] for qid in qids}
    for batch in batched(qids, size):
        sparql = query % " ".join(f"wd:{qid}" for qid in batch)
        url = "https://query.wikidata.org/sparql?format=json&query=" + urllib.parse.quote(sparql)
        for binding in fetch_batch(kind, url)["results"]["bindings"]:
            row = {key: cell["value"] for key, cell in binding.items()}
            grouped[row["item"].rsplit("/", 1)[-1]].append(row)
    return grouped


def pick_image(rows: list[dict]) -> str | None:
    """Commons file name; the alphabet decides between equals, because the query keeps no order."""
    names = sorted(urllib.parse.unquote(row["image"].rsplit("/", 1)[-1]) for row in best_ranked(rows))
    return names[0] if names else None


def slug(title: str) -> str:
    """'Córdoba, Argentina' -> 'cordoba': the qualifier only tells articles apart."""
    name = re.split(r", | \(", title)[0].lower().translate(LETTERS)
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name).strip("-")


def main() -> None:
    with (ROOT / "content" / "cities.csv").open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    # The newest population in Wikidata often belongs to a province or an agglomeration, not to the city.
    overrides = json.loads((ROOT / "tools" / "city_overrides.json").read_text(encoding="utf-8"))
    items = find_items([row["nameEn"] for row in rows])
    slugs = Counter(slug(row["nameEn"]) for row in rows)
    qids = {}
    for row in rows:
        row["id"] = slug(row["nameEn"])
        if slugs[row["id"]] > 1:
            row["id"] += "-" + row["country"]
        qids[row["id"]] = overrides.get(row["id"], {}).get("wikidata", items[row["nameEn"]])
    if unknown := overrides.keys() - qids.keys():
        raise SystemExit(f"city_overrides.json: unknown cities {sorted(unknown)}")
    unique = sorted(set(qids.values()))
    facts = query_wikidata("wikidata", QUERY, unique, BATCH)
    images = query_wikidata("images", IMAGE_QUERY, unique, IMAGE_BATCH)

    cities = []
    for row in rows:
        id_ = row["id"]
        qid = qids[id_]
        points = sorted(fact["point"] for fact in facts[qid] if "point" in fact)
        if not points:
            raise SystemExit(f"{id_}: no coordinates in {qid}")
        lon, lat = (round(float(value), 4) for value in points[0][len("Point("):-1].split())
        city = {
            "id": id_, "name": row["name"], "country": row["country"], "lat": lat, "lon": lon,
            "rank": int(row["rank"]), "capital": row["capital"] == "true",
        }  # fmt: skip
        population = overrides.get(id_, {}).get("population") or latest([f for f in facts[qid] if "value" in f])
        if population:
            city["population"] = population
        # A null override drops a picture that is worse than none.
        if image := overrides.get(id_, {}).get("image", pick_image(images[qid])):
            city["image"] = image
        cities.append(city | {"wikidata": qid})

    write_json(DATA / "cities.json", {"cities": cities}, indent=1)
    missing = [city["id"] for city in cities if "population" not in city]
    print(f"cities.json: {len(cities)} cities\nwithout population ({len(missing)}): {' '.join(missing)}")
    no_image = [city["id"] for city in cities if "image" not in city]
    print(f"without image ({len(no_image)}): {' '.join(no_image)}")


if __name__ == "__main__":
    main()
