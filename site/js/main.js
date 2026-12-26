import { loadAtlas, loadFacts } from './data.js';
import { createMap } from './map.js';
import { createSheet, isWide } from './sheet.js';
import { kindLabel, renderCard, renderFacts } from './card.js';
import { createSearch } from './search.js';

const $ = (id) => document.getElementById(id);

async function start() {
  const { world, countries, cities, media } = await loadAtlas();
  let currentId = null;

  const sheet = createSheet($('sheet'), { header: $('sheet-header'), body: $('card-body'), onClose: close });
  const map = createMap($('map'), world, countries, (id, point) => {
    open(id);
    map.reveal(point);
  });
  createSearch(
    { root: $('search'), input: $('search-input'), list: $('search-results') },
    countries.values(),
    (id) => {
      open(id);
      map.flyTo(id);
    },
  );

  function open(id) {
    if (id === currentId) return;
    currentId = id;
    const country = countries.get(id);
    $('card-name').textContent = country.name;
    $('card-kind').textContent = kindLabel(country, countries);
    $('card-body').replaceChildren(
      ...renderCard(country, media[id] ?? {}, cities.filter((city) => city.country === id)),
    );
    sheet.open();
    map.select(id);
    map.setInsets(sheet.insets());
    location.hash = id;
    showFacts(id);
  }

  async function showFacts(id) {
    const facts = await loadFacts(id);
    // Another country may have been opened while the file was loading.
    if (facts?.country && id === currentId) $('card-body').append(...renderFacts(facts.country));
  }

  function close() {
    currentId = null;
    sheet.close();
    map.select(null);
    map.setInsets({ left: 0, bottom: 0 });
    location.hash = '';
  }

  function followHash() {
    const id = location.hash.slice(1);
    if (id === (currentId ?? '')) return; // the hash was set by open() or close()
    if (countries.has(id)) {
      open(id);
      map.flyTo(id);
    } else if (currentId) {
      close();
    }
  }

  addEventListener('hashchange', followHash);
  isWide.addEventListener('change', () => currentId && map.setInsets(sheet.insets()));
  $('sheet-close').addEventListener('click', close);
  addEventListener('keydown', (event) => event.key === 'Escape' && currentId && close());

  $('status').remove();
  followHash();
}

start().catch((error) => {
  $('status').textContent = 'Не удалось загрузить карту. Обновите страницу.';
  throw error;
});
