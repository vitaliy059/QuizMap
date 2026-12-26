"""Build site/data/world.topo.json from Natural Earth 1:50m."""

from topojson import Topology

from common import DATA, natural_earth_features, write_json

# About 40 m per step at the equator. Ten times coarser would distort the Vatican and
# Monaco; the file is small enough without simplification, which would eat microstates.
QUANTIZATION = 1_000_000


def orient_rings(topology: dict) -> None:
    """Make exterior rings clockwise and holes counter-clockwise, as d3-geo expects.

    The library winds rings before cutting arcs, but an enclave shares its whole ring
    with the hole around it and gets it in the hole's direction (Vatican, San Marino):
    d3 would then fill the entire globe except the enclave.
    """
    scale_x, scale_y = topology["transform"]["scale"]

    def arc_points(index: int) -> list[tuple[float, float]]:
        x = y = 0
        points = []
        for dx, dy in topology["arcs"][index if index >= 0 else ~index]:
            x, y = x + dx, y + dy
            points.append((x * scale_x, y * scale_y))
        return points if index >= 0 else points[::-1]

    def is_clockwise(ring: list[int]) -> bool:
        points = [point for arc in ring for point in arc_points(arc)]
        pairs = zip(points, points[1:] + points[:1])
        return sum((x2 - x1) * (y2 + y1) for (x1, y1), (x2, y2) in pairs) > 0

    for geometry in topology["objects"]["countries"]["geometries"]:
        polygons = [geometry["arcs"]] if geometry["type"] == "Polygon" else geometry["arcs"]
        for rings in polygons:
            for position, ring in enumerate(rings):
                if is_clockwise(ring) != (position == 0):
                    rings[position] = [~arc for arc in reversed(ring)]


def unseam_antarctica(topology: dict) -> None:
    """Drop the artificial edge Antarctica follows along 180 degrees and the pole.

    It only makes sense on a flat map. On the sphere it collapses to a point, and d3's
    antimeridian clipping then flips the polygon and paints the whole world instead.
    """
    scale, translate = topology["transform"]["scale"], topology["transform"]["translate"]
    antarctica = next(g for g in topology["objects"]["countries"]["geometries"] if g["id"] == "aq")
    # Antarctica borders nobody, so every ring is a single arc and safe to rewrite.
    for index in {arc if arc >= 0 else ~arc for p in antarctica["arcs"] for ring in p for arc in ring}:
        x = y = 0
        kept = []
        for dx, dy in topology["arcs"][index]:
            x, y = x + dx, y + dy
            lon, lat = x * scale[0] + translate[0], y * scale[1] + translate[1]
            if abs(lon) < 179.9999 and lat > -89.9:
                kept.append([x, y])
        if kept[0] != kept[-1]:
            kept.append(kept[0])
        topology["arcs"][index] = [kept[0]] + [
            [x2 - x1, y2 - y1] for (x1, y1), (x2, y2) in zip(kept, kept[1:])
        ]


def main() -> None:
    features = [
        {"type": "Feature", "id": f["id"], "properties": {}, "geometry": f["geometry"]}
        for f in natural_earth_features()
    ]
    ids = [f["id"] for f in features]
    assert len(ids) == len(set(ids)), "duplicate country ids"

    topology = Topology(
        {"type": "FeatureCollection", "features": features},
        object_name="countries",
        prequantize=QUANTIZATION,
    ).to_dict()
    for geometry, country in zip(topology["objects"]["countries"]["geometries"], ids, strict=True):
        geometry.pop("properties", None)
        geometry["id"] = country
    topology.pop("bbox", None)
    orient_rings(topology)
    unseam_antarctica(topology)

    path = DATA / "world.topo.json"
    write_json(path, topology, separators=(",", ":"))
    print(f"{path.name}: {len(ids)} geometries, {path.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
