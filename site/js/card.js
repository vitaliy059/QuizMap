import { cityHash, sightHash } from './data.js';
import { el } from './dom.js';
import { articleUrl, linkedArticleUrl, photoUrl } from './links.js';
import { player } from './player.js';

const KINDS = {
  un: 'Государство — член ООН',
  observer: 'Государство — наблюдатель при ООН',
  partial: 'Частично признанное государство',
  dependency: 'Зависимая территория',
};
const UNITS = [[1e9, '\u00a0млрд'], [1e6, 'М'], [1e3, 'К'], [1, '']];

/** 85М, 5,4М, 612К: a digit after the comma only below ten. */
export function compact(value) {
  // Slightly below the unit already rounds up to it: 999 700 is 1М, not 1000К.
  const [unit, suffix] = UNITS.find(([size]) => value >= size * 0.9995);
  const scaled = value / unit;
  return scaled.toLocaleString('ru-RU', { maximumFractionDigits: scaled < 10 ? 1 : 0 }) + suffix;
}

/** The word and the small icon after it are one link. */
const wikiLink = (href, word) => el(
  'a',
  { className: 'term', href, target: '_blank', rel: 'noopener' },
  el('u', {}, word),
  el('span', { className: 'wiki-icon', ariaHidden: 'true' }, 'W'),
);

/**
 * A picture that opens large on a tap, with its alt as the caption.
 * Not draggable: the browser's own image drag would swallow the click of a slightly moving mouse.
 */
export const picture = (image) => el('button', { type: 'button', className: 'picture' }, el('img', { draggable: false, ...image }));

/**
 * The question of a quiz and the card after it ask for the same sizes, so the photo is loaded once.
 * @param {string} file name on Wikimedia Commons
 */
export const photoSources = (file) => ({
  sizes: '(min-width: 800px) 360px, calc(100vw - 40px)',
  srcset: [500, 960].map((width) => `${photoUrl(file, width)} ${width}w`).join(),
});

/**
 * The same for a file on Wikimedia Commons, across the whole card; one that fails to load disappears.
 * @param {string} file
 * @param {string} alt
 * @param {{ lazy?: boolean, onFail?: () => void }} [options] onFail is called after the photo has disappeared
 */
function photo(file, alt, { lazy = false, onFail } = {}) {
  const button = picture({
    onerror() {
      button.remove();
      onFail?.();
    },
    alt,
    // Not by default: the photo sits at the top of the card and is wanted as soon as the card opens,
    // and a lazy image waits for the browser to notice it on screen, which a just-opened panel can delay.
    loading: lazy ? 'lazy' : 'eager',
    ...photoSources(file),
  });
  button.classList.add('photo');
  button.dataset.file = file; // the viewer builds its own addresses from it
  return button;
}

/**
 * One photo is just a photo; several make a strip that is flipped sideways.
 * @param {string[]} files
 * @param {string} alt
 * @returns {Node}
 */
function photos(files, alt) {
  if (files.length === 1) return photo(files[0], alt);

  // By its scroll position, not a counter: a finger, the buttons and the keyboard focus all move it.
  const position = () => Math.round(strip.scrollLeft / strip.clientWidth) || 0; // no width until the card is on the page
  function update() {
    const count = strip.childElementCount;
    if (count < 2) controls.forEach((node) => node.remove());
    if (!count) gallery.remove();
    dots.replaceChildren(...Array.from({ length: count }, (_, index) => el('i', { className: index === position() ? 'current' : '' })));
  }
  /** Goes round: a button that vanished at the last photo would leave the next click to the photo under it. */
  const step = (shift) => {
    const count = strip.childElementCount;
    strip.scrollTo({ left: ((position() + shift + count) % count) * strip.clientWidth });
  };
  // Out of the Tab order: the photos themselves take the focus and scroll into view with it.
  const arrow = (label, shift, path) => el('button', {
    type: 'button', className: `flip ${shift < 0 ? 'back' : 'forward'}`, ariaLabel: label, tabIndex: -1, onclick: () => step(shift),
    innerHTML: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${path}"/></svg>`,
  });

  const strip = el('div', { className: 'photos', onscroll: update },
    ...files.map((file, index) => photo(file, alt, { lazy: index > 0, onFail: update })));
  const dots = el('div', { className: 'dots', ariaHidden: 'true' });
  const controls = [arrow('Предыдущее фото', -1, 'M15 5l-7 7 7 7'), arrow('Следующее фото', 1, 'M9 5l7 7-7 7'), dots];
  const gallery = el('div', { className: 'gallery' }, strip, ...controls);
  update();
  return gallery;
}

// Not draggable: the browser's own link drag would fight with moving the card by its header.
const placeLink = (hash, name) => el('a', { href: `#${hash}`, draggable: false }, name);

/** @param {[label: string, value: string | Node | undefined, className?: string][]} rows those without a value are left out */
const renderProps = (rows) => el('dl', { className: 'props' }, ...rows
  .filter(([, value]) => value)
  .map(([label, value, className = '']) => el('div', { className }, el('dt', {}, label), el('dd', {}, value))));

/**
 * @typedef {{ title: string, subtitle: (Node | string)[], wiki?: string, body: Node[] }} Card wiki is the address of the article
 *
 * @param {Card} card
 * @returns {Node[]} the name, the line under it and the button of the article
 */
