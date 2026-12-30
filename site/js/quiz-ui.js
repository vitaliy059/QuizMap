import { compact, photoSources, picture, renderHeading, sightCard } from './card.js';
import { loadQuizData } from './data.js';
import { el } from './dom.js';
import { KINDS, MODES, REGIONS, createQuiz, currencyName, loadSettings, mistakeCount, saveSettings } from './quiz.js';

const NEXT_DELAY = 1200; // ms: long enough to notice what the right answer was
const OUTLINE_PADDING = 20; // the larger side of an outline is 1000

/** What is asked: the thing itself, then the words next to it. */
const QUESTIONS = {
  flag: 'Чей это флаг?\nНайдите страну на карте',
  arms: 'Чей это герб?\nНайдите страну на карте',
  capital: 'Столица какой страны? Найдите её на карте',
  outline: 'Чьё это очертание?',
  population: 'В какой стране столько жителей?',
  currency: 'В какой стране эта валюта?',
  sight: 'В каком городе?',
};

/** What an option tells about itself after the answer. */
const DETAILS = {
  population: ({ population }) => compact(population.value),
  currency: ({ currency }) => currency.name,
};

/**
 * The quiz: choice of a mode, questions and the result. Only its own screen, the anchor belongs to the caller.
 * @param {HTMLElement} root
 * @param {object} options
 * @param {import('./data.js').Country[]} options.countries
 * @param {import('./data.js').City[]} options.cities
 * @param {Record<string, import('./data.js').Media>} options.media
 * @param {ReturnType<typeof import('./map.js').createMap>} options.map
 * @param {() => void} options.onClose asks to leave the quiz
 */
