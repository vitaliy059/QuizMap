"""Pick the most famous city sights for the quiz: site/data/quiz_sights.json. Uses the network on a cold cache.

Fame is the number of Wikipedia language editions that have an article about the sight.
Answers are cached in tools/_cache: sight_items.json (shared with build_images.py) and sight_wikipedias.json.
Run after build_facts.py: the entries are copied from its packs.
"""

import json
import re
import time
from collections import Counter
from urllib.parse import quote

from build_images import WIKIDATA_ITEM, ask, wikidata_item
from check_data import MASK, QUIZ_FIELDS, QUIZ_SIZE, city_sights
from check_fact_links import PAUSE, batches
from common import CACHE, DATA, fetch, write_json

QUIZ_SIGHTS = DATA / "quiz_sights.json"
SITELINKS = CACHE / "sight_wikipedias.json"
SITELINKS_API = "https://www.wikidata.org/w/api.php?action=wbgetentities&format=json&props=sitelinks&ids="
# Their site ids end in "wiki" too, but they are not language editions of Wikipedia.
NOT_WIKIPEDIAS = {
    "commonswiki", "foundationwiki", "incubatorwiki", "mediawikiwiki", "metawiki", "outreachwiki",
    "sourceswiki", "specieswiki", "wikidatawiki", "wikifunctionswiki", "wikimaniawiki",
}  # fmt: skip
# Their articles are about whole towns, which every Wikipedia has, so the count says nothing about them as sights.
EXCLUDED = {
    "sd-omdurman",  # a city of millions across the river from Khartoum
    "us-santa-monika",
    "ye-glinyanye-neboskreby-shibama",  # the article is about Shibam, the city to guess
    "za-soueto",
}

# By sight id: other names of the city, and forms that the rule below misses.
MASKED = {
    "af-nishi-bamianskikh-budd": "Ниши •••ских Будд",
    "at-khoenzaltsburg": "Хоэн•••",
    "eg-biblioteka-aleksandrina": "Библиотека •••на",
    "ru-volgo-donskoy-kanal": "•••о-Донской канал",
    "am-echmiadzinskiy-kafedralnyy-sobor": "•••ский кафедральный собор",  # Эчмиадзин, now Вагаршапат
    "hu-budayskaya-krepost": "•••ская крепость",  # Буда, a half of Будапешт
    "jp-tokyo-skytree": "••• Skytree",
    "mn-ruiny-karakoruma": "Руины •••а",  # Каракорум is Хархорин
    "pl-muzey-aushvits-birkenau": "Музей •••-Биркенау",  # Аушвиц is Освенцим in German
    "ru-moskovskiy-kreml": "•••ский Кремль",
    "sy-ruiny-palmiry": "Руины •••ы",  # The city is called "Тадмор (Пальмира)"
    "tm-drevniy-merv": "Древний •••",  # Мерв, now Мары
}
# The last consonant changes in adjectives: Прага - Пражский.
ALTERNATIONS = {"г": "[гж]", "к": "[кч]", "х": "[хш]", "ц": "[цч]"}


def wikipedia_counts(items: list[str]) -> dict[str, int]:
    known = json.loads(SITELINKS.read_text(encoding="utf-8")) if SITELINKS.exists() else {}
    for batch in batches([item for item in items if item not in known]):
        name = "sight_wikipedias_answer.json"
        entities = json.loads(fetch(SITELINKS_API + quote("|".join(batch)), name))
        # A cached raw answer would make an API error permanent, and it is megabytes of titles.
        (CACHE / name).unlink()
        for item in batch:
            sites = entities["entities"][item]["sitelinks"].keys()
            known[item] = sum(site.endswith("wiki") and site not in NOT_WIKIPEDIAS for site in sites)
        write_json(SITELINKS, known, indent=0)
        time.sleep(PAUSE)
    return known


def mask(name: str, city: str) -> str:
    """Hide the stem of the city's name and keep the ending: "Пражский Град" - "•••ский Град"."""
    stem = re.sub(r"[аеёиоуыэюяйь]+$", "", city)
    stem = re.escape(stem[:-1]) + ALTERNATIONS.get(stem[-1], re.escape(stem[-1]))
    # The name as it is, an adjective with whatever stands before its suffix (Пиза - Пизанская), a case form.
    forms = rf"{re.escape(city)}\b|{stem}\w*?(?=ск\w+)|{stem}(?=[аеёиоуыэюяйьмх]*\b)"
    return re.sub(rf"\b(?:{forms})", MASK, name)


def quiz_entry(city: dict, sight: dict) -> dict:
    entry = {"id": sight["id"], "city": city["id"]} | {field: sight[field] for field in QUIZ_FIELDS if field in sight}
    masked = MASKED.get(sight["id"], mask(sight["name"], city["name"]))
    return entry | ({"masked": masked} if masked != sight["name"] else {})


def main() -> None:
    cities = {city["id"]: city for city in json.loads((DATA / "cities.json").read_text(encoding="utf-8"))["cities"]}
    sights = [(cities[city], sight) for city, sight in city_sights() if "images" in sight and "wiki" in sight]
    items = ask(sorted(sight["wiki"] for _, sight in sights), WIKIDATA_ITEM, wikidata_item, "sight_items")
    if unresolved := [sight["wiki"] for _, sight in sights if not items[sight["wiki"]]]:
        print(f"no Wikidata item: {', '.join(unresolved)}")
    known = [(city, sight) for city, sight in sights if items[sight["wiki"]]]
    counts = wikipedia_counts(sorted({items[sight["wiki"]] for _, sight in known}))

    def fame(sight: dict) -> int:
        return counts[items[sight["wiki"]]]

    ranked = sorted(
        ((city, sight) for city, sight in known if sight["id"] not in EXCLUDED),
        key=lambda pair: (-fame(pair[1]), -pair[0].get("population", {}).get("value", 0), pair[1]["id"]),
    )[:QUIZ_SIZE]
    entries = sorted((quiz_entry(city, sight) for city, sight in ranked), key=lambda entry: entry["id"])
    write_json(QUIZ_SIGHTS, entries, separators=(",", ":"))

    print(f"{len(sights)} candidates; the last one chosen has {fame(ranked[-1][1])} Wikipedias")
    print(f"cities: {Counter(city['name'] for city, _ in ranked).most_common(15)}")
    print(f"{sum('masked' in entry for entry in entries)} masked names")
    print(f"quiz_sights.json: {len(entries)} sights, {QUIZ_SIGHTS.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
