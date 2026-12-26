"""Download flags and coats of arms from Wikimedia Commons into site/media.

Writes site/data/media.json (what the site shows), content/media_sources.json (where every file came from)
and site/data/credits.json (the same for the public page).
"""

import hashlib
import html
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image

from common import CACHE, DATA, ROOT, USER_AGENT, fetch, write_json

SITE = ROOT / "site"
COMMONS_API = "https://commons.wikimedia.org/w/api.php?"
# Above this an SVG flag (detailed arms on the cloth) costs more than a raster copy.
MAX_SVG_BYTES = 150_000
# "thumb" is a standard Commons thumbnail width: other widths are throttled or refused.
KINDS = {
    "flag": {"folder": "flags", "thumb": 960, "box": (640, 640)},
    "arms": {"folder": "arms", "thumb": 500, "box": (384, 384)},
}
# Wikidata lags behind; everything else is taken as it gives it.
OVERRIDES = {
    # The motto on the arms changed in 2025, Wikidata still points at the 1997-2025 version.
    ("arms", "bf"): "Coat of arms of Burkina Faso (2025-present).svg",
}
QUERY = """
    SELECT ?item ?kind ?file ?rank ?start WHERE {
      VALUES ?item { %s }
      VALUES (?kind ?p ?ps) { ("flag" p:P41 ps:P41) ("arms" p:P94 ps:P94) }
      ?item ?p ?s. ?s ?ps ?file; wikibase:rank ?rank.
      FILTER(?rank != wikibase:DeprecatedRank)
      FILTER NOT EXISTS { ?s pq:P582 ?end }
      OPTIONAL { ?s pq:P580 ?start }
    }"""


def download(url: str, suffix: str) -> bytes:
    """Binary counterpart of common.fetch, which decodes everything as text."""
    path = CACHE / "media" / (hashlib.sha1(url.encode()).hexdigest() + suffix)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        for attempt in range(6):
            try:
                with urllib.request.urlopen(request, timeout=90) as response:
                    path.write_bytes(response.read())
                break
            except urllib.error.HTTPError as error:
                if error.code not in (429, 502, 503, 504) or attempt == 5:
                    raise
                time.sleep(int(error.headers.get("Retry-After") or 10 * (attempt + 1)))
        time.sleep(0.2)
    return path.read_bytes()


def pick_files(countries: list[dict]) -> dict[str, dict[str, str]]:
    """Commons file name of the current flag and arms of every country: {kind: {id: name}}."""
    qids = sorted(country["wikidata"] for country in countries)
    sparql = QUERY % " ".join(f"wd:{qid}" for qid in qids)
    url = "https://query.wikidata.org/sparql?format=json&query=" + urllib.parse.quote(sparql)
    options: dict[tuple[str, str], dict[str, tuple]] = {}
    for row in json.loads(fetch(url, "wikidata_media.json"))["results"]["bindings"]:
        qid = row["item"]["value"].rsplit("/", 1)[-1]
        name = urllib.parse.unquote(row["file"]["value"].rsplit("/", 1)[-1])
        weight = (row["rank"]["value"].endswith("PreferredRank"), row.get("start", {}).get("value", ""))
        files = options.setdefault((row["kind"]["value"], qid), {})
        files[name] = max(weight, files.get(name, weight))

    picked: dict[str, dict[str, str]] = {kind: {} for kind in KINDS}
    for country in countries:
        for kind in KINDS:
            if manual := OVERRIDES.get((kind, country["id"])):
                picked[kind][country["id"]] = manual
                continue
            files = options.get((kind, country["wikidata"]), {})
            best = [name for name, weight in files.items() if weight == max(files.values())]
            if len(best) > 1:
                raise SystemExit(f"{country['id']}: ambiguous {kind}: " + ", ".join(sorted(best)))
            if best:
                picked[kind][country["id"]] = best[0]
    return picked


def file_info(names: list[str], thumb: int) -> dict[str, dict]:
    """Commons imageinfo by the file name we asked for."""
    result = {}
    for start in range(0, len(names), 50):
        titles = "|".join("File:" + name for name in names[start : start + 50])
        url = COMMONS_API + urllib.parse.urlencode({
            "action": "query", "format": "json", "formatversion": 2, "redirects": 1,
            "prop": "imageinfo", "iiprop": "url|size|extmetadata", "iiurlwidth": thumb,
            "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Artist", "titles": titles,
        })  # fmt: skip
        # The list of files is part of the key: a changed list must not hit an old answer.
        key = hashlib.sha1(url.encode()).hexdigest()[:12]
        query = json.loads(fetch(url, f"commons_{key}.json"))["query"]
        moved = {m["from"]: m["to"] for m in query.get("normalized", []) + query.get("redirects", [])}
        pages = {page["title"]: page["imageinfo"][0] for page in query["pages"]}
        for name in names[start : start + 50]:
            title = "File:" + name
            while title in moved:
                title = moved[title]
            result[name] = pages[title] | {"name": title.removeprefix("File:")}
    return result


