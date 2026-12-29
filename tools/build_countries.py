"""Build site/data/countries.json from Natural Earth, Wikidata and the World Bank."""

import hashlib
import json
import re
import time
import urllib.parse
from datetime import date
from itertools import batched

from common import CACHE, DATA, ROOT, fetch, natural_earth_features, write_json

# Shapes on the map that are not countries or territories with a card of their own.
NO_CARD = {"aq", "kas"}
OBSERVERS = {"va", "ps"}
PARTIAL = {"kos", "tw", "eh", "sol", "cyn"}
# Natural Earth groups a metropole with its territories under codes like "GB1".
SOVEREIGNS = {
    "GB1": "gb", "FR1": "fr", "US1": "us", "NL1": "nl", "DN1": "dk",
    "AU1": "au", "NZ1": "nz", "CH1": "cn", "FI1": "fi",
}  # fmt: skip
# Quiz regions; "asia" includes Oceania.
REGION_BY_CONTINENT = {
    "Europe": "europe",
    "Asia": "asia",
    "Oceania": "asia",
    "Africa": "africa",
    "North America": "america",
    "South America": "america",
}
# Large islands and archipelagos that are noticeable on the map stay with their continent; the rest are listed here.
SMALL_ISLANDS = {
    # sovereign states
    "ag", "bb", "dm", "gd", "kn", "lc", "vc",
    "fm", "ki", "mh", "nr", "pw", "to", "tv", "ws",
    "km", "mu", "sc", "st",
    # territories
    "ai", "aw", "bl", "bm", "cw", "ky", "mf", "ms", "pm", "sx", "tc", "vg", "vi",
    "as", "atc", "ck", "gu", "mp", "nf", "nu", "pf", "pn", "wf",
    "gs", "hm", "io", "ioa", "sh", "tf",
}  # fmt: skip
WORLD_BANK_URL = (
    "https://api.worldbank.org/v2/country/all/indicator/%s?format=json&per_page=20000&mrnev=1"
)

ARTICLES_URL = (
    "https://ru.wikipedia.org/w/api.php?action=query&format=json&formatversion=2&redirects=1"
    "&prop=revisions&rvprop=content&rvslots=main&titles="
)
ARTICLE_BATCH = 20  # whole articles: fifty at once would make an answer of several megabytes
RECORDINGS_QUERY = """
    SELECT ?item ?file ?rank WHERE {
      VALUES ?item { %s }
      ?item p:P51 ?s. ?s ps:P51 ?file; wikibase:rank ?rank.
      FILTER(?rank != wikibase:DeprecatedRank)
    }"""
FILES_URL = (
    "https://commons.wikimedia.org/w/api.php?action=query&format=json&formatversion=2&redirects=1"
    "&prop=videoinfo&viprop=url|size|mime|derivatives&titles="
)
FILE_BATCH = 50  # API limit
# Shorter is an excerpt, longer a whole concert.
RECORDING_SECONDS = range(20, 601)
# "National anthem of X" in its many wordings: says nothing that the country name does not.
GENERIC_ANTHEM = re.compile(
    r"государственный гимн|национальн(ый гимн|ый марш|ая песня)|^гимн .*республик", re.IGNORECASE
)

QUERIES = {
    "names": """
        SELECT ?item ?name WHERE {
          VALUES ?item { %s }
          ?item rdfs:label ?name FILTER(LANG(?name) = "ru")
        }""",
    "capitals": """
        SELECT ?item ?name ?rank ?capital WHERE {
          VALUES ?item { %s }
          ?item p:P36 ?s. ?s ps:P36 ?capital; wikibase:rank ?rank.
          FILTER(?rank != wikibase:DeprecatedRank)
          FILTER NOT EXISTS { ?s pq:P582 ?end }
          ?capital rdfs:label ?name FILTER(LANG(?name) = "ru")
        }""",
    "currencies": """
        SELECT ?item ?name ?rank ?code ?currency WHERE {
          VALUES ?item { %s }
          ?item p:P38 ?s. ?s ps:P38 ?currency; wikibase:rank ?rank.
          FILTER(?rank != wikibase:DeprecatedRank)
          FILTER NOT EXISTS { ?s pq:P582 ?end }
          ?currency rdfs:label ?name FILTER(LANG(?name) = "ru")
          OPTIONAL { ?currency wdt:P498 ?code }
        }""",
    "population": """
        SELECT ?item ?rank ?value ?date WHERE {
          VALUES ?item { %s }
          ?item p:P1082 ?s. ?s ps:P1082 ?value; pq:P585 ?date; wikibase:rank ?rank.
          FILTER(?rank != wikibase:DeprecatedRank)
        }""",
    # Q4917 is the US dollar: other units would need exchange rates.
    "gdp": """
        SELECT ?item ?rank ?value ?date WHERE {
          VALUES ?item { %s }
          ?item p:P2132 ?s. ?s psv:P2132 [ wikibase:quantityAmount ?value; wikibase:quantityUnit wd:Q4917 ];
                pq:P585 ?date; wikibase:rank ?rank.
          FILTER(?rank != wikibase:DeprecatedRank)
        }""",
    # The label is the last resort, for anthems without a Russian article; see anthem_names.
    "anthems": """
        SELECT ?item ?name ?rank ?anthem ?article WHERE {
          VALUES ?item { %s }
          ?item p:P85 ?s. ?s ps:P85 ?anthem; wikibase:rank ?rank.
          FILTER(?rank != wikibase:DeprecatedRank)
          FILTER NOT EXISTS { ?s pq:P582 ?end }
          OPTIONAL { ?anthem rdfs:label ?ru FILTER(LANG(?ru) = "ru") }
          OPTIONAL { ?anthem rdfs:label ?en FILTER(LANG(?en) = "en") }
          BIND(COALESCE(?ru, ?en) AS ?name)
          OPTIONAL { ?article schema:about ?anthem; schema:isPartOf <https://ru.wikipedia.org/> }
        }""",
}


