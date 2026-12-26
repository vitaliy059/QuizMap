/**
 * @typedef {{ value: number, year: number }} Stat
 *
 * @typedef {object} Country
 * @property {string} id
 * @property {string} name
 * @property {'un' | 'observer' | 'partial' | 'dependency'} kind
 * @property {string} [sovereign] id of the parent state, only for dependencies
 * @property {string} [capital]
 * @property {{ name: string, code?: string }} [currency]
 * @property {Stat} [population]
 * @property {Stat} [gdpPerCapita]
 * @property {string} [wikidata]
 * @property {{ name: string, wikidata?: string }} [anthem] wikidata only if there is a Russian article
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
 * @typedef {{ country: Country, city?: City }} Place something with a card of its own
 * @typedef {{ text: string, topic?: string }} Fact
 * @typedef {{ name: string, wiki?: string, note?: string, image?: string }} Sight wiki is the title of the Russian article,
 *   image is a file name on Wikimedia Commons
 * @typedef {{ country?: Fact[], cities?: Record<string, Fact[]>, sights?: Sight[], citySights?: Record<string, Sight[]> }} Facts
 * @typedef {{ flag?: string, arms?: string }} Media
 * @typedef {{ id: string, kind: 'flag' | 'arms', file: string, url: string, license: string, author?: string }} Credit
 */

/** Resolves to null on 404: some files legitimately do not exist. */
export async function fetchJson(path) {
  const response = await fetch(path);
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return response.json();
}

/** Country ids have no hyphens, so the two kinds of anchors cannot clash. */
export const cityHash = (city) => `city-${city.id}`;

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

/** @type {Map<string, Promise<Record<string, Facts> | null>>} promises, so that two quick openings share a request */
const packRequests = new Map();

function loadPack(name) {
  if (!packRequests.has(name)) {
    const request = fetchJson(`data/facts/${name}.json`);
    packRequests.set(name, request);
    // A dropped connection must not leave the whole region without facts until a reload.
    request.catch(() => packRequests.delete(name));
  }
  return packRequests.get(name);
}

/** @returns {Promise<Facts | null>} */
export async function loadFacts(id) {
  const name = factPacks[id];
  return (name && (await loadPack(name))?.[id]) || null;
}
