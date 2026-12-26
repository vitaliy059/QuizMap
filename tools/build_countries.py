"""Build site/data/countries.json from Natural Earth, Wikidata and the World Bank."""

import json
import urllib.parse
from datetime import date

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
WORLD_BANK_URL = (
    "https://api.worldbank.org/v2/country/all/indicator/%s?format=json&per_page=20000&mrnev=1"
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


def main() -> None:
    overrides = json.loads((ROOT / "tools" / "overrides.json").read_text(encoding="utf-8"))
    features = {f["id"]: f["properties"] for f in natural_earth_features() if f["id"] not in NO_CARD}
    qids = {
        id_: overrides.get(id_, {}).get("wikidata", props["WIKIDATAID"]) for id_, props in features.items()
    }
    wikidata = {name: query_wikidata(name, sorted(qids.values())) for name in QUERIES}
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

        for field in ("capitals", "currencies"):
            rows = best_ranked(wikidata[field].get(qid, []))
            options = {row["name"]: row for row in rows}
            manual = "capital" if field == "capitals" else "currency"
            if len(options) > 1 and manual not in overrides.get(id_, {}):
                raise SystemExit(f"{id_}: pick one in overrides.json, {field}: " + ", ".join(sorted(options)))
            if options:
                name, row = min(options.items())
                if field == "capitals":
                    country["capital"] = name
                else:
                    # Labels are capitalised at random; a currency is a common noun.
                    name = name[0].lower() + name[1:]
                    country["currency"] = {"name": name} | ({"code": row["code"]} if "code" in row else {})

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
        country |= {k: v for k, v in overrides.get(id_, {}).items() if not k.startswith("_")}
        countries.append({k: v for k, v in country.items() if v is not None})

    # "updated" is the age of the downloads, so a re-run from cache gives the same file.
    updated = date.fromtimestamp((CACHE / "wikidata_population.json").stat().st_mtime).isoformat()
    write_json(DATA / "countries.json", {"updated": updated, "countries": countries}, indent=1)
    print(f"countries.json: {len(countries)} countries")


if __name__ == "__main__":
    main()
