"""Find a photo of every sight: content/sight_images.json. Uses the network.

It is the main picture of the Russian Wikipedia article or, where that is a logo, a map or missing, the one in Wikidata.
Only file names are stored; the page shows the pictures straight from Wikimedia Commons.
Answers are cached in tools/_cache: sight_images.json, sight_items.json, cities_sights_*; delete them to ask again.
"""

import hashlib
import json
import re
import time
from collections import Counter
from collections.abc import Callable
from urllib.parse import quote

from build_cities import IMAGE_BATCH, IMAGE_QUERY, pick_image, query_wikidata
from build_facts import SIGHT_IMAGES, SOURCES
from check_fact_links import PAUSE, batches
from common import CACHE, fetch, write_json

API = "https://ru.wikipedia.org/w/api.php?action=query&format=json&formatversion=2&redirects=1&prop=%s&titles="
PAGE_IMAGE = "pageimages&piprop=name|original&pilicense=free&pilimit=50"
WIKIDATA_ITEM = "pageprops&ppprop=wikibase_item"
# Local files of the Russian Wikipedia, often fair use, live under /wikipedia/ru/ instead,
# so the address tells the repository without a second request.
COMMONS = "https://upload.wikimedia.org/wikipedia/commons/"
NOT_A_PHOTO = re.compile(
    r"\b(\w*maps?|mapa|\w*karte|carte|locator|location|plan|\w*logo\w*|stamp|coat of arms|flags?|bandeira|карта|герб)\b",
    re.IGNORECASE,
)
# Looked at by hand: photos that the words above would reject...
KEEP = {
    "International border at Wagah - evening flag lowering ceremony.jpg",  # Вагах
    "Calle Crisologo, Vigan, Philippines (50025182191).jpg",  # Виган
    "Madaba map.jpg",  # Карта из Мадабы
    "Flag of Pakistan on National Monument.JPG",  # Пакистанский монумент
    "Torre del Oro flag Seville Spain.jpg",  # Торре-дель-Оро
    "Flag tower, Hanoi.jpg",  # Ханойская цитадель
}
# ...and maps, logos and other misleading pictures whose names give nothing away.
DROP = {
    "MapHymiariteKingdom.jpg",  # Адулис
    "Cook-wiki.png",  # Аитутаки
    "Thraupis-episcopus-001.jpg",  # Дарьен (национальный парк)
    "Camino a los Yungas (detall).png",  # Дорога смерти
    "Pojezierze Mazurskie.png",  # Мазурское поозёрье
    "Caribbean - Isla Margarita.PNG",  # Маргарита (остров)
    "Sites préhistoriques maltais.png",  # Мегалитические храмы Мальты
    "Dubai new developments.png",  # Пальмовые острова
    "NZ-Rangitoto.png",  # Рангитото
    "National museum in Wrocław 03.png",  # Рацлавицкая панорама
    "Robbenisland.png",  # Роббенэйланд
    "Yas Marina Circuit.png",  # Яс Марина
    "Pteroglossus-torquatus-001.jpg",  # Дарьен (национальный парк), a bird again
    "Petite sirène de Copenhague (conforme à la loi danoise).JPG",  # Русалочка (статуя): the statue is blanked out for copyright reasons
    "Chuuk Islands from ISS.jpg",  # Трук (острова): empty ocean from orbit
}


def sight_articles() -> list[str]:
    titles = set()
    for path in SOURCES.glob("*.json"):
        content = json.loads(path.read_text(encoding="utf-8"))
        for sights in (content.get("sights", []), *content.get("citySights", {}).values()):
            titles |= {sight["wiki"] for sight in sights if "wiki" in sight}
    return sorted(titles)


def page_image(page: dict) -> dict | None:
    return {"name": page["pageimage"], "url": page["original"]["source"]} if "original" in page else None


def wikidata_item(page: dict) -> str | None:
    return page.get("pageprops", {}).get("wikibase_item")


def read_answer(text: str, titles: list[str], pick: Callable[[dict], dict | str | None]) -> dict:
    query = json.loads(text)["query"]
    moved = {r["from"]: r["to"] for key in ("normalized", "redirects") for r in query.get(key, [])}
    pages = {page["title"]: page for page in query["pages"]}
    answer = {}
    for title in titles:
        target = title
        while target in moved:
            target = moved[target]
        answer[title] = pick(pages.get(target, {}))
    return answer


def ask(titles: list[str], prop: str, pick: Callable[[dict], dict | str | None], cache_name: str) -> dict:
    # Remembered per title, not per request: one new sight must not cause everything after it to be asked again.
    path = CACHE / f"{cache_name}.json"
    known = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for batch in batches([title for title in titles if title not in known]):
        url = API % prop + quote("|".join(batch))
        name = f"{cache_name}_{hashlib.sha1(url.encode()).hexdigest()[:12]}.json"
        text = fetch(url, name)
        # A cached raw answer would make an API error permanent.
        (CACHE / name).unlink()
        known |= read_answer(text, batch, pick)
        write_json(path, known, indent=0)
        time.sleep(PAUSE)
    return known


def wikidata_images(titles: list[str]) -> dict[str, dict | None]:
    items = ask(titles, WIKIDATA_ITEM, wikidata_item, "sight_items")
    rows = query_wikidata("sights", IMAGE_QUERY, sorted({items[t] for t in titles if items[t]}), IMAGE_BATCH)
    names = {title: pick_image(rows[items[title]]) if items[title] else None for title in titles}
    # Wikidata takes pictures from Commons only.
    return {title: {"name": name, "url": COMMONS + name} if name else None for title, name in names.items()}


def rejection(image: dict | None) -> str | None:
    if image is None:
        return "no free image"
    name = image["name"].replace("_", " ")
    if not image["url"].startswith(COMMONS):
        return "not on Commons"
    if name.lower().endswith(".svg"):
        return "svg"
    if name in DROP:
        return "not a photo, by eye"
    if name not in KEEP and NOT_A_PHOTO.search(name):
        return "not a photo, by name"
    return None


def main() -> None:
    titles = sight_articles()
    sources = {
        "Wikipedia": lambda left: ask(left, PAGE_IMAGE, page_image, "sight_images"),
        "Wikidata": wikidata_images,
    }
    result, left = {}, titles
    for source, find in sources.items():
        found = find(left)
        reasons = {title: rejection(found[title]) for title in left}
        good = [title for title in left if not reasons[title]]
        left = [title for title in left if reasons[title]]
        result |= {title: found[title]["name"].replace("_", " ") for title in good}
        for title in left:
            if found[title]:
                print(f"{source}: {title}: {reasons[title]}: {found[title]['name']}")
        print(f"{source}: {len(good)} photos, rejected: {dict(Counter(reasons[title] for title in left))}")
    write_json(SIGHT_IMAGES, dict(sorted(result.items())), indent=1)
    print(f"sight_images.json: {len(result)} of {len(titles)} articles; none for: {', '.join(left)}")


if __name__ == "__main__":
    main()
