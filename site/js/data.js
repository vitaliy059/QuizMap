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
 *
 * @typedef {{ country: Country, city?: City }} Place something with a card of its own
 * @typedef {{ text: string, source: string, topic?: string }} Fact source is for checking, the card does not show it
 * @typedef {{ name: string, wiki?: string, note?: string }} Sight wiki is the title of the Russian article
 * @typedef {{ country?: Fact[], cities?: Record<string, Fact[]>, sights?: Sight[], citySights?: Record<string, Sight[]> }} Facts
 * @typedef {{ flag?: string, arms?: string }} Media
 */

/** Resolves to null on 404: some files legitimately do not exist. */
async function fetchJson(path) {
  const response = await fetch(path);
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return response.json();
}

/** Country ids have no hyphens, so the two kinds of anchors cannot clash. */
export const cityHash = (city) => `city-${city.id}`;

export async function loadAtlas() {
  const [world, countries, cities, media] = await Promise.all(
    ['world.topo', 'countries', 'cities', 'media'].map((name) => fetchJson(`data/${name}.json`)),
  );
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

/** @returns {Promise<Facts | null>} */
export const loadFacts = (id) => fetchJson(`data/facts/${id}.json`);