def query_wikidata(name: str, qids: list[str]) -> dict[str, list[dict]]:
    """Run one query and group its rows by Wikidata id."""
    sparql = QUERIES[name] % " ".join(f"wd:{qid}" for qid in qids)
    url = "https://query.wikidata.org/sparql?format=json&query=" + urllib.parse.quote(sparql)
    grouped: dict[str, list[dict]] = {}
    for binding in json.loads(fetch(url, f"wikidata_{name}.json"))["results"]["bindings"]:
        row = {key: cell["value"].rsplit("/entity/", 1)[-1] for key, cell in binding.items()}
        grouped.setdefault(row["item"], []).append(row)
    return grouped


def article_title(row: dict) -> str:
    return urllib.parse.unquote(row["article"].rsplit("/", 1)[-1]).replace("_", " ")


def anthem_names(titles: list[str]) -> dict[str, str]:
    """The anthem's own name by article title.

    Nearly all the articles are called "Гимн <страны>"; the name itself is in the infobox.
    """
    names = {}
    for batch in batched(titles, ARTICLE_BATCH):
        url = ARTICLES_URL + urllib.parse.quote("|".join(batch))
        cache_name = f"wikidata_anthem_articles_{hashlib.sha1(url.encode()).hexdigest()[:12]}.json"
        if not (CACHE / cache_name).exists():
            time.sleep(1)
        query = json.loads(fetch(url, cache_name))["query"]
        moved = {r["from"]: r["to"] for key in ("normalized", "redirects") for r in query.get(key, [])}
        pages = {page["title"]: page["revisions"][0]["slots"]["main"]["content"] for page in query["pages"]}
        for title in batch:
            target = title
            while target in moved:
                target = moved[target]
            names[title] = infobox_name(pages[target]) or re.sub(r" \(.*\)$", "", target)
    return names


def infobox_name(text: str) -> str | None:
    # Some infoboxes have the original and the translation swapped, hence the second field and the Cyrillic test.
    for field in ("русское название", "название"):
        if match := re.search(rf"^\s*\|\s*{field}\s*=(.*)$", text, re.MULTILINE):
            # Originals come in language templates; what follows <br> is a variant of the name.
            name = re.sub(r"<!--.*?-->|\{\{.*?\}\}|''+", "", match[1]).split("<br")[0]
            name = " ".join(name.split()).strip("«» ")
            if re.search("[а-яё]", name) and not GENERIC_ANTHEM.search(name):
                return name
    return None


def ask_recordings(url: str) -> dict:
    # Apart from wikidata_*: the anthem names were checked against those answers and must not be refetched with these.
    cache_name = f"anthem_audio_{hashlib.sha1(url.encode()).hexdigest()[:12]}.json"
    if not (CACHE / cache_name).exists():
        time.sleep(1)
    return json.loads(fetch(url, cache_name))


