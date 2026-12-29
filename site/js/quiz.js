/**
 * @typedef {import('./data.js').Country} Country
 * @typedef {import('./data.js').Media} Media
 * @typedef {{ mode: string, regions: string[] }} Settings
 * @typedef {{ kind: string, country: Country, options?: Country[] }} Question
 *   options are shuffled and include the right one; only for kinds answered by choice
 * @typedef {object} Quiz
 * @property {() => Question | null} next null when the deck is finished
 * @property {(countryId: string) => boolean} answer only the first answer to a question counts
 * @property {{ right: number, total: number }} score live object
 * @property {number} size questions in the deck at the start
 */

/** @type {{ id: string, name: string }[]} */
export const REGIONS = [
  { id: 'europe', name: 'Европа' },
  { id: 'asia', name: 'Азия и Океания' },
  { id: 'africa', name: 'Африка' },
  { id: 'america', name: 'Америка' },
  { id: 'islands', name: 'Небольшие острова' },
];

/** @type {{ id: string, name: string, answer: 'map' | 'choice' }[]} */
export const KINDS = [
  { id: 'flag', name: 'Флаг', answer: 'map' },
  { id: 'arms', name: 'Герб', answer: 'map' },
  { id: 'capital', name: 'Столица', answer: 'map' },
  { id: 'outline', name: 'Очертание', answer: 'choice' },
  { id: 'population', name: 'Население', answer: 'choice' },
  { id: 'currency', name: 'Валюта', answer: 'choice' },
];

/** @type {{ id: string, name: string }[]} */
export const MODES = [
  ...KINDS.map(({ id, name }) => ({ id, name })),
  { id: 'mix', name: 'Микс' },
  { id: 'mistakes', name: 'Работа над ошибками' },
];

const SETTINGS_KEY = 'quizmap.quiz';
const MISTAKES_KEY = 'quizmap.mistakes';
const OPTION_COUNT = 8;
const STREAK_TO_FORGET = 3;
/** Closer populations would make the question a coin toss. */
const POPULATION_GAP = 1.5;

function load(key) {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? {};
  } catch {
    return {};
  }
}

const save = (key, value) => localStorage.setItem(key, JSON.stringify(value));

/** @returns {Settings} */
export function loadSettings() {
  const { mode, regions } = load(SETTINGS_KEY);
  const all = REGIONS.map(({ id }) => id);
  return {
    mode: MODES.some(({ id }) => id === mode) ? mode : 'mix',
    regions: Array.isArray(regions) ? all.filter((id) => regions.includes(id)) : all,
  };
}

/** @param {Settings} settings */
export function saveSettings({ mode, regions }) {
  save(SETTINGS_KEY, { mode, regions });
}

/** @returns {Record<string, number>} "<kind>:<countryId>" -> right answers in a row since the last error */
const loadMistakes = () => load(MISTAKES_KEY);

export const mistakeCount = () => Object.keys(loadMistakes()).length;

function recordAnswer(key, right) {
  const mistakes = loadMistakes();
  if (right && !(key in mistakes)) return;
  mistakes[key] = right ? mistakes[key] + 1 : 0;
  if (mistakes[key] >= STREAK_TO_FORGET) delete mistakes[key];
  save(MISTAKES_KEY, mistakes);
}

function shuffle(items) {
  const result = [...items];
  for (let i = result.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [result[i], result[j]] = [result[j], result[i]];
  }
  return result;
}

/** The name to ask about: the full one may give the country away. */
export const currencyName = ({ name, short }) => short ?? name;

/** Includes names that are too much alike: «доллар» is no wrong answer to «доллар США», nor the other way round. */
function isSameCurrency(a, b) {
  if (a.code && a.code === b.code) return true;
  const [one, other] = [a, b].map((currency) => currencyName(currency).toLowerCase());
  return one.includes(other) || other.includes(one);
}

/** Whether a country is a wrong answer beyond doubt. */
function isWrongOption(kind, country, right) {
  if (country === right) return false;
  if (kind === 'currency') return Boolean(country.currency) && !isSameCurrency(country.currency, right.currency);
  if (kind === 'population') {
    if (!country.population) return false;
    const [less, more] = [country.population.value, right.population.value].sort((a, b) => a - b);
    return more >= less * POPULATION_GAP;
  }
  return true;
}

/**
 * @param {Country[]} countries
 * @param {Record<string, Media>} media
 * @param {Settings} settings
 * @param {(countryId: string) => boolean} hasOutline whether the silhouette of a country can be asked about
 * @returns {Quiz}
 */
export function createQuiz(countries, media, { mode, regions }, hasOutline) {
  const states = countries.filter(({ kind }) => kind !== 'dependency');
  const onMistakes = mode === 'mistakes';

  const hasDatum = (kind, country) => {
    if (kind === 'outline') return hasOutline(country.id);
    return Boolean(kind === 'flag' || kind === 'arms' ? media[country.id]?.[kind] : country[kind]);
  };

  /** @type {Map<string, { kind: string, country: Country }>} by key in the mistakes list */
  const questions = new Map();
  for (const { id: kind } of KINDS) {
    if (!onMistakes && mode !== 'mix' && mode !== kind) continue;
    for (const country of states) {
      if (!onMistakes && !regions.includes(country.region)) continue;
      if (hasDatum(kind, country)) questions.set(`${kind}:${country.id}`, { kind, country });
    }
  }

  if (onMistakes) {
    // Otherwise the count on the start screen would include questions that can never be asked.
    save(MISTAKES_KEY, Object.fromEntries(Object.entries(loadMistakes()).filter(([key]) => questions.has(key))));
  }

  function pickOptions(kind, right) {
    const distance = ({ region }) => {
      if (region === right.region) return 0;
      return !onMistakes && regions.includes(region) ? 1 : 2;
    };
    const wrong = shuffle(states.filter((country) => isWrongOption(kind, country, right)))
      .sort((a, b) => distance(a) - distance(b))
      .slice(0, OPTION_COUNT - 1);
    return shuffle([right, ...wrong]);
  }

  let deck = shuffle(onMistakes ? Object.keys(loadMistakes()) : questions.keys());
  let currentKey;
  /** @type {boolean | undefined} */
  let result;
  const score = { right: 0, total: 0 };

  return {
    size: deck.length,
    score,

    next() {
      if (onMistakes && !deck.length) {
        deck = shuffle(Object.keys(loadMistakes()));
        // Questions are taken from the end; the last one asked goes to the back of the queue.
        if (deck.length && deck.at(-1) === currentKey) deck.unshift(deck.pop());
      }
      if (!deck.length) return null;
      currentKey = deck.pop();
      result = undefined;
      const { kind, country } = questions.get(currentKey);
      const byChoice = KINDS.find(({ id }) => id === kind).answer === 'choice';
      return byChoice ? { kind, country, options: pickOptions(kind, country) } : { kind, country };
    },

    answer(countryId) {
      if (result === undefined) {
        result = countryId === questions.get(currentKey).country.id;
        score.total += 1;
        if (result) score.right += 1;
        recordAnswer(currentKey, result);
      }
      return result;
    },
  };
}
