"""Collect openings of the sights' Russian Wikipedia articles: tools/_cache/sight_intros.json. Uses the network.

This is working material for writing and checking the sight descriptions; it is not published.
Answers are remembered per article, so an interrupted run continues; delete the file to ask again.
"""

import hashlib
import json
import time
from collections.abc import Iterable
from urllib.parse import quote

from build_images import read_answer, sight_articles
from check_fact_links import PAUSE, batches
from common import CACHE, fetch, write_json

INTROS = CACHE / "sight_intros.json"
API = (
    "https://ru.wikipedia.org/w/api.php?action=query&format=json&formatversion=2&redirects=1"
    "&prop=extracts&explaintext=1&exlimit=%d&%s&titles="
)
INTRO = "exintro=1"
BEGINNING = "exchars=1200"
INTRO_BATCH = 20  # API limit
BEGINNING_BATCH = 1  # the API gives only one text per request when it is not limited to the intro
MIN_LENGTH = 200
# Tells the reader that the text runs past the intro and is cut off; also keeps short articles from being asked again.
BEGINNING_MARK = "[начало статьи] "


def ask(known: dict[str, str], titles: Iterable[str], what: str, size: int, mark: str = "") -> None:
    for batch in batches(titles, size):
        url = API % (size, what) + quote("|".join(batch))
        name = f"sight_intros_{hashlib.sha1(url.encode()).hexdigest()[:12]}.json"
        text = fetch(url, name)
        # A cached raw answer would make an API error permanent.
        (CACHE / name).unlink()
        answer = read_answer(text, batch, lambda page: page.get("extract", "").strip())
        known |= {title: mark + extract if extract else "" for title, extract in answer.items()}
        write_json(INTROS, known, indent=0)
        time.sleep(PAUSE)


def main() -> None:
    titles = sight_articles()
    known = json.loads(INTROS.read_text(encoding="utf-8")) if INTROS.exists() else {}
    ask(known, [title for title in titles if title not in known], INTRO, INTRO_BATCH)
    short = [t for t in titles if len(known[t]) < MIN_LENGTH and not known[t].startswith(BEGINNING_MARK)]
    ask(known, short, BEGINNING, BEGINNING_BATCH, BEGINNING_MARK)

    extended = [title for title in titles if known[title].startswith(BEGINNING_MARK)]
    still_short = [title for title in extended if len(known[title]) < MIN_LENGTH + len(BEGINNING_MARK)]
    empty = [title for title in titles if not known[title]]
    print(f"{len(titles)} articles: {len(titles) - len(extended) - len(empty)} intros, ", end="")
    print(f"{len(extended)} beginnings instead of a short intro, {len(empty)} empty")
    print(f"still under {MIN_LENGTH} characters ({len(still_short)}): {', '.join(still_short)}")
    print(f"empty: {', '.join(empty)}")


if __name__ == "__main__":
    main()
