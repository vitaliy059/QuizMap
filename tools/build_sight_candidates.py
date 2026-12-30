"""Offer several photos of every sight to reviewers and merge what they choose: content/sight_photos.json.

Metadata cannot tell an exterior from an interior or a portrait, so somebody has to look. Steps, in order:
  collect  find up to 8 candidates per sight -> tools/_cache/sight_candidates.json (network)
  sheets   draw them on numbered contact sheets -> tools/_cache/sight_review/sheet_NNN.jpg and .json (network)
  merge    read the reviewers' picks_NNN.json from the same folder -> content/sight_photos.json
`collect` and `sheets` take a set: --quiz (the default), --all, or --titles FILE with an article title per line.

Sights already in sight_candidates.json are not asked about again, sights already on a sheet are not drawn again:
a bigger set continues the numbering, and the picks made so far stay valid.
"""

import argparse
import hashlib
import json
import time
from collections import Counter
from itertools import batched
from pathlib import Path
from urllib.parse import quote, urlencode

from PIL import Image, ImageDraw, ImageFont

from build_facts import PACKS
from build_images import COMMONS, SIGHT_IMAGES, WIKIDATA_ITEM, ask, rejection, wikidata_item
from check_fact_links import batches
from common import CACHE, DATA, ROOT, download, fetch, write_json

CANDIDATES = CACHE / "sight_candidates.json"
REVIEW = CACHE / "sight_review"
PHOTOS = ROOT / "content" / "sight_photos.json"
# Raw answers in a subfolder, which git ignores: they only let an interrupted run go on from where it stopped.
ANSWERS = "sight_api"
THUMBS = "sight_thumbs"

COMMONS_API = "https://commons.wikimedia.org/w/api.php?action=query&format=json&formatversion=2&"
ENTITIES_API = (
    "https://www.wikidata.org/w/api.php?action=wbgetentities&format=json&props=claims|sitelinks&sitefilter=enwiki&ids="
)
# prop=images of the ordinary API is alphabetical; this one keeps the order of the article and leaves icons out.
MEDIA_LIST = "https://%s.wikipedia.org/api/rest_v1/page/media-list/%s"
# image, aerial view, nighttime view, panoramic view, interior
IMAGE_CLAIMS = ("P18", "P8592", "P3451", "P4291", "P5775")

MAX_CANDIDATES = 8
# Kept for article pictures: files that merely claim to depict a sight are often its tiles, paintings or a far skyline,
# and there are enough of them to fill everything, while an article nearly always shows the sight as a whole.
ARTICLE_SLOTS = 3
MAX_PICKS = 3
MIN_SIDE = 800
SEARCH_LIMIT = 30  # more than fits, because the filter takes some
GROUP = 50  # sights between two saves of the manifest
PAUSE = 0.3  # seconds
THUMB_WIDTH = 330  # a standard Commons width: others are throttled or refused

ROWS = 5
SHEET_WIDTH = 1568  # anything bigger is scaled down when a reviewer opens it
MARGIN = 8
HEADER = 34
MAX_HEIGHT = (SHEET_WIDTH - MARGIN) // ROWS - HEADER - MARGIN  # so that five rows fit into a square
FONT = "C:/Windows/Fonts/arialbd.ttf"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def all_sights() -> list[dict]:
    """Every sight with a photo. One per article: photos belong to the article."""
    images = read_json(SIGHT_IMAGES)
    by_title = {}
    for path in sorted(PACKS.glob("*.json")):
        if path.stem == "index":
            continue
        for country, content in read_json(path).items():
            places = [(None, content.get("sights", [])), *content.get("citySights", {}).items()]
            for city, sights in places:
                for sight in sights:
                    if sight.get("wiki") in images:
                        entry = {"id": sight["id"], "name": sight["name"], "wiki": sight["wiki"]}
                        by_title.setdefault(sight["wiki"], entry | {"city": city, "country": country})
    return sorted(by_title.values(), key=lambda sight: sight["id"])


