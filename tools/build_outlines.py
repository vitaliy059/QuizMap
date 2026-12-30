"""Build site/data/outlines.json, the silhouettes for the quiz, from Natural Earth 1:10m.

The map stays on 1:50m, which is light enough to pan as SVG but looks blunt when one country fills the screen.
"""

import gzip
import json
from collections import defaultdict
from collections.abc import Iterable
from math import cosh, hypot, pi, sqrt

import numpy as np
from shapely import make_valid, set_precision, transform
from shapely.affinity import affine_transform, translate
from shapely.geometry import MultiPolygon, Polygon, box, shape
from shapely.ops import unary_union

from common import DATA, NATURAL_EARTH_DETAILED, natural_earth_features, write_json

# At 1:10m these are features of their own; here they follow the 1:50m map, or they would be bites out of the shape.
PART_OF = {"esb": "cy", "wsb": "cy", "cnm": "cy", "usg": "cu", "spi": "ar", "brt": "sd"}

# Units of the world map: the whole of it is 1000 wide.
WORLD_WIDTH = 1000
ISLAND_REACH = 6  # about 240 km at the equator: enough for Bornholm and between the islands of Cabo Verde
ISLAND_REACH_RATIO = 2  # to the square root of the area: takes in both halves of Malaysia, but not Svalbard

# Units of the finished silhouette. One is about a pixel of a phone with a 3x screen.
SIZE = 1000
TOLERANCE = 0.5
MIN_ISLAND_AREA = 2
SPECK_AREA = 50  # an island this small is only a dot of a couple of CSS pixels
SPECK_REACH = 100  # how far such a dot may push the edge of the box

MIN_POINTS = 25  # with fewer the shape is a crude polygon that nobody could recognise
MIN_FILL = 0.02  # share of the box that is land: with less there are only specks to see (the Marshall Islands)
MIN_SHARE = 0.75  # of all the land: with less it is a single island of a scattered country (Kiribati, Micronesia)


def mercator(points: np.ndarray) -> np.ndarray:
    """The projection of the map, y pointing down."""
    lon, lat = np.radians(points).T
    return np.column_stack([lon, -np.arcsinh(np.tan(lat))]) * WORLD_WIDTH / (2 * pi)


def polygons_of(geometry) -> list[Polygon]:
    return [part for part in getattr(geometry, "geoms", [geometry]) if isinstance(part, Polygon)]


def join_antimeridian(polygons: list[Polygon]) -> list[Polygon]:
    """Move what lies beyond 180 degrees next to the main part and heal the cut."""
    main = max(polygons, key=lambda polygon: polygon.area).centroid.x
    moved = [translate(p, -WORLD_WIDTH * round((p.centroid.x - main) / WORLD_WIDTH)) for p in polygons]
    return polygons_of(unary_union(moved))


def land(polygons: Iterable[Polygon]) -> float:
    """Total area without the stretch of the projection, which makes Svalbard as big as the rest of Norway."""
    return sum(p.area / cosh(2 * pi * p.centroid.y / WORLD_WIDTH) ** 2 for p in polygons)


def gap(a: Polygon, b: Polygon) -> float:
    """Distance between the bounding boxes."""
    (ax0, ay0, ax1, ay1), (bx0, by0, bx1, by1) = a.bounds, b.bounds
    return hypot(max(0, ax0 - bx1, bx0 - ax1), max(0, ay0 - by1, by0 - ay1))


def without_far_parts(polygons: list[Polygon]) -> list[Polygon]:
    """The polygons that make up a country as people picture it.

    Grows from the largest one from neighbour to neighbour, and the smaller an island is, the closer it has to be.
    Otherwise a few distant specks (the Canaries, Juan Fernandez) would shrink the country itself.
    """
    main, *rest = sorted(polygons, key=lambda polygon: -polygon.area)
    parts = [main]
    for part in parts:  # goes on over the parts added on the way
        near = [p for p in rest if gap(p, part) <= max(ISLAND_REACH, ISLAND_REACH_RATIO * sqrt(p.area))]
        parts += near
        rest = [p for p in rest if p not in near]
    return parts


def fit(shapes: MultiPolygon) -> MultiPolygon:
    """Scale to the SIZE box, touching its edges."""
    x0, y0, x1, y1 = shapes.bounds
    scale = SIZE / max(x1 - x0, y1 - y0)
    return affine_transform(shapes, [scale, 0, 0, scale, -x0 * scale, -y0 * scale])


