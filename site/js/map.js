/* global d3, topojson */

// The map is drawn once in fixed world units and only the group transform changes,
// so neither resizing nor zooming recomputes the geometry.
const WORLD_WIDTH = 1000;
const LAT_RANGE = [-72, 84]; // Mercator blows up towards the poles; cuts most of Antarctica
const MAX_SCALE = 120; // px per world unit: Luxembourg gets ~200 px across
const MAX_FLY_SCALE = 30; // closer than this a small country loses its surroundings
const TAP_TARGET = 24; // px: shapes smaller than this get a marker
const MARKER_RADIUS = 4.5;
const MARKER_REACH = 14; // px: how far from a marker's centre a tap still counts
const MARKER_GAP = 13; // px: closer markers would merge into a blob
const TINTS = 5;

const clamp = (value, min, max) => Math.max(min, Math.min(max, value));

// The source geometry is already cut at the antimeridian, so a flat point-by-point projection is
// enough. d3.geoMercator treats rings as spherical: one wrongly wound ring floods the whole
// map, and borders along parallels turn into arcs.
const mercator = d3.geoMercator().scale(WORLD_WIDTH / (2 * Math.PI)).translate([WORLD_WIDTH / 2, 0]);
const [TOP, BOTTOM] = [LAT_RANGE[1], LAT_RANGE[0]].map((lat) => mercator([0, lat])[1]);
const WORLD_HEIGHT = BOTTOM - TOP;

/** @param {[number, number]} point longitude and latitude */
function project([lon, lat]) {
  const [x, y] = mercator([lon, clamp(lat, ...LAT_RANGE)]);
  return [x, y - TOP];
}

/**
 * @param {SVGSVGElement} element
 * @param {object} world TopoJSON
 * @param {Map<string, import('./data.js').Country>} countries
 * @param {(id: string, point: [number, number]) => void} onSelect
 */