def chosen_sights(args: argparse.Namespace) -> list[dict]:
    sights = all_sights()
    if args.all:
        return sights
    if args.titles:
        titles = {line.strip() for line in args.titles.read_text(encoding="utf-8").splitlines() if line.strip()}
    else:
        titles = {sight["wiki"] for sight in read_json(DATA / "quiz_sights.json")}
    if unknown := titles - {sight["wiki"] for sight in sights}:
        raise SystemExit(f"no sight with a photo for: {', '.join(sorted(unknown))}")
    return [sight for sight in sights if sight["wiki"] in titles]


def get(url: str) -> dict:
    name = f"{ANSWERS}/{hashlib.sha1(url.encode()).hexdigest()}.json"
    for attempt in range(1, 9):
        if not (CACHE / name).exists():
            time.sleep(PAUSE)
        answer = json.loads(fetch(url, name))
        if "error" not in answer:
            return answer
        # A cached answer would make the error permanent.
        (CACHE / name).unlink()
        # The search reports overload with status 200, so fetch does not see it.
        if "too-busy" not in answer["error"]["code"]:
            break
        print(f"search is busy, attempt {attempt}", flush=True)
        time.sleep(10 * attempt)
    raise SystemExit(f"{url}: {answer['error']}")


def tidy(name: str) -> str:
    name = " ".join(name.replace("_", " ").split())
    return name[:1].upper() + name[1:]


def file_info(names: list[str], thumb: bool = False) -> dict[str, dict]:
    """Commons imageinfo by the asked name; files that Commons does not have are absent."""
    result = {}
    props = {"prop": "imageinfo", "iiprop": "size|mime|url" if thumb else "size|mime", "redirects": 1}
    if thumb:
        props["iiurlwidth"] = THUMB_WIDTH
    for batch in batches([f"File:{name}" for name in dict.fromkeys(names)]):
        query = get(COMMONS_API + urlencode(props | {"titles": "|".join(batch)}))["query"]
        moved = {m["from"]: m["to"] for key in ("normalized", "redirects") for m in query.get(key, [])}
        pages = {page["title"]: page for page in query["pages"]}
        for title in batch:
            target = title
            while target in moved:
                target = moved[target]
            if "imageinfo" in pages[target]:
                result[title.removeprefix("File:")] = file_entry(pages[target])
    return result


def file_entry(page: dict) -> dict:
    return page["imageinfo"][0] | {"file": page["title"].removeprefix("File:")}


def entities(items: list[str]) -> dict[str, dict]:
    result = {}
    for batch in batched(items, GROUP):
        result |= get(ENTITIES_API + "|".join(batch))["entities"]
    return result


def claimed_images(entity: dict) -> list[tuple[str, str]]:
    return [
        (prop, tidy(claim["mainsnak"]["datavalue"]["value"]))
        for prop in IMAGE_CLAIMS
        for claim in entity.get("claims", {}).get(prop, [])
        if claim["rank"] != "deprecated" and "datavalue" in claim["mainsnak"]
    ]


def depicting_files(item: str) -> list[dict]:
    search = {
        "generator": "search", "gsrsearch": f"haswbstatement:P180={item} filetype:bitmap", "gsrnamespace": 6,
        "gsrlimit": SEARCH_LIMIT, "prop": "imageinfo", "iiprop": "size|mime",
    }  # fmt: skip
    pages = get(COMMONS_API + urlencode(search)).get("query", {}).get("pages", [])
    return [file_entry(page) for page in sorted(pages, key=lambda page: page["index"]) if "imageinfo" in page]


def article_images(language: str, title: str) -> list[str]:
    url = MEDIA_LIST % (language, quote(title.replace(" ", "_"), safe=""))
    return [
        tidy(item["title"].partition(":")[2])
        for item in get(url)["items"]
        # Local files, often fair use, live in another folder.
        if item["type"] == "image" and any("/wikipedia/commons/" in source["src"] for source in item.get("srcset", []))
    ]


