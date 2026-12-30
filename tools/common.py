"""Shared paths, cached downloads and the country id rule."""

import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# Windows consoles default to a legacy code page that has no Cyrillic.
sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "tools" / "_cache"
DATA = ROOT / "site" / "data"
NATURAL_EARTH = "ne_50m_admin_0_countries.geojson"
# In a subfolder, which git ignores: the file is too big for the repository.
NATURAL_EARTH_DETAILED = "natural_earth/ne_10m_admin_0_countries.geojson"
NATURAL_EARTH_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
USER_AGENT = "QuizMapDataBuilder/0.1 (personal study project; python-urllib)"
# ё goes the way of е: Russian texts use them interchangeably, and an address must not depend on that.
LATIN = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z", "и": "i", "й": "y",
    "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
    "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
})


def download(url: str, cache_name: str) -> Path:
    """Download once; later runs get the cached copy, so results are reproducible."""
    path = CACHE / cache_name
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        for attempt in range(8):
            try:
                with urllib.request.urlopen(request, timeout=90) as response:
                    path.write_bytes(response.read())
                break
            except urllib.error.HTTPError as error:
                # Public APIs throttle bursts; anything else is a real failure.
                if error.code not in (429, 502, 503, 504) or attempt == 7:
                    raise
                time.sleep(max(int(error.headers.get("Retry-After") or 0), 5 * (attempt + 1)))
    return path


def fetch(url: str, cache_name: str) -> str:
    return download(url, cache_name).read_text(encoding="utf-8")


def natural_earth_features(cache_name: str = NATURAL_EARTH) -> list[dict]:
    features = json.loads(fetch(NATURAL_EARTH_URL + Path(cache_name).name, cache_name))["features"]
    for feature in features:
        feature["id"] = country_id(feature["properties"])
    return features


def country_id(props: dict) -> str:
    code = props["ISO_A2_EH"]
    # Australian territories without a code of their own carry "AU" in ISO_A2_EH,
    # which would collide with Australia itself.
    # XK is not part of ISO 3166-1 (user-assigned), so Kosovo follows the no-code rule.
    if code in ("-99", "XK") or (code == "AU" and props["ADM0_A3"] != "AUS"):
        return props["ADM0_A3"].lower()
    return code.lower()


def slug(name: str) -> str:
    """A Russian name as lowercase Latin letters, digits and hyphens. Empty if nothing in it can be transliterated."""
    # й and ё have to be single characters for the table; foreign letters (é) only lose their accents.
    latin = unicodedata.normalize("NFC", name).lower().translate(LATIN)
    latin = re.sub(r"[\u0300-\u036f]", "", unicodedata.normalize("NFKD", latin))
    return re.sub(r"[^a-z0-9]+", "-", latin).strip("-")


def write_json(path: Path, value, **kwargs) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, **kwargs), encoding="utf-8", newline="\n")
