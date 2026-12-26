import { cityHash } from './data.js';

const KINDS = {
  un: 'Государство — член ООН',
  observer: 'Государство — наблюдатель при ООН',
  partial: 'Частично признанное государство',
  dependency: 'Зависимая территория',
};
const UNITS = [[1e9, '\u00a0млрд'], [1e6, 'М'], [1e3, 'К'], [1, '']];

/** 85М, 5,4М, 612К: a digit after the comma only below ten. */
function compact(value) {
  // Slightly below the unit already rounds up to it: 999 700 is 1М, not 1000К.
  const [unit, suffix] = UNITS.find(([size]) => value >= size * 0.9995);
  const scaled = value / unit;
  return scaled.toLocaleString('ru-RU', { maximumFractionDigits: scaled < 10 ? 1 : 0 }) + suffix;
}

/** Creates an element; string children become text nodes, so data never turns into markup. */
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

/** @param {[string, string | undefined][]} rows those without a value are left out */
const renderProps = (rows) => el('dl', { className: 'props' }, ...rows
  .filter(([, value]) => value)
  .map(([label, value]) => el('div', {}, el('dt', {}, label), el('dd', {}, value))));

/**
 * @typedef {{ title: string, subtitle: (Node | string)[], body: Node[] }} Card
 *
 * @param {import('./data.js').City} city
 * @param {import('./data.js').Country} country
 * @returns {Card}
 */
export function cityCard({ name, capital, population }, country) {
  return {
    title: name,
    // Not draggable: the browser's own link drag would fight with moving the card by its header.
    subtitle: [capital ? 'Столица · ' : 'Город · ', el('a', { href: `#${country.id}`, draggable: false }, country.name)],
    body: population ? [renderProps([['Население', compact(population.value)]])] : [],
  };
}

/**
 * @param {import('./data.js').Country} country
 * @param {import('./data.js').Country | undefined} sovereign
 * @param {import('./data.js').Media} media
 * @param {import('./data.js').City[]} cities cities of this country
 * @returns {Card}
 */
export function countryCard(country, sovereign, media, cities) {
  const { name, kind, capital, currency, population, gdpPerCapita } = country;
  const body = [];
  const images = [['flag', 'Флаг'], ['arms', 'Герб']].filter(([key]) => media[key]);
  if (images.length) {
    body.push(el('div', { className: 'media' },
      // Not draggable: the browser's own image drag would swallow the click of a slightly moving mouse.
      ...images.map(([key, label]) => el('button', { type: 'button' },
        el('img', { className: key, src: media[key], alt: `${label}: ${name}`, draggable: false })))));
  }
  body.push(renderProps([
    ['Столица', capital],
    ['Валюта', currency && (currency.code ? `${currency.name} (${currency.code})` : currency.name)],
    ['Население', population && compact(population.value)],
    ['ВВП на душу', gdpPerCapita && `$${compact(gdpPerCapita.value)}`],
  ]));
  if (cities.length) {
    const sorted = cities.toSorted((a, b) => b.capital - a.capital || a.rank - b.rank || a.name.localeCompare(b.name, 'ru'));
    body.push(
      el('h2', {}, 'Города'),
      el('ul', { className: 'cities' }, ...sorted.map((city) => el('li', {},
        el('a', { href: `#${cityHash(city)}`, className: city.capital ? 'capital' : '' }, city.name)))),
    );
  }
  return { title: name, subtitle: [sovereign ? `${KINDS[kind]} · ${sovereign.name}` : KINDS[kind]], body };
}

// [[article]] or [[article|the word as it stands in the sentence]]; as in wikis, an ending right after
// the brackets ([[утконос]]а) belongs to the word, otherwise the icon would split it.
const TERM = /\[\[([^[\]|]*[^[\]|\s][^[\]|]*)(?:\|([^[\]|]*[^[\]|\s][^[\]|]*))?\]\]([а-яё]*)/g;

/** The word and the small icon after it are one link. */
const wikiLink = (article, word) => el(
  'a',
  {
    className: 'term',
    href: `https://ru.wikipedia.org/wiki/${encodeURIComponent(article.trim().replaceAll(' ', '_'))}`,
    target: '_blank',
    rel: 'noopener',
  },
  el('u', {}, word),
  el('span', { className: 'wiki-icon', ariaHidden: 'true' }, 'W'),
);

/** Turns marked terms into Wikipedia links; broken markup stays in the text as it is. */
function renderText(text) {
  const nodes = [];
  let end = 0;
  for (const { 0: markup, 1: article, 2: word = article, 3: ending, index } of text.matchAll(TERM)) {
    nodes.push(text.slice(end, index), wikiLink(article, word + ending));
    end = index + markup.length;
  }
  return [...nodes, text.slice(end)];
}

/**
 * @param {import('./data.js').Sight[]} [sights]
 * @returns {Node[]}
 */
export function renderSights(sights = []) {
  if (!sights.length) return [];
  return [
    el('h2', {}, 'Достопримечательности'),
    el('ul', { className: 'sights' }, ...sights.map(({ name, wiki, note }) => el('li', {},
      wiki ? wikiLink(wiki, name) : name,
      ...(note ? [el('small', {}, note)] : [])))),
  ];
}

const TOPICS = ['история', 'география', 'политика', 'символы', 'люди', 'культура', 'наука', 'экономика', 'природа', 'спорт'];

/**
 * Grouped by topic in the order of TOPICS, an unknown topic goes last; facts of cities have no topic.
 * @param {import('./data.js').Fact[]} [facts]
 * @returns {Node[]}
 */
export function renderFacts(facts = []) {
  if (!facts.length) return [];
  // Not Map.groupBy: phones a few years old do not have it.
  const groups = new Map(TOPICS.map((topic) => [topic, []]));
  for (const fact of facts) {
    if (!groups.has(fact.topic)) groups.set(fact.topic, []);
    groups.get(fact.topic).push(fact);
  }
  return [
    el('h2', {}, 'Факты'),
    ...[...groups].filter(([, group]) => group.length).flatMap(([topic, group]) => [
      ...(topic ? [el('h3', {}, topic)] : []),
      el('ul', { className: 'facts' }, ...group.map(({ text }) => el('li', {}, ...renderText(text)))),
    ]),
  ];
}
