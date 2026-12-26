import { loadAtlas, loadFacts } from './data.js';
import { createMap } from './map.js';
import { createSheet } from './sheet.js';
import { cityCard, countryCard, renderFacts, renderSights } from './card.js';
import { createSearch } from './search.js';

const $ = (id) => document.getElementById(id);

async function start() {
  const { world, places, media } = await loadAtlas();
  let current = ''; // anchor of the open card

  const sheet = createSheet($('sheet'), { header: $('sheet-header'), body: $('card-body'), onClose: close });
  const map = createMap($('map'), world, places, (hash, point) => {
    open(hash);
    map.reveal(point);
  });
  createSearch({ root: $('search'), input: $('search-input'), list: $('search-results') }, places, openAndFly);

  function open(hash) {
    if (hash === current) return;
    current = hash;
    const { country, city } = places.get(hash);
    const { title, subtitle, body } = city ? cityCard(city, country) : countryCard(
      country,
      places.get(country.sovereign)?.country,
      media[country.id] ?? {},
      [...places.values()].filter((place) => place.city && place.country === country).map((place) => place.city),
    );
    $('card-name').textContent = title;
    $('card-name').classList.toggle('long', title.length > 24);
    $('card-subtitle').replaceChildren(...subtitle);
    // Each card has its own slot, so facts that arrive late for a replaced card go nowhere.
    const details = document.createElement('div');
    $('card-body').replaceChildren(...body, details);
    // Wikidata redirects to the Russian article, so the data needs no titles.
    const { wikidata } = city ?? country;
    $('card-wiki').hidden = !wikidata;
    $('card-wiki').href = `https://www.wikidata.org/wiki/Special:GoToLinkedPage/ruwiki/${wikidata}`;
    sheet.open();
    map.select(hash);
    map.setInsets(sheet.insets());
    location.hash = hash;
    showFacts(hash, details);
  }

  function openAndFly(hash) {
    open(hash);
    map.flyTo(hash);
  }

  async function showFacts(hash, details) {
    const { country, city } = places.get(hash);
    const facts = await loadFacts(country.id);
    if (!facts) return;
    details.append(
      ...renderSights(city ? facts.citySights?.[city.id] : facts.sights),
      ...renderFacts(city ? facts.cities?.[city.id] : facts.country),
    );
  }

  function close() {
    current = '';
    sheet.close();
    map.select(null);
    map.setInsets({ left: 0, bottom: 0 });
    location.hash = '';
  }

  /** Shows the flag or the arms large: quizzes ask about their details. */
  function openViewer(event) {
    const image = event.target.closest('.media button')?.firstChild;
    if (!image) return;
    $('viewer-image').replaceChildren(image.cloneNode());
    $('viewer-caption').textContent = image.alt;
    // An entry of its own with the same anchor, so that "back" closes the picture and keeps the card.
    history.pushState({ viewer: true }, '');
    $('viewer').showModal();
  }

  /** Links inside the cards are plain anchors and come through here as well. */
  function followHash() {
    const hash = location.hash.slice(1);
    if (hash === current) return; // the hash was set by open() or close()
    if (places.has(hash)) openAndFly(hash);
    else if (current) close();
  }

  addEventListener('hashchange', followHash);
  addEventListener('resize', () => current && map.setInsets(sheet.insets()));
  $('sheet-close').addEventListener('click', close);
  $('card-body').addEventListener('click', openViewer);
  $('viewer').addEventListener('click', () => $('viewer').close());
  addEventListener('popstate', () => $('viewer').close());
  // Closed by a tap or Escape rather than by "back": its history entry has to go as well.
  $('viewer').addEventListener('close', () => history.state?.viewer && history.back());
  // The viewer closes on Escape by itself, and the card has to stay.
  addEventListener('keydown', (event) => event.key === 'Escape' && current && !$('viewer').open && close());

  $('status').remove();
  followHash();
}

start().catch((error) => {
  $('status').textContent = 'Не удалось загрузить карту. Обновите страницу.';
  throw error;
});