def svg_problem(data: bytes) -> str | None:
    """Why an SVG must not be published as is. The parsed tree is checked, so entities cannot hide anything."""
    if b"<?xml-stylesheet" in data:
        return "external stylesheet"
    try:
        root = ET.fromstring(data)
    except ET.ParseError as error:
        return f"invalid XML ({error})"
    if "viewBox" not in root.attrib and not {"width", "height"} <= root.attrib.keys():
        return "no size"
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1].lower() in ("script", "foreignobject"):
            return "script"
        for name, value in element.attrib.items():
            name = name.rsplit("}", 1)[-1].lower()
            if name.startswith("on"):
                return f"handler {name}"
            if name == "href" and not value.strip().startswith(("#", "data:image/")):
                return f"external link {value[:60]}"
        text = " ".join([element.text or "", *element.attrib.values()])
        if re.search(r"@import|url\(\s*['\"]?\s*(https?:)?//", text, re.I):
            return "external url in CSS"
    return None


def to_webp(data: bytes, box: tuple[int, int]) -> bytes:
    image = Image.open(io.BytesIO(data)).convert("RGBA")
    image.thumbnail(box, Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "WEBP", quality=85)
    return buffer.getvalue()


def plain(text: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


def credits(sources: dict[str, dict]) -> list[dict]:
    kinds = {options["folder"]: kind for kind, options in KINDS.items()}
    result = []
    for path, source in sources.items():
        entry = {"id": Path(path).stem, "kind": kinds[Path(path).parent.name], "file": source["file"], "url": source["page"]}
        result.append(entry | {key: source[key] for key in ("license", "author") if key in source})
    return sorted(result, key=lambda entry: (entry["id"], entry["kind"]))


def main() -> None:
    countries = json.loads((DATA / "countries.json").read_text(encoding="utf-8"))["countries"]
    picked = pick_files(countries)
    media: dict[str, dict[str, str]] = {}
    sources = {}
    written: set[Path] = set()

    for kind, options in KINDS.items():
        info = file_info(sorted(set(picked[kind].values())), options["thumb"])
        for id_, name in sorted(picked[kind].items()):
            file = info[name]
            extension, data = "webp", b""
            # A 5 MB original is not worth downloading only to be rejected.
            if kind == "flag" and name.lower().endswith(".svg"):
                if file["size"] > MAX_SVG_BYTES:
                    problem = f"{file['size'] // 1000} KB"
                else:
                    data = download(file["url"], ".svg")
                    problem = svg_problem(data)
                if problem:
                    print(f"{id_}: flag as raster: {problem}")
                else:
                    extension = "svg"
            if extension == "webp":
                data = to_webp(download(file["thumburl"], ".img"), options["box"])

            path = f"media/{options['folder']}/{id_}.{extension}"
            (SITE / path).parent.mkdir(parents=True, exist_ok=True)
            (SITE / path).write_bytes(data)
            written.add(SITE / path)
            media.setdefault(id_, {})[kind] = path
            meta = {key: plain(value["value"]) for key, value in file["extmetadata"].items()}
            source = {
                "file": file["name"],
                "page": file["descriptionurl"],
                "license": meta.get("LicenseShortName"),
                "licenseUrl": meta.get("LicenseUrl"),
                "author": meta.get("Artist"),
            }
            sources[path] = {key: value for key, value in source.items() if value}

        # A flag that switched between SVG and raster would leave its old file behind.
        for path in (SITE / "media" / options["folder"]).iterdir():
            if path not in written:
                path.unlink()

    write_json(DATA / "media.json", dict(sorted(media.items())), indent=1)
    write_json(ROOT / "content" / "media_sources.json", dict(sorted(sources.items())), indent=1)
    write_json(DATA / "credits.json", credits(sources), indent=1)

    for kind in KINDS:
        missing = [c["id"] for c in countries if c["id"] not in picked[kind]]
        print(f"{kind}: {len(picked[kind])}, missing ({len(missing)}): {' '.join(missing)}")
    borrowed = [
        c["id"] for c in countries
        if "sovereign" in c and picked["flag"].get(c["id"], "") == picked["flag"][c["sovereign"]]
    ]  # fmt: skip
    print(f"flag of the sovereign ({len(borrowed)}): {' '.join(borrowed)}")


if __name__ == "__main__":
    main()
