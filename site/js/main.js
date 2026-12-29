import { cityHash, findSight, loadAtlas, loadFacts } from './data.js';
import { el } from './dom.js';
import { createMap } from './map.js';
import { createSheet } from './sheet.js';
import { cityCard, countryCard, renderFacts, renderSights, sightCard } from './card.js';
import { createSearch } from './search.js';
import { createQuizUi } from './quiz-ui.js';
import { commonsPageUrl, photoUrl } from './links.js';

const QUIZ = 'quiz'; // anchor of the quiz
const $ = (id) => document.getElementById(id);

async function start() {
  const { world, places, media } = await loadAtlas();
  let current = ''; // anchor of what is open: a card or the quiz

  const sheet = createSheet($('sheet'), { header: $('sheet-header'), body: $('card-body'), onClose: close });
  const map = createMap($('map'), world, places, (hash, point) => {
    if (current === QUIZ) {
      quiz.reply(hash);
      return;
    }
    open(hash);
    map.reveal(point);
  });
  const countries = [...places.values()].filter(({ city }) => !city).map(({ country }) => country);
  const quiz = createQuizUi($('quiz'), { countries, media, map, onClose: close });
  createSearch({ root: $('search'), input: $('search-input'), list: $('search-results') }, places, openAndFly);

  /** @param {import('./data.js').Place} place */
  function renderCard({ country, city, sight }) {
    if (sight) return sightCard(sight, country, city);
    if (city) return cityCard(city, country);
    return countryCard(
      country,
      places.get(country.sovereign)?.country,
      media[country.id] ?? {},
      [...places.values()].filter((place) => place.city && place.country === country).map((place) => place.city),
    );
  }

  /** What the map shows for a place: a sight has no coordinates of its own. */
  const mapHash = ({ country, city }) => (city ? cityHash(city) : country.id);

  /** An audio element goes on playing after it has left the page. */
  const stopSound = () => $('card-body').querySelector('audio')?.pause();

  function open(hash, place = places.get(hash)) {
    if (hash === current) return;
    if (current === QUIZ) quiz.close();
    current = hash;
    stopSound();
    const { title, subtitle, wiki, body } = renderCard(place);
    $('card-name').textContent = title;
    $('card-name').classList.toggle('long', title.length > 24);
    $('card-subtitle').replaceChildren(...subtitle);
    // Each card has its own slot, so facts that arrive late for a replaced card go nowhere.
    const details = document.createElement('div');
    $('card-body').replaceChildren(...body, details);
    $('card-wiki').hidden = !wiki;
    $('card-wiki').href = wiki ?? '';
    sheet.open();
    map.select(mapHash(place));
    map.setInsets(sheet.insets());
    location.hash = hash;
    if (!place.sight) showFacts(place, details);
  }

  function openAndFly(hash, place = places.get(hash)) {
    open(hash, place);
    map.flyTo(mapHash(place));
  }

  async function showFacts({ country, city }, details) {
    const facts = await loadFacts(country.id);
    if (!facts) return;
    details.append(
      ...renderSights(city ? facts.citySights?.[city.id] : facts.sights),
      ...renderFacts(city ? facts.cities?.[city.id] : facts.country),
    );
  }

  function closeCard() {
    stopSound();
    sheet.close();
    map.select(null);
    map.setInsets({ left: 0, bottom: 0 });
  }

  function openQuiz() {
    closeCard();
    current = QUIZ;
    quiz.open();
    location.hash = QUIZ;
  }

  function close() {
    if (current === QUIZ) quiz.close();
    else closeCard();
    current = '';
    location.hash = '';
  }

  /** Shows a picture large: quizzes ask about the details of flags and arms, photos are cropped in the card. */
  function openViewer(event) {
    const button = event.target.closest('.picture');
    if (!button) return;
    const { className, src, alt } = button.firstChild;
    const { file } = button.dataset; // only photos from Wikimedia Commons have it
    $('viewer-image').replaceChildren(el('img', { className, src: file ? photoUrl(file, 1280) : src, alt: '' }));
    $('viewer-caption').textContent = alt;
    $('viewer-source').hidden = !file;
    if (file) $('viewer-source').href = commonsPageUrl(file);
    // An entry of its own with the same anchor, so that "back" closes the picture and keeps what is under it.
    history.pushState({ viewer: true }, '');
    $('viewer').showModal();
  }

  /** Links inside the cards are plain anchors and come through here as well. */
  async function followHash() {
    const hash = location.hash.slice(1);
    if (hash === current) return; // the hash was set by open(), openQuiz() or close()
    if (hash === QUIZ) {
      openQuiz();
      return;
    }
    const place = places.get(hash) ?? await findSight(hash, places);
    if (location.hash.slice(1) !== hash) return; // something else was opened while the sight was loading
    if (place) openAndFly(hash, place);
    else if (current) close();
  }

  addEventListener('hashchange', followHash);
  addEventListener('resize', () => current && current !== QUIZ && map.setInsets(sheet.insets()));
  $('sheet-close').addEventListener('click', close);
  $('quiz-open').addEventListener('click', openQuiz);
  for (const id of ['card-body', 'quiz']) $(id).addEventListener('click', openViewer);
  $('viewer').addEventListener('click', (event) => event.target !== $('viewer-source') && $('viewer').close());
  addEventListener('popstate', () => $('viewer').close());
  // Closed by a tap or Escape rather than by "back": its history entry has to go as well.
  $('viewer').addEventListener('close', () => history.state?.viewer && history.back());
  // The viewer closes on Escape by itself, and what is under it has to stay.
  addEventListener('keydown', (event) => event.key === 'Escape' && current && !$('viewer').open && close());

  $('status').remove();
  followHash();
}

start().catch((error) => {
  $('status').textContent = 'Не удалось загрузить карту. Обновите страницу.';
  throw error;
});
