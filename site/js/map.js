/* global d3, topojson */

// The map is drawn once in fixed world units and only the group transform changes,
// so neither resizing nor zooming recomputes the geometry.
const WORLD_WIDTH = 1000;
const LAT_RANGE = [-72, 84]; // Mercator blows up towards the poles; cuts most of Antarctica
const MAX_SCALE = 120; // px per world unit: Luxembourg gets ~200 px across
const MAX_FLY_SCALE = 30; // closer than this a small country loses its surroundings
const QUIZ_FLY_SCALE = 4; // the answer to a question is about where the country is, so its neighbours or the nearest coast have to be in view
const TAP_TARGET = 24; // px: shapes smaller than this get a marker
const MARKER_REACH = 14; // px: how far from a marker's centre a tap still counts
const MARKER_GAP = 14; // px: closer markers would merge into a blob
const OUTLINE_WIDTH = [1.5, 3.5]; // px; a small country would drown in the full width
const SEARCH_BAR = 64; // px at the top that a country should not be hidden under, unless setInsets() says otherwise
// Scales are px per world unit. They depend on the zoom and not on the width of the screen, because
// clutter is a matter of how close things are to each other in px, and that is the same everywhere.
const DETAIL_SCALE = 4; // a phone shows a few mid-sized countries: at 3 it is still all of Europe, with 55 labels at once
const OVERVIEW_SCALE = 1.5; // just above the opening view of a phone (1.28): markers start growing here
const CITY_SCALES = { 1: 0, 2: DETAIL_SCALE, 3: 6 }; // from which a city of this rank is visible
const MARKER_SIZE = 8; // px
const markerSize = d3.scaleLinear([OVERVIEW_SCALE, DETAIL_SCALE], [3.5, MARKER_SIZE]).clamp(true);
const CITY_FLY_SCALE = 14; // close enough for every rank, with some surroundings left
const CITY_REACH = [12, 22]; // px, see pick()
const LABEL_OFFSET = 8; // px from the centre of the marker
const LABEL_HEIGHT = 14;
const RELAYOUT_STEP = 1.1; // zoom ratio after which labels are placed again in the middle of a gesture
const TINTS = 5;
// In world units, see silhouette().
const ISLAND_REACH = 6; // about 240 km at the equator: enough for Bornholm and between the islands of Cabo Verde
const ISLAND_REACH_RATIO = 2; // to the square root of the area: takes in both halves of Malaysia, but not Svalbard
const MIN_OUTLINE_POINTS = 25; // with fewer the shape is a crude polygon that nobody could recognise
const MIN_OUTLINE_FILL = 0.01; // share of the frame that is land: with less there are only specks to see (the Marshall Islands)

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
 * @param {Map<string, import('./data.js').Place>} places
 * @param {(hash: string, point: [number, number]) => void} onSelect
 */