export function createMap(element, world, countries, onSelect) {
  const path = d3.geoPath(d3.geoTransform({
    point(lon, lat) { this.stream.point(...project([lon, lat])); },
  }));

  const geometries = world.objects.countries.geometries;
  const tints = pickTints(topojson.neighbors(geometries));
  const shapes = geometries.map((geometry, index) => {
    const feature = topojson.feature(world, geometry);
    return { id: geometry.id, tint: tints[index], d: path(feature), ...measure(feature, path) };
  });
  const shapeById = new Map(shapes.map((shape) => [shape.id, shape]));

  const svg = d3.select(element);
  const root = svg.append('g');
  const paths = root.append('g').selectAll('path').data(shapes).join('path')
    .attr('class', (shape) => (countries.has(shape.id) ? 'country' : 'country inert'))
    .attr('data-tint', (shape) => shape.tint)
    .attr('d', (shape) => shape.d);
  // Larger countries first: they win the place when markers collide.
  const markers = root.append('g').selectAll('circle')
    .data(shapes.filter((shape) => countries.has(shape.id)).sort((a, b) => b.size - a.size))
    .join('circle')
    .attr('class', 'marker')
    .attr('cx', (shape) => shape.center[0])
    .attr('cy', (shape) => shape.center[1]);
  for (const selection of [paths, markers]) {
    selection.append('title').text((shape) => countries.get(shape.id)?.name ?? '');
  }

  let width = 0;
  let height = 0;
  let insets = { left: 0, bottom: 0 }; // screen area covered by the card
  let selectedId = null;
  let visibleMarkers = [];
  let drawnScale = 0;

  /** Keeps the world inside the part of the screen the card leaves free. */
  function constrain({ k, x, y }) {
    const axis = (offset, size, start, end) => (size <= end - start
      ? (start + end - size) / 2
      : clamp(offset, end - size, start));
    return d3.zoomIdentity
      .translate(
        axis(x, WORLD_WIDTH * k, insets.left, width),
        axis(y, WORLD_HEIGHT * k, 0, height - insets.bottom),
      )
      .scale(k);
  }

  function updateMarkers(k) {
    visibleMarkers = [];
    markers.each(function (shape) {
      const [x, y] = shape.center;
      const visible = shape.size * k < TAP_TARGET && (shape.id === selectedId
        || visibleMarkers.every((other) => Math.hypot(other.center[0] - x, other.center[1] - y) * k > MARKER_GAP));
      if (visible) {
        visibleMarkers.push(shape);
        this.setAttribute('r', MARKER_RADIUS / k);
      }
      this.style.display = visible ? '' : 'none';
    });
  }

  function draw({ transform }) {
    root.attr('transform', transform);
    if (transform.k === drawnScale) return;
    drawnScale = transform.k;
    // Cheaper than vector-effect: non-scaling-stroke, which slows down every repaint.
    root.attr('stroke-width', 0.7 / transform.k);
    updateMarkers(transform.k);
  }

  const zoom = d3.zoom()
    .extent(() => [[0, 0], [width, height]])
    .constrain(constrain)
    .clickDistance(6)
    .on('zoom', draw);

  svg.call(zoom).on('click', (event) => {
    const point = d3.pointer(event, element);
    const [x, y] = d3.zoomTransform(element).invert(point);
    const distance = (shape) => Math.hypot(shape.center[0] - x, shape.center[1] - y) * drawnScale;
    const nearest = d3.least(visibleMarkers, distance);
    const id = nearest && distance(nearest) <= MARKER_REACH ? nearest.id : d3.select(event.target).datum()?.id;
    if (countries.has(id)) onSelect(id, point);
  });

  function moveTo(transform, duration = 600) {
    const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
    svg.transition().duration(still ? 0 : duration).call(zoom.transform, constrain(transform));
  }

  /** Puts a world point into the middle of the free part of the screen. */
  function centerOn([x, y], k) {
    moveTo(d3.zoomIdentity
      .translate((insets.left + width) / 2 - x * k, (height - insets.bottom) / 2 - y * k)
      .scale(k));
  }

  function resize() {
    // The observer also fires right after observe(); redrawing then would cut off the opening flight.
    if (width === element.clientWidth && height === element.clientHeight) return;
    const first = !width;
    const center = first ? project([15, 35]) : d3.zoomTransform(element).invert([width / 2, height / 2]);
    width = element.clientWidth;
    height = element.clientHeight;
    const minScale = width / WORLD_WIDTH;
    zoom.scaleExtent([minScale, MAX_SCALE]);
    // Start with the map filling the screen: the whole world on a phone is an unreadable strip.
    const k = first ? Math.max(minScale, 1.2 * height / WORLD_HEIGHT) : Math.max(minScale, drawnScale);
    svg.call(zoom.transform, constrain(d3.zoomIdentity
      .translate(width / 2 - center[0] * k, height / 2 - center[1] * k)
      .scale(k)));
  }
  resize();
  new ResizeObserver(resize).observe(element);

  return {
    /** @param {string | null} id */
    select(id) {
      selectedId = id;
      paths.classed('selected', (shape) => shape.id === id).filter('.selected').raise();
      markers.classed('selected', (shape) => shape.id === id);
      updateMarkers(drawnScale);
    },

    /** @param {{ left: number, bottom: number }} value */
    setInsets(value) {
      insets = value;
      moveTo(d3.zoomTransform(element), 300);
    },

    flyTo(id) {
      const shape = shapeById.get(id);
      if (!shape) return;
      const [[x0, y0], [x1, y1]] = shape.bounds;
      const fit = 0.75 * Math.min((width - insets.left) / (x1 - x0), (height - insets.bottom) / (y1 - y0));
      centerOn([(x0 + x1) / 2, (y0 + y1) / 2], clamp(fit, width / WORLD_WIDTH, MAX_FLY_SCALE));
    },

    /** Pans only when the tapped point ends up under the card. */
    reveal([x, y]) {
      if (x > insets.left && y < height - insets.bottom) return;
      const transform = d3.zoomTransform(element);
      centerOn(transform.invert([x, y]), transform.k);
    },
  };
}

/**
 * Size and position come from the largest polygon: for archipelagos and countries with
 * overseas parts the overall box says nothing about how easy the shape is to hit.
 */
function measure(feature, path) {
  const { type, coordinates } = feature.geometry;
  const polygons = (type === 'Polygon' ? [coordinates] : coordinates)
    .map((polygon) => ({ type: 'Polygon', coordinates: polygon }));
  const main = d3.greatest(polygons, (polygon) => path.area(polygon));
  const bounds = path.bounds(main);
  const [[x0, y0], [x1, y1]] = bounds;
  return { bounds, center: path.centroid(main), size: Math.max(x1 - x0, y1 - y0) };
}

/** Greedy colouring: neighbours differ, and the choice is spread evenly over the palette. */
function pickTints(neighbors) {
  const tints = [];
  neighbors.forEach((adjacent, index) => {
    const taken = new Set(adjacent.map((other) => tints[other]));
    const options = d3.range(TINTS).map((step) => (index + step) % TINTS);
    tints[index] = options.find((tint) => !taken.has(tint)) ?? options[0];
  });
  return tints;
}
