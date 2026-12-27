"""Ask Wikipedia whether every article named in the facts and sights exists. Uses the network; run by hand.

Answers are cached in tools/_cache/fact_links_*.json; delete them to ask again.
"""

import hashlib
import json
import sys
import time
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Iterator
from urllib.parse import quote, unquote

from build_facts import SOURCES
from check_data import SOURCE, TERM
from common import CACHE, fetch

BATCH = 50  # API limit for anonymous requests
MAX_QUERY = 6000  # encoded Cyrillic is six times longer, and Wikipedia answers 414 to URLs over about 8 KB
PAUSE = 1  # seconds
API = "https://%s.wikipedia.org/w/api.php?action=query&format=json&formatversion=2&redirects=1&titles="


def normalize(title: str) -> str:
    """One spelling per article, so that a link and a source address are asked about once."""
    title = unicodedata.normalize("NFC", title.partition("#")[0])
    return " ".join(title.replace("_", " ").split())


def collect() -> dict[str, dict[str, list[str]]]:
    """Places where each article is mentioned: language -> title -> places."""
    places = {"ru": defaultdict(list), "en": defaultdict(list)}

    def add(place: str, text: str, source: str) -> None:
        for term in TERM.finditer(text):
            places["ru"][normalize(term[1])].append(f"{place}: term")
        if match := SOURCE.fullmatch(source):
            # Cut the section before decoding: an encoded # is a part of the title.
            title = unquote(match[2].partition("#")[0])
            places[match[1]][normalize(title)].append(f"{place}: source")

    for path in sorted(SOURCES.glob("*.json")):
        try:
            content = json.loads(path.read_text(encoding="utf-8"))
            sights = {"sights": content.get("sights", [])}
            sights |= {f"citySights.{city}": entries for city, entries in content.get("citySights", {}).items()}
            for label, entries in sights.items():
                for number, sight in enumerate(entries, 1):
                    place = f"facts/{path.name}: {label} #{number}"
                    if "wiki" in sight:
                        places["ru"][normalize(sight["wiki"])].append(f"{place}: wiki")
                    add(place, sight.get("description", ""), sight.get("source", ""))
            facts = {"country": content.get("country", [])}
            facts |= {f"cities.{city}": entries for city, entries in content.get("cities", {}).items()}
            for label, entries in facts.items():
                for number, fact in enumerate(entries, 1):
                    add(f"facts/{path.name}: {label} #{number}", fact["text"], fact["source"])
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            print(f"facts/{path.name}: malformed, checked partially, see check_data.py ({error!r})")
    return places


def read_answer(text: str, titles: Iterable[str]) -> dict[str, bool]:
    query = json.loads(text)["query"]
    moved = {r["from"]: r["to"] for key in ("normalized", "redirects") for r in query.get(key, [])}
    # Invalid titles come back as pages too; interwiki ones ("en:Foo") are not in "pages" at all.
    pages = {page["title"]: "missing" not in page and "invalid" not in page for page in query.get("pages", [])}
    answer = {}
    for title in titles:
        target, seen = title, set()
        while target in moved and target not in seen:
            seen.add(target)
            target = moved[target]
        answer[title] = pages.get(target, False)
    return answer


def batches(titles: Iterable[str], size: int = BATCH) -> Iterator[list[str]]:
    batch = []
    for title in titles:
        if batch and (len(batch) == size or len(quote("|".join([*batch, title]))) > MAX_QUERY):
            yield batch
            batch = []
        batch.append(title)
    if batch:
        yield batch


def check(lang: str, titles: list[str]) -> dict[str, bool]:
    # Remembered per title, not per request: a new fact must not cause the rest of its batch to be asked again.
    path = CACHE / f"fact_links_{lang}.json"
    known = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for batch in batches([title for title in titles if title not in known]):
        url = API % lang + quote("|".join(batch))
        name = f"fact_links_{hashlib.sha1(url.encode()).hexdigest()[:12]}.json"
        text = fetch(url, name)
        # Only the merged answers are kept: a cached raw one would also make an API error permanent.
        (CACHE / name).unlink()
        known |= read_answer(text, batch)
        path.write_text(json.dumps(known, ensure_ascii=False, indent=0), encoding="utf-8", newline="\n")
        time.sleep(PAUSE)
    return known


def main() -> None:
    missing = total = 0
    for lang, places in collect().items():
        exists = check(lang, sorted(places))
        total += len(places)
        for title, where in places.items():
            if not exists[title]:
                missing += 1
                print("\n".join(f"{place}: no article '{title}' in {lang}.wikipedia" for place in where))
    print(f"{total} articles checked, {missing} missing")
    sys.exit(bool(missing))


if __name__ == "__main__":
    main()