def add(candidates: list[dict], source: str, file: dict | None) -> None:
    """Append the file unless it is unsuitable or known."""
    if file is None or file["file"] in {c["file"] for c in candidates}:
        return
    # The current photo is what the others are compared with, so it stays even if it is small or a PNG.
    if source != "current":
        if file["mime"] not in ("image/jpeg", "image/png") or max(file["width"], file["height"]) < MIN_SIDE:
            return
        if rejection({"name": file["file"], "url": COMMONS}):
            return
        # A PNG is usually a drawing or a map.
        if file["mime"] == "image/png" and candidates:
            return
    candidates.append({"file": file["file"], "source": source, "width": file["width"], "height": file["height"]})


def collect_group(sights: list[dict], items: dict[str, str | None], images: dict[str, str]) -> dict[str, dict]:
    known = entities(sorted({items[s["wiki"]] for s in sights if items[s["wiki"]]}))
    named = {}
    for sight in sights:
        entity = known.get(items[sight["wiki"]], {})
        articles = [("ru", sight["wiki"])]
        if english := entity.get("sitelinks", {}).get("enwiki"):
            articles.insert(0, ("en", english["title"]))
        named[sight["id"]] = (
            [("current", images[sight["wiki"]]), *claimed_images(entity)],
            [(f"{language}wiki", name) for language, title in articles for name in article_images(language, title)],
        )
    info = file_info([name for lists in named.values() for names in lists for _, name in names])

    result = {}
    for sight in sights:
        item = items[sight["wiki"]]
        main, article = named[sight["id"]]
        candidates: list[dict] = []
        for source, name in main:
            add(candidates, source, info.get(name))
        del candidates[MAX_CANDIDATES:]
        start = len(candidates)
        for source, name in article:
            add(candidates, source, info.get(name))
        candidates, from_article = candidates[:start], candidates[start:]
        room = MAX_CANDIDATES - start
        reserved = from_article[: min(room, ARTICLE_SLOTS)]
        depicting = [*candidates, *reserved]
        for file in depicting_files(item) if item and len(depicting) < MAX_CANDIDATES else []:
            add(depicting, "P180", file)
        depicting = depicting[start + len(reserved) :][: room - len(reserved)]
        chosen = {c["file"] for c in depicting}
        candidates += depicting + [c for c in from_article if c["file"] not in chosen][: room - len(depicting)]
        result[sight["id"]] = {"wiki": sight["wiki"], "item": item, "candidates": candidates}
    return result


def collect(sights: list[dict]) -> None:
    manifest = read_json(CANDIDATES) if CANDIDATES.exists() else {}
    images = read_json(SIGHT_IMAGES)
    items = ask([sight["wiki"] for sight in sights], WIKIDATA_ITEM, wikidata_item, "sight_items")
    left = [sight for sight in sights if sight["id"] not in manifest]
    for number, group in enumerate(batched(left, GROUP), 1):
        manifest |= collect_group(list(group), items, images)
        write_json(CANDIDATES, dict(sorted(manifest.items())), indent=0)
        print(f"{min(number * GROUP, len(left))} of {len(left)} collected", flush=True)

    found = {sight["id"]: manifest[sight["id"]]["candidates"] for sight in sights}
    print(f"{len(found)} sights, by number of candidates: {sorted(Counter(map(len, found.values())).items())}")
    print(f"candidates by source: {dict(Counter(c['source'] for files in found.values() for c in files))}")
    print(f"sights by source: {dict(Counter(s for files in found.values() for s in {c['source'] for c in files}))}")
    print("2 or fewer: " + ", ".join(f"{id_} ({len(files)})" for id_, files in found.items() if len(files) <= 2))


