const LIMIT = 20;

const normalize = (text) => text.toLowerCase().replaceAll('ё', 'е').replace(/[^\p{L}\p{N}]+/gu, ' ').trim();

/**
 * @param {{ input: HTMLInputElement, list: HTMLElement, root: HTMLElement }} elements
 * @param {Iterable<import('./data.js').Country>} countries
 * @param {(id: string) => void} onPick
 */
export function createSearch({ input, list, root }, countries, onPick) {
  const entries = Array.from(countries, ({ id, name }) => ({ id, name, key: normalize(name) }))
    .sort((a, b) => a.name.localeCompare(b.name, 'ru'));

  function find(query) {
    // 0 — the name starts with the query, 1 — one of its words does, 2 — it is somewhere inside
    const rank = ({ key }) => (key.startsWith(query) ? 0 : key.includes(` ${query}`) ? 1 : 2);
    return entries.filter(({ key }) => key.includes(query)).sort((a, b) => rank(a) - rank(b)).slice(0, LIMIT);
  }

  function pick(id) {
    input.value = '';
    list.hidden = true;
    input.blur(); // hides the on-screen keyboard
    onPick(id);
  }

  function update() {
    const query = normalize(input.value);
    list.hidden = !query;
    if (!query) return;
    const items = find(query).map(({ id, name }) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = name;
      button.addEventListener('click', () => pick(id));
      return button;
    });
    if (!items.length) {
      const empty = document.createElement('p');
      empty.textContent = 'Ничего не нашлось';
      items.push(empty);
    }
    list.replaceChildren(...items.map((item) => {
      const row = document.createElement('li');
      row.append(item);
      return row;
    }));
  }

  input.addEventListener('input', update);
  input.addEventListener('focus', update);
  document.addEventListener('pointerdown', (event) => {
    if (root.contains(event.target)) return;
    list.hidden = true;
    input.blur();
  });
  root.addEventListener('keydown', (event) => {
    const buttons = [...list.querySelectorAll('button')];
    if (event.key === 'Enter' && event.target === input) {
      buttons[0]?.click();
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const stops = [input, ...buttons];
      stops[stops.indexOf(document.activeElement) + (event.key === 'ArrowDown' ? 1 : -1)]?.focus();
    }
  });
}