def commons_audio(files: list[str]) -> dict[str, dict]:
    """Addresses and length by Commons file name."""
    result = {}
    for batch in batched(files, FILE_BATCH):
        query = ask_recordings(FILES_URL + urllib.parse.quote("|".join(f"File:{name}" for name in batch)))["query"]
        moved = {r["from"]: r["to"] for key in ("normalized", "redirects") for r in query.get(key, [])}
        pages = {page["title"]: page for page in query["pages"]}
        for name in batch:
            target = f"File:{name}"
            while target in moved:
                target = moved[target]
            info = pages[target]["videoinfo"][0]
            # The API appends tracking parameters.
            url = info["url"].partition("?")[0]
            audio = {"file": target.removeprefix("File:"), "url": url}
            # iPhones have not always played Ogg, hence the converted copy.
            copies = [d["src"].partition("?")[0] for d in info["derivatives"] if d.get("transcodekey") == "mp3"]
            if info["mime"] == "audio/mpeg":
                copies = [url]
            if copies:
                audio["mp3"] = copies[0]
            result[name] = audio | {"duration": round(info["duration"])}
    return result


def wikidata_recordings(qids: list[str]) -> dict[str, str]:
    """Commons file name by the anthem's Wikidata id."""
    sparql = RECORDINGS_QUERY % " ".join(f"wd:{qid}" for qid in qids)
    answer = ask_recordings("https://query.wikidata.org/sparql?format=json&query=" + urllib.parse.quote(sparql))
    rows: dict[str, list[dict]] = {}
    for binding in answer["results"]["bindings"]:
        row = {key: cell["value"] for key, cell in binding.items()}
        row["file"] = urllib.parse.unquote(row["file"].rsplit("/", 1)[-1]).replace("_", " ")
        rows.setdefault(row["item"].rsplit("/", 1)[-1], []).append(row)
    chosen = {}
    for qid, options in rows.items():
        # Instrumental first, then the alphabet, because the query keeps no order.
        names = sorted({r["file"] for r in best_ranked(options)}, key=lambda n: ("instrumental" not in n.lower(), n))
        chosen[qid] = names[0]
        if len(names) > 1:
            print(f"{qid}: recording {names[0]}, not {', '.join(names[1:])}")
    return chosen


def add_recordings(countries: list[dict], anthem_rows: dict[str, list[dict]], overrides: dict[str, dict]) -> None:
    items = {}
    for country in countries:
        if anthem := country.get("anthem"):
            # Without an article the id is not in the data; among several items it is unclear which one was meant.
            options = {row["anthem"] for row in best_ranked(anthem_rows.get(country["wikidata"], []))}
            if qid := anthem.get("wikidata") or (options.pop() if len(options) == 1 else None):
                items[country["id"]] = qid
    recordings = wikidata_recordings(sorted(set(items.values())))
    files = {id_: recordings[qid] for id_, qid in items.items() if qid in recordings}
    files |= {id_: fields["anthemAudio"] for id_, fields in overrides.items() if "anthemAudio" in fields}
    # A null override means that the recording in Wikidata is a wrong one.
    audio = commons_audio(sorted({name for name in files.values() if name}))
    missing = []
    for country in countries:
        if anthem := country.get("anthem"):
            name = files.get(country["id"])
            if name and audio[name]["duration"] in RECORDING_SECONDS:
                anthem["audio"] = audio[name]
                continue
            if name:
                print(f"{country['id']}: rejected recording {name}, {audio[name]['duration']} s")
            missing.append(country["id"])
    print(f"anthems without a recording ({len(missing)}): {' '.join(missing)}")


def best_ranked(rows: list[dict]) -> list[dict]:
    preferred = [row for row in rows if row["rank"].endswith("PreferredRank")]
    return preferred or rows


def latest(rows: list[dict]) -> dict | None:
    """Newest value regardless of rank: preferred statements are often years behind."""
    dated = [row for row in rows if row["date"][:4] <= str(date.today().year)]
    if not dated:
        return None
    # The value is only a tie-breaker, to keep the output stable between runs.
    row = max(dated, key=lambda row: (row["date"], row["rank"].endswith("PreferredRank"), float(row["value"])))
    return {"value": round(float(row["value"])), "year": int(row["date"][:4])}


def query_world_bank(indicator: str) -> dict[str, dict]:
    rows = json.loads(fetch(WORLD_BANK_URL % indicator, f"worldbank_{indicator}.json"))[1]
    return {
        row["countryiso3code"]: {"value": round(row["value"]), "year": int(row["date"])} for row in rows
    }


def quiz_region(id_: str, props: dict) -> str:
    if id_ in SMALL_ISLANDS:
        return "islands"
    # Natural Earth files the Maldives under "Seven seas" instead of a continent.
    return "asia" if id_ == "mv" else REGION_BY_CONTINENT[props["CONTINENT"]]


