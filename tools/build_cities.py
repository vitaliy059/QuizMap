"""Build site/data/cities.json from content/cities.csv, Wikipedia, Wikidata and city_overrides.json."""

import csv
import hashlib
import json
import re
import unicodedata
import urllib.parse
from collections import Counter
from itertools import batched

from build_countries import latest
from common import DATA, ROOT, fetch, write_json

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
# Letters that have no decomposition into a Latin letter and a diacritic.
LETTERS = str.maketrans({"ı": "i", "ł": "l", "ø": "o", "đ": "d", "ß": "ss", "æ": "ae", "'": "", "’": "", "ʻ": ""})


def fetch_batch(kind: str, url: str) -> dict:
    # The hash ties the cached answer to the question: editing the list refetches only what changed.
    return json.loads(fetch(url, f"cities_{kind}_{hashlib.sha1(url.encode()).hexdigest()[:12]}.json"))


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


def query_wikidata(qids: list[str]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {qid: [] for qid in qids}
    for batch in batched(qids, BATCH):
        sparql = QUERY % " ".join(f"wd:{qid}" for qid in batch)
        url = "https://query.wikidata.org/sparql?format=json&query=" + urllib.parse.quote(sparql)
        for binding in fetch_batch("wikidata", url)["results"]["bindings"]:
            row = {key: cell["value"] for key, cell in binding.items()}
            grouped[row["item"].rsplit("/", 1)[-1]].append(row)
    return grouped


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
    facts = query_wikidata(sorted(set(qids.values())))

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
        cities.append(city | {"wikidata": qid})

    write_json(DATA / "cities.json", {"cities": cities}, indent=1)
    missing = [city["id"] for city in cities if "population" not in city]
    print(f"cities.json: {len(cities)} cities\nwithout population ({len(missing)}): {' '.join(missing)}")


if __name__ == "__main__":
    main()
