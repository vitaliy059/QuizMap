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
 *
 * @typedef {{ id: string, name: string, country: string, rank: number, capital: boolean }} City
 * @typedef {{ text: string, source: string, topic?: string }} Fact
 * @typedef {{ country?: Fact[], cities?: Record<string, Fact[]> }} Facts
 * @typedef {{ flag?: string, arms?: string }} Media
 */

/** Resolves to null on 404: some files legitimately do not exist. */
async function fetchJson(path) {
  const response = await fetch(path);
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return response.json();
}

export async function loadAtlas() {
  const [world, countries, cities, media] = await Promise.all(
    ['world.topo', 'countries', 'cities', 'media'].map((name) => fetchJson(`data/${name}.json`)),
  );
  return {
    world,
    /** @type {Map<string, Country>} */
    countries: new Map(countries.countries.map((country) => [country.id, country])),
    /** @type {City[]} */
    cities: cities?.cities ?? [],
    /** @type {Record<string, Media>} */
    media: media ?? {},
  };
}

/** @returns {Promise<Facts | null>} */
export const loadFacts = (id) => fetchJson(`data/facts/${id}.json`);