export function renderHeading({ title, subtitle, wiki }) {
  const nodes = [el('div', { className: 'card-title' },
    el('h1', { className: title.length > 24 ? 'long' : '' }, title),
    el('p', {}, ...subtitle))];
  if (wiki) {
    const label = 'Статья в Википедии';
    // Not draggable: see placeLink.
    nodes.push(el('a', { className: 'card-wiki', href: wiki, draggable: false, target: '_blank', rel: 'noopener', ariaLabel: label, title: label },
      el('span', { className: 'wiki-icon' }, 'W')));
  }
  return nodes;
}

/**
 * @param {import('./data.js').City} city
 * @param {import('./data.js').Country} country
 * @returns {Card}
 */
export function cityCard({ name, capital, population, wikidata, image }, country) {
  const body = [];
  if (image) body.push(photo(image, name));
  if (population) body.push(renderProps([['Население', compact(population.value)]]));
  return {
    title: name,
    subtitle: [capital ? 'Столица · ' : 'Город · ', placeLink(country.id, country.name)],
    wiki: wikidata && linkedArticleUrl(wikidata),
    body,
  };
}

/**
 * @param {import('./data.js').Sight} sight
 * @param {import('./data.js').Country} country
 * @param {import('./data.js').City} [city]
 * @returns {Card}
 */
export function sightCard({ name, wiki, note, description = note, images }, country, city) {
  const body = [];
  if (images) body.push(photos(images, name));
  if (description) body.push(el('p', { className: 'description' }, ...renderText(description)));
  return {
    title: name,
    subtitle: [...(city ? [placeLink(cityHash(city), city.name), ' · '] : []), placeLink(country.id, country.name)],
    wiki: wiki && articleUrl(wiki),
    body,
  };
}

/** @param {import('./data.js').Country['anthem']} anthem */
function renderAnthem({ name, wikidata, audio }) {
  const title = wikidata ? wikiLink(linkedArticleUrl(wikidata), name) : name;
  return audio ? player(audio, name, title) : title;
}

/**
 * @param {import('./data.js').Country} country
 * @param {import('./data.js').Country | undefined} sovereign
 * @param {import('./data.js').Media} media
 * @param {import('./data.js').City[]} cities cities of this country
 * @returns {Card}
 */
export function countryCard(country, sovereign, media, cities) {
  const { name, kind, capital, currency, population, gdpPerCapita, anthem, wikidata } = country;
  const body = [];
  const images = [['flag', 'Флаг'], ['arms', 'Герб']].filter(([key]) => media[key]);
  if (images.length) {
    body.push(el('div', { className: 'media' },
      ...images.map(([key, label]) => picture({ className: key, src: media[key], alt: `${label}: ${name}` }))));
  }
  body.push(renderProps([
    ['Столица', capital],
    ['Валюта', currency && (currency.code ? `${currency.name} (${currency.code})` : currency.name)],
    ['Население', population && compact(population.value)],
    ['ВВП на душу', gdpPerCapita && `$${compact(gdpPerCapita.value)}`],
    ['Гимн', anthem && renderAnthem(anthem), 'wide'],
  ]));
  if (cities.length) {
    const sorted = cities.toSorted((a, b) => b.capital - a.capital || a.rank - b.rank || a.name.localeCompare(b.name, 'ru'));
    body.push(
      el('h2', {}, 'Города'),
      el('ul', { className: 'cities' }, ...sorted.map((city) => el('li', {},
        el('a', { href: `#${cityHash(city)}`, className: city.capital ? 'capital' : '' }, city.name)))),
    );
  }
  return {
    title: name,
    subtitle: [sovereign ? `${KINDS[kind]} · ${sovereign.name}` : KINDS[kind]],
    wiki: wikidata && linkedArticleUrl(wikidata),
    body,
  };
}

// [[article]] or [[article|the word as it stands in the sentence]]; as in wikis, an ending right after
// the brackets ([[утконос]]а) belongs to the word, otherwise the icon would split it.
const TERM = /\[\[([^[\]|]*[^[\]|\s][^[\]|]*)(?:\|([^[\]|]*[^[\]|\s][^[\]|]*))?\]\]([а-яё]*)/g;

/** Turns marked terms into Wikipedia links; broken markup stays in the text as it is. */
function renderText(text) {
  const nodes = [];
  let end = 0;
  for (const { 0: markup, 1: article, 2: word = article, 3: ending, index } of text.matchAll(TERM)) {
    nodes.push(text.slice(end, index), wikiLink(articleUrl(article), word + ending));
    end = index + markup.length;
  }
  return [...nodes, text.slice(end)];
}

/** The whole row opens the card of the sight. */
function renderSight(sight) {
  const { id, name, note, images } = sight;
  const content = [el('div', {}, name, ...(note ? [el('small', {}, note)] : []))];
  if (images) {
    content.unshift(el('img', {
      className: 'thumb',
      loading: 'lazy',
      alt: '',
      onerror() { this.remove(); },
      srcset: `${photoUrl(images[0], 120)}, ${photoUrl(images[0], 250)} 2x`,
    }));
  }
  return el('li', {}, id ? el('a', { href: `#${sightHash(sight)}`, draggable: false }, ...content) : el('div', {}, ...content));
}

/**
 * @param {import('./data.js').Sight[]} [sights]
 * @returns {Node[]}
 */
export function renderSights(sights = []) {
  if (!sights.length) return [];
  return [
    el('h2', {}, 'Достопримечательности'),
    el('ul', { className: 'sights' }, ...sights.map(renderSight)),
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
