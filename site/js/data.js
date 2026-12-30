/**
 * @typedef {{ value: number, year: number }} Stat
 *
 * @typedef {object} Country
 * @property {string} id
 * @property {string} name
 * @property {'un' | 'observer' | 'partial' | 'dependency'} kind
 * @property {string} region id from REGIONS of quiz.js
 * @property {string} [sovereign] id of the parent state, only for dependencies
 * @property {string} [capital]
 * @property {{ name: string, code?: string, short?: string }} [currency] short is the name for a quiz question, when the full one gives the country away
 * @property {Stat} [population]
 * @property {Stat} [gdpPerCapita]
 * @property {string} [wikidata]
 * @property {{ name: string, wikidata?: string, audio?: Recording }} [anthem] wikidata only if there is a Russian article
 *
 * @typedef {object} City
 * @property {string} id
 * @property {string} name
 * @property {string} country
 * @property {number} lat
 * @property {number} lon
 * @property {1 | 2 | 3} rank 1 is visible from afar, 3 only up close
 * @property {boolean} capital
 * @property {Stat} [population]
 * @property {string} [wikidata]
 * @property {string} [image] file name on Wikimedia Commons
 *
 * @typedef {{ file: string, url: string, mp3?: string, duration: number }} Recording file is a name on Wikimedia Commons,
 *   url and mp3 are direct addresses of the original and of its MP3 copy, duration is in seconds
 * @typedef {{ country: Country, city?: City, sight?: Sight }} Place something with a card of its own
 * @typedef {{ text: string, topic?: string }} Fact
 * @typedef {{ id: string, name: string, wiki?: string, note?: string, description?: string, images?: string[] }} Sight
 *   id begins with the id of the country, wiki is the title of the Russian article, images are one to three file names on Wikimedia Commons, the main one first
 * @typedef {Sight & { wiki: string, images: string[], city: string, masked?: string }} QuizSight
 *   city is an id, masked is the name for the question when the full one gives the city away
 * @typedef {{ country?: Fact[], cities?: Record<string, Fact[]>, sights?: Sight[], citySights?: Record<string, Sight[]> }} Facts
 * @typedef {{ flag?: string, arms?: string }} Media
 * @typedef {{ width: number, height: number, d: string }} Outline silhouette of a country as one path that fills the box
 * @typedef {{ id: string, kind: 'flag' | 'arms', file: string, url: string, license: string, author?: string }} Credit
 */

/** Resolves to null on 404: some files legitimately do not exist. */
export async function fetchJson(path) {
  const response = await fetch(path);
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return response.json();
}

/** Country ids have no hyphens, so the kinds of anchors cannot clash. */
export const cityHash = (city) => `city-${city.id}`;
export const sightHash = (sight) => `sight-${sight.id}`;

/** @type {Record<string, string>} country id -> name of the regional file with its facts */
let factPacks = {};

export async function loadAtlas() {
  const [world, countries, cities, media, packs] = await Promise.all(
    ['world.topo', 'countries', 'cities', 'media', 'facts/index'].map((name) => fetchJson(`data/${name}.json`)),
  );
  factPacks = packs ?? {};
  /** @type {Map<string, Place>} by URL anchor */
  const places = new Map(countries.countries.map((country) => [country.id, { country }]));
  for (const city of cities?.cities ?? []) places.set(cityHash(city), { city, country: places.get(city.country).country });
  return {
    world,
    places,
    /** @type {Record<string, Media>} */
    media: media ?? {},
  };
}

/** @type {Map<string, Promise<any>>} promises, so that two quick openings share a request */
const requests = new Map();

/** For what is not needed at the start of the page. */
function loadOnce(name) {
  if (!requests.has(name)) {
    const request = fetchJson(`data/${name}.json`);
    requests.set(name, request);
    // A dropped connection must not leave the page without the file until a reload.
    request.catch(() => requests.delete(name));
  }
  return requests.get(name);
}

/**
 * What only the quiz needs. Outlines go by country id; states without a recognisable silhouette are absent.
 * @returns {Promise<{ outlines: Record<string, Outline>, sights: QuizSight[] }>}
 */
export async function loadQuizData() {
  const [outlines, sights] = await Promise.all([loadOnce('outlines'), loadOnce('quiz_sights')]);
  return { outlines, sights };
}

/** @returns {Promise<Facts | null>} */
export async function loadFacts(id) {
  const name = factPacks[id];
  return (name && (await loadOnce(`facts/${name}`))?.[id]) || null;
}

/**
 * Sights live in the packs of facts, so unlike other places they are not known in advance.
 * @param {string} hash
 * @param {Map<string, Place>} places
 * @returns {Promise<Place | undefined>}
 */
export async function findSight(hash, places) {
  const [, countryId] = hash.match(/^sight-([^-]+)-/) ?? [];
  const facts = countryId && await loadFacts(countryId);
  if (!facts) return undefined;
  const groups = [
    [countryId, facts.sights ?? []],
    ...Object.entries(facts.citySights ?? {}).map(([id, sights]) => [cityHash({ id }), sights]),
  ];
  for (const [owner, sights] of groups) {
    const sight = sights.find((other) => sightHash(other) === hash);
    if (sight) return { ...places.get(owner), sight };
  }
  return undefined;
}