def without_specks(polygons: list[Polygon]) -> MultiPolygon:
    """Drop the dots that lie apart: the frame would grow, and the country shrink, for something hardly visible.

    Antigua and Barbuda would otherwise take up a third of the box because of Redonda.
    """
    x0, y0, x1, y1 = MultiPolygon(polygons).bounds
    unit = max(x1 - x0, y1 - y0) / SIZE
    largest = max(p.area for p in polygons)
    islands = MultiPolygon([p for p in polygons if p.area >= min(SPECK_AREA * unit**2, largest)])
    frame = box(*islands.bounds).buffer(SPECK_REACH * unit, join_style="mitre")
    return MultiPolygon([p for p in polygons if frame.contains(p)])


def simplify(shapes: MultiPolygon) -> MultiPolygon:
    """Drop what is too small to see: details of the borders, islets and enclaves."""
    visible = [
        Polygon(p.exterior, [ring for ring in p.interiors if Polygon(ring).area >= MIN_ISLAND_AREA])
        for p in shapes.geoms
        if Polygon(p.exterior).area >= MIN_ISLAND_AREA
    ]
    return MultiPolygon(polygons_of(MultiPolygon(visible).simplify(TOLERANCE, preserve_topology=True)))


def number_pair(x: int, y: int) -> str:
    return f"{x}{y}" if y < 0 else f"{x} {y}"


def to_path(rings: list[list[tuple[int, int]]]) -> str:
    d = ""
    x = y = 0
    for ring in rings:
        start = ring[0]
        d += ("m" if d else "M") + number_pair(start[0] - x, start[1] - y)
        steps = [number_pair(x2 - x1, y2 - y1) for (x1, y1), (x2, y2) in zip(ring, ring[1:-1])]
        d += "l" + "".join(step if step[0] == "-" or not i else " " + step for i, step in enumerate(steps)) + "z"
        x, y = start  # closing a ring takes the pen back to its start
    return d


def build_outline(polygons: list[Polygon]) -> tuple[dict, int] | None:
    """The outline and its number of points, None if nobody could recognise the country by it."""
    whole = join_antimeridian(polygons)
    kept = without_specks(without_far_parts(whole))
    share = land(kept.geoms) / land(whole)
    shapes = simplify(fit(kept))
    # set_precision, because rounding on its own would make neighbouring lines cross. It also eats
    # spikes thinner than a unit, and if one of them was the edge, the rest has to be fitted again.
    left = top = width = height = 0
    while (left, top, max(width, height)) != (0, 0, SIZE):
        shapes = MultiPolygon(polygons_of(set_precision(fit(shapes), 1)))
        left, top, width, height = map(round, shapes.bounds)
    rings = [
        [(round(x), round(y)) for x, y in ring.coords]
        for polygon in shapes.geoms
        for ring in (polygon.exterior, *polygon.interiors)
    ]
    points = sum(len(ring) - 1 for ring in rings)
    if points < MIN_POINTS or shapes.area < MIN_FILL * width * height or share < MIN_SHARE:
        return None
    return {"width": width, "height": height, "d": to_path(rings)}, points


def main() -> None:
    countries = json.loads((DATA / "countries.json").read_text(encoding="utf-8"))["countries"]
    states = [country["id"] for country in countries if country["kind"] != "dependency"]
    polygons = defaultdict(list)
    for feature in natural_earth_features(NATURAL_EARTH_DETAILED):
        id_ = feature["id"]
        # make_valid: the border of Egypt crosses itself.
        polygons[PART_OF.get(id_, id_)] += polygons_of(transform(make_valid(shape(feature["geometry"])), mercator))

    outlines = {}
    total = 0
    for id_ in states:
        if built := build_outline(polygons[id_]):
            outlines[id_], points = built
            total += points

    path = DATA / "outlines.json"
    write_json(path, outlines, separators=(",", ":"))
    size, packed = path.stat().st_size / 1024, len(gzip.compress(path.read_bytes())) / 1024
    print(f"{path.name}: {len(outlines)} silhouettes, {total} points, {size:.0f} KB ({packed:.0f} KB gzipped)")
    skipped = [id_ for id_ in states if id_ not in outlines]
    print(f"without a silhouette ({len(skipped)}): {' '.join(skipped)}")


if __name__ == "__main__":
    main()
