"""Shared paths, cached downloads and the country id rule."""

import json
import sys
import time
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
NATURAL_EARTH_URL = (
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/" + NATURAL_EARTH
)
USER_AGENT = "QuizMapDataBuilder/0.1 (personal study project; python-urllib)"


def fetch(url: str, cache_name: str) -> str:
    """Download once; later runs read the cached copy, so results are reproducible."""
    path = CACHE / cache_name
    if not path.exists():
        CACHE.mkdir(exist_ok=True)
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        for attempt in range(5):
            try:
                with urllib.request.urlopen(request, timeout=90) as response:
                    path.write_bytes(response.read())
                break
            except urllib.error.HTTPError as error:
                # Public APIs throttle bursts; anything else is a real failure.
                if error.code not in (429, 502, 503, 504) or attempt == 4:
                    raise
                time.sleep(int(error.headers.get("Retry-After") or 5 * (attempt + 1)))
    return path.read_text(encoding="utf-8")


def natural_earth_features() -> list[dict]:
    features = json.loads(fetch(NATURAL_EARTH_URL, NATURAL_EARTH))["features"]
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


def write_json(path: Path, value, **kwargs) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, **kwargs), encoding="utf-8", newline="\n")
