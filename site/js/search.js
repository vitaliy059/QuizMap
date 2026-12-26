const LIMIT = 20;

const normalize = (text) => text.toLowerCase().replaceAll('ё', 'е').replace(/[^\p{L}\p{N}]+/gu, ' ').trim();

/**
 * @param {{ input: HTMLInputElement, list: HTMLElement, root: HTMLElement }} elements
 * @param {Map<string, import('./data.js').Place>} places
 * @param {(hash: string) => void} onPick
 */
export function createSearch({ input, list, root }, places, onPick) {
  // Countries first, then cities by importance: equally good matches keep this order.
  const entries = Array.from(places, ([hash, { country, city }]) => {
    const { name } = city ?? country;
    const type = country.kind === 'dependency' ? 'территория' : 'страна';
    return { hash, name, key: normalize(name), order: city?.rank ?? 0, detail: city ? `город · ${country.name}` : type };
  }).sort((a, b) => a.order - b.order || a.name.localeCompare(b.name, 'ru'));

  function find(query) {
    // 0 — the name starts with the query, 1 — one of its words does, 2 — it is somewhere inside
    const rank = ({ key }) => (key.startsWith(query) ? 0 : key.includes(` ${query}`) ? 1 : 2);
    return entries.filter(({ key }) => key.includes(query)).sort((a, b) => rank(a) - rank(b)).slice(0, LIMIT);
  }

  function pick(hash) {
    input.value = '';
    list.hidden = true;
    input.blur(); // hides the on-screen keyboard
    onPick(hash);
  }

  function update() {
    const query = normalize(input.value);
    list.hidden = !query;
    if (!query) return;
    const items = find(query).map(({ hash, name, detail }) => {
      const button = document.createElement('button');
      const note = document.createElement('small');
      note.textContent = detail;
      button.type = 'button';
      button.append(name, ' ', note);
      button.addEventListener('click', () => pick(hash));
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
