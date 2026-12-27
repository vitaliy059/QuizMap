import { fetchJson } from './data.js';
import { el } from './dom.js';
import { commonsPageUrl } from './links.js';

const KINDS = { flag: 'Флаг', arms: 'Герб' };

/** @param {import('./data.js').Credit} credit */
const renderCredit = ({ kind, file, author, license }) => el('p', {},
  `${KINDS[kind]}: `,
  el('a', { href: commonsPageUrl(file), target: '_blank', rel: 'noopener' }, file),
  el('small', { className: 'author' }, author ?? ''),
  el('small', {}, license));

async function start() {
  const [{ countries }, credits] = await Promise.all(['countries', 'credits'].map((name) => fetchJson(`data/${name}.json`)));
  // Grouped by country: the name repeated over both of its files would double the length of the list.
  credits.sort((a, b) => b.kind.localeCompare(a.kind)); // the flag first, as in the card
  const rows = countries
    .toSorted((a, b) => a.name.localeCompare(b.name, 'ru'))
    .map(({ id, name }) => ({ name, files: credits.filter((credit) => credit.id === id) }))
    .filter(({ files }) => files.length)
    .map(({ name, files }) => el('li', {}, el('h3', {}, name), ...files.map(renderCredit)));
  document.getElementById('credits').replaceChildren(...rows);
  document.getElementById('credits-status').remove();
}

start().catch((error) => {
  document.getElementById('credits-status').textContent = 'Не удалось загрузить список. Обновите страницу.';
  throw error;
});
