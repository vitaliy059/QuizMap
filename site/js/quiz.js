/**
 * @typedef {import('./data.js').Country} Country
 * @typedef {import('./data.js').City} City
 * @typedef {{ mode: string, regions: string[] }} Settings
 * @typedef {object} QuizData
 * @property {Country[]} countries
 * @property {City[]} cities
 * @property {Record<string, import('./data.js').Media>} media
 * @property {Record<string, import('./data.js').Outline>} outlines a country without one is not asked about by its silhouette
 * @property {import('./data.js').QuizSight[]} sights
 * @typedef {object} Question
 * @property {string} kind
 * @property {Country} country what is asked about, or the country of the sight
 * @property {Country | City} answer the city of the sight, otherwise the same country
 * @property {import('./data.js').QuizSight} [sight] only for the kind "sight"
 * @property {(Country | City)[]} [options] shuffled, with the right one among them; only for kinds answered by choice
 * @typedef {object} Quiz
 * @property {() => Question | null} next null when the deck is finished
 * @property {(id: string) => boolean} answer only the first answer to a question counts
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
  { id: 'sight', name: 'Город по достопримечательности', answer: 'choice' },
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
  return {
    mode: MODES.some(({ id }) => id === mode) ? mode : 'mix',
    // A newcomer starts with one region: the whole world at once is too much.
    regions: Array.isArray(regions) ? REGIONS.map(({ id }) => id).filter((id) => regions.includes(id)) : ['europe'],
  };
}

/** @param {Settings} settings */
export function saveSettings({ mode, regions }) {
  save(SETTINGS_KEY, { mode, regions });
}

/** @returns {Record<string, number>} "<kind>:<id of the country or the sight>" -> right answers in a row since the last error */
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

/** Grows as the cities get closer: the cosine of the angle between them, which is enough to compare distances. */
function closeness(a, b) {
  const [latA, latB, turn] = [a.lat, b.lat, a.lon - b.lon].map((degrees) => degrees * Math.PI / 180);
  return Math.sin(latA) * Math.sin(latB) + Math.cos(latA) * Math.cos(latB) * Math.cos(turn);
}

/**
 * @param {QuizData} data
 * @param {Settings} settings
 * @returns {Quiz}
 */
export function createQuiz({ countries, cities, media, outlines, sights }, { mode, regions }) {
  const states = countries.filter(({ kind }) => kind !== 'dependency');
  const onMistakes = mode === 'mistakes';

  const hasDatum = (kind, country) => {
    if (kind === 'outline') return country.id in outlines;
    return Boolean(kind === 'flag' || kind === 'arms' ? media[country.id]?.[kind] : country[kind]);
  };

  // Dependencies take part here: the question is about a city, whoever it belongs to.
  function sightQuestions() {
    const cityById = new Map(cities.map((city) => [city.id, city]));
    const countryById = new Map(countries.map((country) => [country.id, country]));
    return sights.map((sight) => {
      const answer = cityById.get(sight.city);
      return { kind: 'sight', country: countryById.get(answer.country), answer, sight };
    });
  }

  /** @type {Map<string, Question>} by key in the mistakes list; options are picked when a question is asked */
  const questions = new Map();
  for (const { id: kind } of KINDS) {
    if (!onMistakes && mode !== 'mix' && mode !== kind) continue;
    const all = kind === 'sight'
      ? sightQuestions()
      : states.filter((country) => hasDatum(kind, country)).map((country) => ({ kind, country, answer: country }));
    for (const question of all) {
      if (!onMistakes && !regions.includes(question.country.region)) continue;
      questions.set(`${kind}:${(question.sight ?? question.country).id}`, question);
    }
  }

  if (onMistakes) {
    // Otherwise the count on the start screen would include questions that can never be asked.
    save(MISTAKES_KEY, Object.fromEntries(Object.entries(loadMistakes()).filter(([key]) => questions.has(key))));
  }

  function wrongCountries(kind, right) {
    const distance = ({ region }) => {
      if (region === right.region) return 0;
      return !onMistakes && regions.includes(region) ? 1 : 2;
    };
    return shuffle(states.filter((country) => isWrongOption(kind, country, right)))
      .sort((a, b) => distance(a) - distance(b));
  }

  /** The nearest first, whatever regions are selected. */
  const otherCities = (right) => cities.filter((city) => city !== right)
    .sort((a, b) => closeness(right, b) - closeness(right, a));

  function pickOptions({ kind, answer }) {
    const wrong = kind === 'sight' ? otherCities(answer) : wrongCountries(kind, answer);
    return shuffle([answer, ...wrong.slice(0, OPTION_COUNT - 1)]);
  }

  const deck = shuffle(onMistakes ? Object.keys(loadMistakes()) : questions.keys());
  let currentKey;
  /** @type {boolean | undefined} */
  let result;
  const score = { right: 0, total: 0 };

  return {
    size: deck.length,
    score,

    next() {
      if (!deck.length) return null;
      currentKey = deck.pop();
      result = undefined;
      const question = questions.get(currentKey);
      const byChoice = KINDS.find(({ id }) => id === question.kind).answer === 'choice';
      return byChoice ? { ...question, options: pickOptions(question) } : question;
    },

    answer(id) {
      if (result === undefined) {
        result = id === questions.get(currentKey).answer.id;
        score.total += 1;
        if (result) score.right += 1;
        recordAnswer(currentKey, result);
      }
      return result;
    },
  };
}
