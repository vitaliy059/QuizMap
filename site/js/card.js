const KINDS = {
  un: 'Государство — член ООН',
  observer: 'Государство — наблюдатель при ООН',
  partial: 'Частично признанное государство',
  dependency: 'Зависимая территория',
};

const number = new Intl.NumberFormat('ru-RU');
const dollars = new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });

/** Creates an element; string children become text nodes, so data never turns into markup. */
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

export function kindLabel(country, countries) {
  const sovereign = countries.get(country.sovereign);
  return sovereign ? `${KINDS[country.kind]} · ${sovereign.name}` : KINDS[country.kind];
}

/**
 * @param {import('./data.js').Country} country
 * @param {import('./data.js').Media} media
 * @param {import('./data.js').City[]} cities cities of this country
 * @returns {Node[]}
 */
export function renderCard(country, media, cities) {
  const { capital, currency, population, gdpPerCapita } = country;
  const stat = ({ value, year }, format) => [`${format.format(value)} `, el('small', {}, `${year} г.`)];
  const rows = [
    ['Столица', capital && [capital]],
    ['Валюта', currency && [currency.code ? `${currency.name} (${currency.code})` : currency.name]],
    ['Население', population && stat(population, number)],
    ['ВВП на душу', gdpPerCapita && stat(gdpPerCapita, dollars)],
  ].filter(([, value]) => value);

  const blocks = [];
  const images = [['flag', 'Флаг'], ['arms', 'Герб']].filter(([key]) => media[key]);
  if (images.length) {
    blocks.push(el('div', { className: 'media' },
      ...images.map(([key, label]) => el('img', { src: media[key], alt: `${label}: ${country.name}` }))));
  }
  blocks.push(el('dl', { className: 'props' },
    ...rows.map(([label, value]) => el('div', {}, el('dt', {}, label), el('dd', {}, ...value)))));
  if (cities.length) {
    const sorted = cities.toSorted((a, b) => a.rank - b.rank || a.name.localeCompare(b.name, 'ru'));
    blocks.push(
      el('h2', {}, 'Города'),
      el('ul', { className: 'cities' }, ...sorted.map((city) => el('li', {}, city.name))),
    );
  }
  return blocks;
}

/**
 * @param {import('./data.js').Fact[]} facts
 * @returns {Node[]}
 */
export function renderFacts(facts) {
  if (!facts.length) return [];
  return [
    el('h2', {}, 'Факты'),
    el('ul', { className: 'facts' }, ...facts.map(({ text, source, topic }) => el('li', {},
      el('p', {}, text),
      el('small', {}, topic ? `${topic} · ` : '', el('a', { href: source }, 'источник'))))),
  ];
}