def add_quiz_currency_names(countries: list[dict]) -> None:
    """Add currency.short: the full name often contains the country's own adjective, which gives the quiz answer away."""
    table = json.loads((ROOT / "tools" / "currency_quiz_names.json").read_text(encoding="utf-8"))
    short, issuers = table["short"], table["issuers"]
    users: dict[str, set[str]] = {}
    for country in countries:
        if currency := country.get("currency"):
            name = currency["name"]
            users.setdefault(name, set()).add(country["id"])
            # In a country that borrows the currency the full name gives nothing away and says more.
            if name in short and issuers.get(name, country["id"]) == country["id"]:
                currency["short"] = short[name]
    unknown = sorted(short.keys() - users.keys())
    unknown += [f"{name}: {id_}" for name, id_ in issuers.items() if name not in short or id_ not in users.get(name, ())]
    if unknown:
        raise SystemExit("currency_quiz_names.json: no such currency or issuer: " + ", ".join(unknown))


def main() -> None:
    overrides = json.loads((ROOT / "tools" / "overrides.json").read_text(encoding="utf-8"))
    features = {f["id"]: f["properties"] for f in natural_earth_features() if f["id"] not in NO_CARD}
    qids = {
        id_: overrides.get(id_, {}).get("wikidata", props["WIKIDATAID"]) for id_, props in features.items()
    }
    wikidata = {name: query_wikidata(name, sorted(qids.values())) for name in QUERIES}
    anthem_rows = [row for rows in wikidata["anthems"].values() for row in rows if "article" in row]
    anthem_titles = anthem_names(sorted({article_title(row) for row in anthem_rows}))
    for row in anthem_rows:
        row["name"] = anthem_titles[article_title(row)]
    world_bank_gdp = query_world_bank("NY.GDP.PCAP.CD")
    world_bank_population = query_world_bank("SP.POP.TOTL")

    countries = []
    for id_, props in sorted(features.items()):
        qid = qids[id_]
        country = {"id": id_, "name": wikidata["names"][qid][0]["name"]}
        sovereign = SOVEREIGNS.get(props["SOV_A3"])
        if id_ in OBSERVERS:
            country["kind"] = "observer"
        elif id_ in PARTIAL:
            country["kind"] = "partial"
        elif sovereign and sovereign != id_:
            country |= {"kind": "dependency", "sovereign": sovereign}
        else:
            country["kind"] = "un"
        country["region"] = quiz_region(id_, props)

        for query, field in (("capitals", "capital"), ("currencies", "currency"), ("anthems", "anthem")):
            options = {row["name"]: row for row in best_ranked(wikidata[query].get(qid, []))}
            if len(options) > 1 and field not in overrides.get(id_, {}):
                raise SystemExit(f"{id_}: pick one in overrides.json, {field}: " + ", ".join(sorted(options)))
            if options:
                name, row = min(options.items())
                if field == "capital":
                    country[field] = name
                elif field == "currency":
                    # Labels are capitalised at random; a currency is a common noun, an anthem is a title.
                    name = name[0].lower() + name[1:]
                    country[field] = {"name": name} | ({"code": row["code"]} if "code" in row else {})
                else:
                    # The page links to the article through the id, so an id without an article is useless.
                    name = name[0].upper() + name[1:]
                    country[field] = {"name": name} | ({"wikidata": row["anthem"]} if "article" in row else {})

        # Territories without an ISO code are absent from the World Bank, except Kosovo.
        iso3 = "XKX" if id_ == "kos" else props["ISO_A3_EH"] if len(id_) == 2 else None
        # World Bank first: Wikidata's newest populations are of uneven age (India: 2020)
        # and sometimes plain wrong (Tunisia: 37 million for 2026).
        if population := world_bank_population.get(iso3) or latest(wikidata["population"].get(qid, [])):
            country["population"] = population
        if gdp := world_bank_gdp.get(iso3) or latest(wikidata["gdp"].get(qid, [])):
            country["gdpPerCapita"] = gdp
        country["wikidata"] = qid

        # A null override removes a field the sources get wrong.
        # anthemAudio is only a file name; add_recordings turns it into anthem.audio.
        country |= {
            k: v for k, v in overrides.get(id_, {}).items() if not k.startswith("_") and k != "anthemAudio"
        }
        countries.append({k: v for k, v in country.items() if v is not None})

    add_recordings(countries, wikidata["anthems"], overrides)
    add_quiz_currency_names(countries)

    # "updated" is the age of the downloads, so a re-run from cache gives the same file.
    updated = date.fromtimestamp((CACHE / "wikidata_population.json").stat().st_mtime).isoformat()
    write_json(DATA / "countries.json", {"updated": updated, "countries": countries}, indent=1)
    print(f"countries.json: {len(countries)} countries")


if __name__ == "__main__":
    main()