export function createQuizUi(root, { countries, cities, media, map, onClose }) {
  const [panel, title, leave, prompt, body, feedback] = ['panel', 'title', 'leave', 'prompt', 'body', 'feedback']
    .map((name) => root.querySelector(`.quiz-${name}`));
  const settings = loadSettings();
  /** @type {import('./quiz.js').QuizData} complete when a game starts */
  let data;
  /** @type {import('./quiz.js').Quiz} */
  let quiz;
  /** @type {import('./quiz.js').Question | null} */
  let question = null; // null once it is answered: later taps change nothing
  let timer = 0;
  let viewBefore = null; // what the map showed before it flew to the right answer

  /** Tells the map which part of it is not covered by the bars. Only for questions answered on the map. */
  const freeMap = (bottom = 0) => map.setInsets({ left: 0, bottom, top: panel.offsetHeight });

  /** @param {'setup' | 'map' | 'choice' | 'card' | 'result'} view */
  function show(view, promptNodes, bodyNodes) {
    clearTimeout(timer);
    if (viewBefore) {
      // The insets go first: a change of theirs moves the map as well and would cut the way back short.
      freeMap();
      map.moveTo(viewBefore);
      viewBefore = null;
    }
    root.dataset.view = view;
    leave.ariaLabel = view === 'setup' ? 'Закрыть квиз' : 'К настройкам';
    title.replaceChildren('Квиз');
    prompt.replaceChildren(...promptNodes);
    body.replaceChildren(...bodyNodes);
    feedback.replaceChildren();
    root.scrollTop = 0;
    body.scrollTop = 0; // the card scrolls on its own, above the button
    map.mark({});
  }

  function showSetup() {
    question = null;
    const mistakes = mistakeCount();
    if (settings.mode === 'mistakes' && !mistakes) settings.mode = 'mix';

    const mode = ({ id, name }) => el('label', {},
      el('input', { type: 'radio', name: 'mode', value: id, checked: id === settings.mode, disabled: id === 'mistakes' && !mistakes }),
      name,
      ...(id === 'mistakes' ? [el('small', {}, mistakes)] : []));
    const region = ({ id, name }) => el('label', {},
      el('input', { type: 'checkbox', name: 'region', value: id, checked: settings.regions.includes(id) }), name);
    const group = (caption, className, items) => el('fieldset', { className },
      el('legend', {}, caption), el('div', {}, ...items));

    const regions = group('Регионы', 'quiz-chips', REGIONS.map(region));
    const start = el('button', { className: 'quiz-primary' }, 'Начать');
    function update() {
      regions.disabled = settings.mode === 'mistakes';
      start.disabled = !regions.disabled && !settings.regions.length;
    }
    const failure = el('p', { role: 'alert' });
    const form = el('form', {
      async onsubmit(event) {
        event.preventDefault();
        form.inert = true;
        start.textContent = 'Загрузка…';
        failure.textContent = '';
        try {
          data = { countries, cities, media, ...await loadQuizData() }; // which questions there are depends on it
          if (form.isConnected && !root.hidden) startGame(); // otherwise the quiz was left in the meantime
        } catch (error) {
          form.inert = false;
          start.textContent = 'Начать';
          failure.textContent = 'Не удалось загрузить квиз. Попробуйте ещё раз.';
          throw error;
        }
      },
      onchange() {
        const checked = (name) => [...form.querySelectorAll(`[name=${name}]:checked`)].map(({ value }) => value);
        [settings.mode] = checked('mode');
        settings.regions = checked('region');
        saveSettings(settings);
        update();
      },
    },
    group('Ответ на карте', 'quiz-modes', KINDS.filter(({ answer }) => answer === 'map').map(mode)),
    group('Ответ из восьми вариантов', 'quiz-modes', KINDS.filter(({ answer }) => answer === 'choice').map(mode)),
    group('Все виды вопросов', 'quiz-modes', MODES.filter(({ id }) => KINDS.every((kind) => kind.id !== id)).map(mode)),
    el('hr'),
    regions,
    el('hr'),
    failure,
    start);
    update();
    show('setup', [], [form]);
  }

  function startGame() {
    quiz = createQuiz(data, settings);
    ask();
  }

  function showScore() {
    const { right, total } = quiz.score;
    title.replaceChildren('Верно ', el('b', {}, `${right} / ${total}`), el('small', {}, `Осталось ${quiz.size - total}`));
  }

  /** @param {import('./quiz.js').Question} question */
  function renderPrompt({ kind, country, sight }) {
    const large = (text) => el('strong', {}, text);
    switch (kind) {
      // The alt becomes the caption of the large picture, so it must not name the country.
      case 'flag': return picture({ className: 'flag', src: media[country.id].flag, alt: 'Флаг' });
      case 'arms': return picture({ className: 'arms', src: media[country.id].arms, alt: 'Герб' });
      case 'capital': return large(country.capital);
      case 'outline': return renderOutline(data.outlines[country.id]);
      case 'population': return large(`Население: ${compact(country.population.value)}`);
      case 'sight': return [renderPhoto(sight.images[0]), large(sight.masked ?? sight.name)];
      default: return large(currencyName(country.currency));
    }
  }

  function ask() {
    question = quiz.next();
    if (!question) {
      showResult();
      return;
    }
    const { kind, options } = question;
    show(
      options ? 'choice' : 'map',
      [renderPrompt(question), el('p', {}, QUESTIONS[kind])].flat(),
      options ? [el('div', { className: 'quiz-options' }, ...options.map(({ id, name }) => (
        el('button', { type: 'button', value: id, onclick: () => reply(id) }, name))))] : [],
    );
    showScore();
    if (!options) freeMap();
  }

  function reply(id) {
    if (!question) return;
    const { kind, answer, options } = question;
    const right = quiz.answer(id);
    if (kind === 'sight') {
      showSight(question, options.find((city) => city.id === id));
      question = null;
      return;
    }
    question = null;
    showScore();

    // The right one goes last and wins when it is the one that was tapped.
    const marks = { [id]: 'wrong', [answer.id]: 'right' };
    if (options) {
      for (const [index, button] of body.querySelectorAll('button').entries()) {
        button.disabled = true;
        if (marks[button.value]) button.classList.add(marks[button.value]);
        if (DETAILS[kind]) button.append(el('small', {}, DETAILS[kind](options[index])));
      }
    } else {
      map.mark(marks);
    }

    if (right) {
      feedback.replaceChildren(el('p', {}, `Верно! Это ${answer.name}`));
      timer = setTimeout(ask, NEXT_DELAY);
      return;
    }
    const mistake = options
      ? 'Правильный ответ'
      : `Это ${countries.find((other) => other.id === id).name}\nВерно`;
    offerNext(el('p', {}, `${mistake}: ${answer.name}`));
    if (!options) {
      viewBefore = map.view();
      freeMap(innerHeight - feedback.offsetTop);
      map.flyTo(answer.id);
    }
  }

  function offerNext(...nodes) {
    const next = el('button', { type: 'button', className: 'quiz-primary', onclick: ask }, 'Дальше');
    feedback.replaceChildren(...nodes, next);
    next.focus({ focusVisible: false }); // the ring on a button that nobody has touched looks like an error
  }

  /**
   * The answer to a question about a sight, right or wrong, is its card: there is something to read, so nothing moves on by itself.
   * @param {import('./quiz.js').Question} question
   * @param {import('./data.js').City} chosen
   */
  function showSight({ country, answer, sight }, chosen) {
    const card = sightCard(sight, country, answer);
    // A link to a place would lead out of the game.
    const heading = renderHeading({ ...card, subtitle: card.subtitle.map((part) => part.textContent ?? part) });
    const mark = (className, { name }) => el('b', { className }, name);
    show(
      'card',
      [el('p', {}, ...(chosen === answer
        ? ['Верно! Это ', mark('right', answer)]
        : ['Вы выбрали: ', mark('wrong', chosen), '\nПравильный ответ: ', mark('right', answer)]))],
      [el('div', { className: 'card-heading' }, ...heading), ...card.body],
    );
    showScore();
    offerNext();
  }

  function showResult() {
    const { right, total } = quiz.score;
    const onMistakes = settings.mode === 'mistakes';
    const mistakes = mistakeCount(); // one right answer does not take a question off the list
    const button = (text, onclick) => el('button', { type: 'button', className: 'quiz-primary', onclick }, text);
    let note = quiz.size ? 'Вопросы закончились' : 'В выбранных регионах таких вопросов нет';
    if (onMistakes) note = mistakes ? `В списке ошибок осталось: ${mistakes}` : 'Список ошибок пуст';
    show('result', [], [
      el('h2', {}, quiz.size ? `Верно ${right} из ${total}` : 'Вопросов нет'),
      el('p', {}, note),
      // With no mistakes left or no questions at all there is nothing to repeat.
      ...(!quiz.size || (onMistakes && !mistakes) ? [] : [button('Ещё раз', startGame)]),
      button('К настройкам', showSetup),
    ]);
  }

  leave.addEventListener('click', () => (root.dataset.view === 'setup' ? onClose() : showSetup()));

  return {
    open() {
      root.hidden = false;
      map.setQuiz(true);
      showSetup();
      loadQuizData(); // ahead of the game; a failure is reported when one is started
    },
    close() {
      clearTimeout(timer);
      viewBefore = null;
      root.hidden = true;
      map.setQuiz(false);
      map.setInsets({ left: 0, bottom: 0 });
    },
    /** A tap on a country of the map. */
    reply,
  };
}

/**
 * Neither opens large nor has a description: both would name the city. The name is enough for a question without the photo.
 * @param {string} file name on Wikimedia Commons
 */
function renderPhoto(file) {
  const box = el('div', { className: 'quiz-photo' }, el('img', { alt: '', onerror() { box.hidden = true; }, ...photoSources(file) }));
  return box;
}

/** @param {import('./data.js').Outline} outline */
function renderOutline({ width, height, d }) {
  const box = [-OUTLINE_PADDING, -OUTLINE_PADDING, width + 2 * OUTLINE_PADDING, height + 2 * OUTLINE_PADDING];
  return el('div', {
    className: 'quiz-outline',
    innerHTML: `<svg viewBox="${box.join(' ')}" role="img" aria-label="Очертание страны"><path d="${d}"/></svg>`,
  });
}
