"""Find the main photo of every sight's Russian Wikipedia article: content/sight_images.json. Uses the network.

Only file names are stored; the page shows the pictures straight from Wikimedia Commons.
Answers are cached in tools/_cache/sight_images.json; delete it to ask again.
"""

import hashlib
import json
import re
import time
from collections import Counter
from urllib.parse import quote

from build_facts import SIGHT_IMAGES, SOURCES
from check_fact_links import PAUSE, batches
from common import CACHE, fetch, write_json

API = (
    "https://ru.wikipedia.org/w/api.php?action=query&format=json&formatversion=2&redirects=1"
    "&prop=pageimages&piprop=name|original&pilicense=free&pilimit=50&titles="
)
# Local files of the Russian Wikipedia, often fair use, live under /wikipedia/ru/ instead,
# so the address tells the repository without a second request.
COMMONS = "https://upload.wikimedia.org/wikipedia/commons/"
NOT_A_PHOTO = re.compile(
    r"\b(\w*maps?|mapa|\w*karte|carte|locator|location|plan|\w*logo\w*|stamp|coat of arms|flags?|bandeira|карта|герб)\b",
    re.IGNORECASE,
)
# Looked at by hand: photos that the words above would reject...
KEEP = {"Вагах", "Виган", "Карта из Мадабы", "Пакистанский монумент", "Торре-дель-Оро", "Ханойская цитадель"}
# ...and maps, logos and a bird whose names give nothing away.
DROP = {
    "Адулис", "Аитутаки", "Дарьен (национальный парк)", "Дорога смерти", "Мазурское поозёрье", "Маргарита (остров)",
    "Мегалитические храмы Мальты", "Пальмовые острова", "Рангитото", "Рацлавицкая панорама", "Роббенэйланд", "Яс Марина",
}  # fmt: skip


def sight_articles() -> list[str]:
    titles = set()
    for path in SOURCES.glob("*.json"):
        content = json.loads(path.read_text(encoding="utf-8"))
        for sights in (content.get("sights", []), *content.get("citySights", {}).values()):
            titles |= {sight["wiki"] for sight in sights if "wiki" in sight}
    return sorted(titles)


def read_answer(text: str, titles: list[str]) -> dict[str, dict | None]:
    query = json.loads(text)["query"]
    moved = {r["from"]: r["to"] for key in ("normalized", "redirects") for r in query.get(key, [])}
    pages = {page["title"]: page for page in query["pages"]}
    answer = {}
    for title in titles:
        target = title
        while target in moved:
            target = moved[target]
        page = pages.get(target, {})
        answer[title] = {"name": page["pageimage"], "url": page["original"]["source"]} if "original" in page else None
    return answer


def find_images(titles: list[str]) -> dict[str, dict | None]:
    # Remembered per title, not per request: one new sight must not cause everything after it to be asked again.
    path = CACHE / "sight_images.json"
    known = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for batch in batches([title for title in titles if title not in known]):
        url = API + quote("|".join(batch))
        name = f"sight_images_{hashlib.sha1(url.encode()).hexdigest()[:12]}.json"
        text = fetch(url, name)
        # A cached raw answer would make an API error permanent.
        (CACHE / name).unlink()
        known |= read_answer(text, batch)
        write_json(path, known, indent=0)
        time.sleep(PAUSE)
    return known


def rejection(title: str, image: dict | None) -> str | None:
    if image is None:
        return "no free image"
    if not image["url"].startswith(COMMONS):
        return "not on Commons"
    if image["name"].lower().endswith(".svg"):
        return "svg"
    if title in DROP:
        return "not a photo, by eye"
    if title not in KEEP and NOT_A_PHOTO.search(image["name"].replace("_", " ")):
        return "not a photo, by name"
    return None


def main() -> None:
    titles = sight_articles()
    found = find_images(titles)
    result, rejected = {}, Counter()
    for title in titles:
        if reason := rejection(title, found[title]):
            rejected[reason] += 1
            if found[title]:
                print(f"{title}: {reason}: {found[title]['name']}")
        else:
            result[title] = found[title]["name"].replace("_", " ")
    write_json(SIGHT_IMAGES, result, indent=1)
    print(f"sight_images.json: {len(result)} of {len(titles)} articles; rejected: {dict(rejected)}")


if __name__ == "__main__":
    main()