def thumb_name(file: str) -> str:
    return f"{THUMBS}/{hashlib.sha1(file.encode()).hexdigest()}.img"


def download_thumbs(files: list[str]) -> None:
    missing = [file for file in dict.fromkeys(files) if not (CACHE / thumb_name(file)).exists()]
    info = file_info(missing, thumb=True)
    for number, file in enumerate(missing, 1):
        download(info[file]["thumburl"], thumb_name(file))
        time.sleep(PAUSE / 3)
        if number % 200 == 0:
            print(f"{number} of {len(missing)} thumbnails", flush=True)


def draw_row(letter: str, row: dict) -> Image.Image:
    thumbs = {
        number: Image.open(CACHE / thumb_name(file)).convert("RGB") for number, file in row["candidates"].items()
    }

    def split(count: int) -> tuple[int, list[tuple[str, ...]]]:
        """Height of the pictures if they are put on so many lines."""
        lines = list(batched(thumbs, -(-len(thumbs) // count)))
        heights = [
            (SHEET_WIDTH - MARGIN * (len(line) + 1)) / sum(thumbs[n].width / thumbs[n].height for n in line)
            for line in lines
        ]
        return int(min((MAX_HEIGHT - MARGIN * (count - 1)) / count, *heights)), lines

    # Two lines help when panoramas would squeeze everything else.
    height, lines = max(split(1), split(2), key=lambda option: option[0])
    image = Image.new("RGB", (SHEET_WIDTH, HEADER + (height + MARGIN) * len(lines)), "white")
    draw = ImageDraw.Draw(image)
    place = ", ".join(filter(None, (row["city"], row["country"])))
    draw.text((MARGIN, 3), f"{letter}. {row['name']} — {place}", font=ImageFont.truetype(FONT, 24), fill="black")
    for index, line in enumerate(lines):
        left, top = MARGIN, HEADER + index * (height + MARGIN)
        for number in line:
            width = max(1, int(height * thumbs[number].width / thumbs[number].height))
            image.paste(thumbs[number].resize((width, height), Image.Resampling.LANCZOS), (left, top))
            draw.rectangle((left, top, left + 27, top + 30), fill="yellow", outline="black")
            draw.text((left + 14, top + 16), number, font=ImageFont.truetype(FONT, 26), fill="black", anchor="mm")
            left += width + MARGIN
    return image


def sheets(sights: list[dict]) -> None:
    manifest = read_json(CANDIDATES)
    cities = {city["id"]: city["name"] for city in read_json(DATA / "cities.json")["cities"]}
    countries = {country["id"]: country["name"] for country in read_json(DATA / "countries.json")["countries"]}
    done = {path.stem: read_json(path) for path in sorted(REVIEW.glob("sheet_*.json"))}
    drawn = {row["id"] for rows in done.values() for row in rows.values()}
    left = [sight for sight in sights if sight["id"] not in drawn]
    if missing := [sight["id"] for sight in left if sight["id"] not in manifest]:
        raise SystemExit(f"run collect first, no candidates for: {', '.join(missing)}")
    download_thumbs([c["file"] for sight in left for c in manifest[sight["id"]]["candidates"]])

    REVIEW.mkdir(parents=True, exist_ok=True)
    first = max((int(name.removeprefix("sheet_")) for name in done), default=0) + 1
    for number, group in enumerate(batched(left, ROWS), first):
        rows = {}
        for letter, sight in zip("ABCDE", group):
            files = [candidate["file"] for candidate in manifest[sight["id"]]["candidates"]]
            rows[letter] = {
                "id": sight["id"],
                "name": sight["name"],
                "city": cities.get(sight["city"]),
                "country": countries[sight["country"]],
                "wiki": sight["wiki"],
                "candidates": {str(index): file for index, file in enumerate(files, 1)},
            }
        images = [draw_row(letter, row) for letter, row in rows.items()]
        sheet = Image.new("RGB", (SHEET_WIDTH, sum(image.height for image in images)))
        top = 0
        for image in images:
            sheet.paste(image, (0, top))
            top += image.height
        name = f"sheet_{number:03}"
        sheet.save(REVIEW / f"{name}.jpg", quality=88)
        # Last, because this file is what marks the sheet as finished.
        write_json(REVIEW / f"{name}.json", rows, indent=1)
        done[name] = rows
    index = {name: [row["id"] for row in rows.values()] for name, rows in done.items()}
    write_json(REVIEW / "index.json", index, indent=1)
    print(f"{len(done)} sheets, {len(done) - first + 1} of them new, in {REVIEW}")


def pick_problem(pick: list, candidates: dict[str, str]) -> str | None:
    if not isinstance(pick, list) or not all(type(number) is int for number in pick):
        return "not a list of numbers"
    if len(pick) > MAX_PICKS:
        return f"more than {MAX_PICKS} numbers"
    if len(set(pick)) != len(pick):
        return "a number is repeated"
    if wrong := [number for number in pick if str(number) not in candidates]:
        return f"no candidate {wrong}"
    return None


def merge(review: Path, out: Path) -> None:
    problems, unpicked, empty, short, photos = [], [], [], [], {}
    paths = sorted(review.glob("sheet_*.json"))
    picks_paths = {path.with_name(path.name.replace("sheet_", "picks_")) for path in paths}
    problems += [f"{path.name}: no such sheet" for path in review.glob("picks_*.json") if path not in picks_paths]
    for path in paths:
        rows = {row["id"]: row for row in read_json(path).values()}
        picks_path = path.with_name(path.name.replace("sheet_", "picks_"))
        if not picks_path.exists():
            unpicked.append(path.stem)
            continue
        try:
            picks = read_json(picks_path)
        except ValueError as error:
            problems.append(f"{picks_path.name}: {error}")
            continue
        problems += [f"{picks_path.name}: {id_} is not on the sheet" for id_ in picks.keys() - rows.keys()]
        problems += [f"{picks_path.name}: {id_} is missing" for id_ in rows.keys() - picks.keys()]
        for id_ in rows.keys() & picks.keys():
            pick, row = picks[id_].get("pick"), rows[id_]
            if problem := pick_problem(pick, row["candidates"]):
                problems.append(f"{picks_path.name}: {id_}: {problem}")
            elif not pick:
                empty.append(id_)
            else:
                photos[row["wiki"]] = [row["candidates"][str(number)] for number in pick]
                if len(pick) < MAX_PICKS:
                    short.append(f"{id_} ({len(pick)})")
    if problems:
        raise SystemExit("nothing written:\n" + "\n".join(sorted(problems)))
    merged = (read_json(out) if out.exists() else {}) | photos
    write_json(out, dict(sorted(merged.items())), indent=1)
    print(f"sheets without picks ({len(unpicked)}): {', '.join(unpicked)}")
    print(f"empty picks ({len(empty)}): {', '.join(sorted(empty))}")
    print(f"fewer than {MAX_PICKS} ({len(short)}): {', '.join(sorted(short))}")
    print(f"{out.name}: {len(photos)} sights from the picks, {len(merged)} in total")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=("collect", "sheets", "merge"))
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--quiz", action="store_true", help="the sights of the quiz (default)")
    group.add_argument("--all", action="store_true", help="every sight with a photo")
    group.add_argument("--titles", type=Path, help="a file with an article title per line")
    parser.add_argument("--review", type=Path, default=REVIEW, help="merge: folder with sheets and picks")
    parser.add_argument("--out", type=Path, default=PHOTOS, help="merge: file to update")
    args = parser.parse_args()
    if args.step == "merge":
        merge(args.review, args.out)
    else:
        {"collect": collect, "sheets": sheets}[args.step](chosen_sights(args))


if __name__ == "__main__":
    main()