export function createMap(element, world, places, onSelect) {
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
    .attr('class', (shape) => (places.has(shape.id) ? 'country' : 'country inert'))
    .attr('data-tint', (shape) => shape.tint)
    .attr('d', (shape) => shape.d);
  // Outlines are paths of their own above all countries, or the neighbours' borders would cut into them.
  const outlines = root.append('g');
  // Larger countries first: they win the place when markers collide.
  const markers = root.append('g').selectAll('rect')
    .data(shapes.filter((shape) => places.has(shape.id)).sort((a, b) => b.size - a.size))
    .join('rect')
    .attr('class', 'marker')
    .attr('data-tint', (shape) => shape.tint)
    .attr('x', -MARKER_SIZE / 2).attr('y', -MARKER_SIZE / 2)
    .attr('width', MARKER_SIZE).attr('height', MARKER_SIZE).attr('rx', 2);
  const titles = [paths, markers].map((selection) => selection.append('title'));
  function showNames(shown) {
    for (const title of titles) title.text((shape) => (shown && places.get(shape.id)?.country.name) || '');
  }
  showNames(true);

  // Most important first: this is the order in which cities claim room for their labels.
  const dots = Array.from(places)
    .filter(([, { city }]) => city)
    .map(([hash, { city }]) => ({ hash, city, center: project([city.lon, city.lat]), shown: true, labelled: true }))
    .sort((a, b) => a.city.rank - b.city.rank
      || b.city.capital - a.city.capital
      || (b.city.population?.value ?? 0) - (a.city.population?.value ?? 0));
  const cities = root.append('g').selectAll('g').data(dots.toReversed()).join('g')
    .attr('class', ({ city }) => (city.capital ? 'city capital' : 'city'))
    .each(function (dot) { dot.node = this; });
  cities.append('circle').attr('r', ({ city }) => (city.capital ? 2.7 : 2) + (city.rank === 1 ? 0.5 : 0));
  cities.append('text').attr('x', LABEL_OFFSET).attr('dy', '.35em').text(({ city }) => city.name)
    .each(function (dot) { dot.labelWidth = this.getComputedTextLength(); });
  cities.append('title').text(({ city }) => city.name);
  const ring = d3.create('svg:circle').attr('class', 'ring').attr('r', 6);

  let width = 0;
  let height = 0;
  let insets = { left: 0, bottom: 0, top: SEARCH_BAR }; // screen area covered by the card and the bar at the top
  let selected = null;
  let quiz = false;
  let marks = {};
  let highlights = {}; // id of a country → class of its outline: the selected one and the marked ones
  let visibleMarkers = [];
  let drawnScale = 0;
  let labelScale = 0; // the scale the labels were last placed for

  /**
   * Keeps the world inside the part of the screen the card leaves free. The search field may lie over
   * the top of the map, but the panel of a quiz takes the whole width and would hide northern countries.
   */
  function constrain({ k, x, y }) {
    const axis = (offset, size, start, end) => (size <= end - start
      ? (start + end - size) / 2
      : clamp(offset, end - size, start));
    return d3.zoomIdentity
      .translate(
        axis(x, WORLD_WIDTH * k, insets.left, width),
        axis(y, WORLD_HEIGHT * k, quiz ? insets.top : 0, height - insets.bottom),
      )
      .scale(k);
  }

  /** Undoes the zoom of the map for a marker, so that it stays the same on the screen. */
  function keepSize(node, { center }, k) {
    node.setAttribute('transform', `translate(${center}) scale(${1 / k})`);
  }

  function updateMarkers(k) {
    const shrink = markerSize(k) / MARKER_SIZE; // takes the stroke along, so a tiny square is not all outline
    visibleMarkers = [];
    markers.each(function (shape) {
      const [x, y] = shape.center;
      const visible = shape.size * k < TAP_TARGET && (shape.id in highlights
        || visibleMarkers.every((other) => Math.hypot(other.center[0] - x, other.center[1] - y) * k > MARKER_GAP));
      if (visible) {
        visibleMarkers.push(shape);
        keepSize(this, shape, shape.id in highlights ? k : k / shrink);
      }
      this.style.display = visible ? '' : 'none';
    });
  }

  /**
   * Decides which cities and labels are visible. Works on the whole world rather than on the
   * screen, so the result depends on the scale alone and panning costs nothing.
   */
  function placeCities(k) {
    labelScale = k;
    const taken = [];
    const isFree = ([x0, y0, x1, y1]) => taken.every((box) => x1 < box[0] || x0 > box[2] || y1 < box[1] || y0 > box[3]);
    // The cities of the selected country count as selected: a large one fits the screen only at
    // a scale where the general rule would leave nothing but its capital.
    const isSelected = ({ hash, city }) => hash === selected || city.country === selected;
    for (const dot of d3.sort(dots, (dot) => !isSelected(dot))) {
      // In a quiz their names would give the answer away.
      const shown = !quiz && (k >= CITY_SCALES[dot.city.rank] || isSelected(dot));
      let labelled = false;
      if (shown) {
        const [x, y] = dot.center.map((value) => value * k);
        // What is selected keeps its name at any scale, or zooming out would leave a nameless ring.
        const wanted = k >= DETAIL_SCALE || isSelected(dot);
        const label = [x + LABEL_OFFSET, y - LABEL_HEIGHT / 2, x + LABEL_OFFSET + dot.labelWidth, y + LABEL_HEIGHT / 2];
        labelled = wanted && isFree(label);
        if (labelled) taken.push(label);
        taken.push([x - 3, y - 3, x + 3, y + 3]);
      }
      if (shown !== dot.shown) dot.node.style.display = shown ? '' : 'none';
      if (labelled !== dot.labelled) dot.node.classList.toggle('unlabelled', !labelled);
      Object.assign(dot, { shown, labelled });
    }
    scaleCities(k);
  }

  function scaleCities(k) {
    for (const dot of dots) if (dot.shown) keepSize(dot.node, dot, k);
  }

  function scaleOutlines(k) {
    outlines.selectAll('path').attr('stroke-width', ({ size }) => clamp(size * k / 10, ...OUTLINE_WIDTH) / k);
  }

  /** Brings the map in line with what is selected and marked. */
  function refresh() {
    highlights = { ...(selected && { [selected]: 'selected' }), ...marks };
    for (const selection of [paths, markers]) {
      for (const name of ['selected', 'right', 'wrong']) selection.classed(name, ({ id }) => highlights[id] === name);
    }
    outlines.selectAll('path').data(shapes.filter(({ id }) => id in highlights)).join('path')
      .attr('class', ({ id }) => `outline ${highlights[id]}`)
      .attr('d', ({ d }) => d);
    scaleOutlines(drawnScale);
    ring.remove();
    cities.filter((dot) => dot.hash === selected).raise().append(() => ring.node());
    updateMarkers(drawnScale);
    placeCities(drawnScale);
  }

  function draw({ transform }) {
    root.attr('transform', transform);
    if (transform.k === drawnScale) return;
    drawnScale = transform.k;
    // Cheaper than vector-effect: non-scaling-stroke, which slows down every repaint.
    root.attr('stroke-width', 0.7 / transform.k);
    scaleOutlines(transform.k);
    updateMarkers(transform.k);
    if (Math.max(drawnScale / labelScale, labelScale / drawnScale) > RELAYOUT_STEP) placeCities(drawnScale);
    else scaleCities(drawnScale);
  }

  const zoom = d3.zoom()
    .extent(() => [[0, 0], [width, height]])
    .constrain(constrain)
    .clickDistance(6)
    .on('zoom', draw)
    .on('end', () => labelScale !== drawnScale && placeCities(drawnScale));

  /** @returns {string | undefined} anchor of what was tapped */
  function pick(target, point) {
    const datum = d3.select(target).datum();
    const [x, y] = d3.zoomTransform(element).invert(point);
    const distance = ({ center }) => Math.hypot(center[0] - x, center[1] - y) * drawnScale;
    // A capital that sits on the marker of its own country leaves the tap to the country:
    // the city still has its label and its place in the country card.
    const isCovered = (dot) => visibleMarkers.some(({ id, center }) => id === dot.city.country
      && Math.hypot(center[0] - dot.center[0], center[1] - dot.center[1]) * drawnScale < MARKER_REACH);
    // In a small country a finger-sized city would leave no room to tap the country itself,
    // and a long label would lose its far end to the cities around it.
    const reach = datum ? clamp((datum.size ?? 0) * drawnScale / 5, ...CITY_REACH) : CITY_REACH[1];
    const nearest = d3.least([
      ...visibleMarkers.filter((shape) => distance(shape) <= MARKER_REACH),
      ...dots.filter((dot) => dot.shown && distance(dot) <= reach && !isCovered(dot)),
    ], distance);
    const hit = nearest ?? datum;
    return hit?.hash ?? hit?.id;
  }

  svg.call(zoom).on('click', (event) => {
    const point = d3.pointer(event, element);
    const hash = pick(event.target, point);
    if (places.has(hash)) onSelect(hash, point);
  });

  function moveTo(transform, duration = 600) {
    const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
    svg.transition().duration(still ? 0 : duration).call(zoom.transform, constrain(transform));
  }

  /** Puts a world point into the middle of the free part of the screen. */
  function centerOn([x, y], k) {
    moveTo(d3.zoomIdentity
      .translate((insets.left + width) / 2 - x * k, (insets.top + height - insets.bottom) / 2 - y * k)
      .scale(k));
  }

  function flyTo(hash) {
    const dot = dots.find((other) => other.hash === hash);
    if (dot) {
      centerOn(dot.center, Math.max(drawnScale, CITY_FLY_SCALE));
      return;
    }
    const shape = shapeById.get(hash);
    if (!shape) return;
    const [[x0, y0], [x1, y1]] = shape.bounds;
    const fit = 0.75 * Math.min((width - insets.left) / (x1 - x0), (height - insets.bottom - insets.top) / (y1 - y0));
    centerOn([(x0 + x1) / 2, (y0 + y1) / 2], clamp(fit, width / WORLD_WIDTH, quiz ? QUIZ_FLY_SCALE : MAX_FLY_SCALE));
  }

  function resize() {
    // The observer also fires right after observe(); redrawing then would cut off the opening flight.
    if (width === element.clientWidth && height === element.clientHeight) return;
    const first = !width;
    const turned = width !== element.clientWidth; // the height alone changes with the address bar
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
    if (turned && selected) flyTo(selected);
  }
  resize();
  new ResizeObserver(resize).observe(element);

  return {
    /** @param {string | null} hash */
    select(hash) {
      selected = hash;
      refresh();
    },

    /** Hides everything that names a country or a place, so that the map can be asked about. */
    setQuiz(/** @type {boolean} */ on) {
      quiz = on;
      marks = {};
      if (on) selected = null;
      showNames(!on);
      refresh();
    },

    /** @param {Record<string, 'right' | 'wrong'>} value the countries to highlight, instead of the previous ones */
    mark(value) {
      marks = value;
      refresh();
    },

    /** Whether a country can be recognised by its silhouette. */
    hasOutline(/** @type {string} */ id) {
      const geometry = silhouette(shapeById.get(id));
      const points = d3.sum(geometry.coordinates.flat(), (ring) => ring.length - 1);
      const [[x0, y0], [x1, y1]] = path.bounds(geometry);
      return points >= MIN_OUTLINE_POINTS && path.area(geometry) >= MIN_OUTLINE_FILL * (x1 - x0) * (y1 - y0);
    },

    /**
     * Silhouette of a country in world units, without its far-away parts.
     * @param {string} id
     * @returns {{ d: string, bounds: [[number, number], [number, number]] }}
     */
    shapeOf(id) {
      const geometry = silhouette(shapeById.get(id));
      return { d: path(geometry), bounds: path.bounds(geometry) };
    },

    /** @param {{ left: number, bottom: number, top?: number }} value */
    setInsets({ left, bottom, top = SEARCH_BAR }) {
      // Moving anyway would cut off a flight that is under way.
      if (left === insets.left && bottom === insets.bottom && top === insets.top) return;
      insets = { left, bottom, top };
      moveTo(d3.zoomTransform(element), 300);
    },

    flyTo,

    /** What the map shows now, to come back to with moveTo(). */
    view: () => d3.zoomTransform(element),

    moveTo,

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
 * Bounds, which the map flies to, also take in the islands nearby but not the far ones:
 * Tierra del Fuego belongs in the picture of Chile, French Guiana would ruin that of France.
 */
function measure(feature, path) {
  const { type, coordinates } = feature.geometry;
  const polygons = (type === 'Polygon' ? [coordinates] : coordinates)
    .map((polygon) => ({ type: 'Polygon', coordinates: polygon }))
    .map((polygon) => ({ ...polygon, area: path.area(polygon), box: path.bounds(polygon) }))
    .sort((a, b) => b.area - a.area);
  const [main] = polygons;
  const [[x0, y0], [x1, y1]] = main.box;
  const size = Math.max(x1 - x0, y1 - y0);
  const nearby = polygons.map(({ box }) => box).filter((box) => gap(box, main.box) < size / 2);
  const bounds = [
    [d3.min(nearby, (box) => box[0][0]), d3.min(nearby, (box) => box[0][1])],
    [d3.max(nearby, (box) => box[1][0]), d3.max(nearby, (box) => box[1][1])],
  ];
  return { polygons, bounds, center: path.centroid(main), size };
}

/** Distance between two boxes. */
function gap([[ax0, ay0], [ax1, ay1]], [[bx0, by0], [bx1, by1]]) {
  return Math.hypot(Math.max(0, ax0 - bx1, bx0 - ax1), Math.max(0, ay0 - by1, by0 - ay1));
}

/**
 * The polygons that make up a country as people picture it: grows from the largest one from neighbour
 * to neighbour, and the smaller an island is, the closer it has to be. Otherwise a few distant specks
 * (the Canaries, Juan Fernández) would shrink the country itself. The bounds from measure() do not fit
 * here: they leave out half of an archipelago, whose largest island is small.
 */
function silhouette({ polygons: [main, ...others] }) {
  const parts = [main];
  let rest = others;
  for (const part of parts) { // goes on over the parts added on the way
    const isNear = ({ area, box }) => gap(box, part.box) <= Math.max(ISLAND_REACH, ISLAND_REACH_RATIO * Math.sqrt(area));
    parts.push(...rest.filter(isNear));
    rest = rest.filter((polygon) => !isNear(polygon));
  }
  return { type: 'MultiPolygon', coordinates: parts.map(({ coordinates }) => coordinates) };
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
