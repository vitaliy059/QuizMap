import { el } from './dom.js';
import { commonsPageUrl } from './links.js';

/** 78 -> 1:18 */
function clock(seconds) {
  const whole = Math.floor(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
}

/**
 * A play button with a progress bar; the sound is not downloaded before the first tap.
 * @param {import('./data.js').Recording} recording
 * @param {string} name what is played
 * @param {Node | string} title how the name looks on the page
 */
export function player({ file, url, mp3, duration }, name, title) {
  // Safari does not play Ogg, so the MP3 copy goes first.
  const audio = el('audio', { preload: 'none' }, ...[mp3, url].filter(Boolean).map((src) => el('source', { src })));
  const button = el('button', { type: 'button', className: 'play' });
  const bar = el('span', { className: 'bar' });
  const time = el('span', { className: 'time' });
  let failed = false;

  function update() {
    button.classList.toggle('playing', !audio.paused);
    button.ariaLabel = `${audio.paused ? 'Воспроизвести' : 'Пауза'}: ${name}`;
    // The copy may be a fraction of a second longer than the original.
    const position = Math.min(audio.currentTime, duration);
    bar.style.setProperty('--progress', `${100 * position / duration}%`);
    time.textContent = failed ? 'не удалось загрузить' : `${clock(position)} / ${clock(duration)}`;
  }

  button.addEventListener('click', () => {
    // A failed element would not try its sources again. Not done at once on the failure:
    // after the first tap browsers ignore `preload`, and the attempts would go round in circles.
    if (failed) audio.load();
    failed = false;
    if (audio.paused) audio.play().catch(() => {}); // interrupted by a pause, or an error handled below
    else audio.pause();
    update();
  });
  for (const type of ['play', 'pause', 'timeupdate']) audio.addEventListener(type, update);
  // Errors of the sources do not bubble, hence the capture. Only the last one means that nothing is left to try.
  audio.addEventListener('error', ({ target }) => {
    if (target !== audio && target !== audio.lastChild) return;
    failed = true;
    audio.pause(); // an element without a working source still counts as playing
    update();
  }, true);
  update();

  return el('div', { className: 'player' },
    audio,
    button,
    el('div', { className: 'anthem' }, title),
    el('div', { className: 'track' },
      bar,
      time,
      el('a', { href: commonsPageUrl(file), target: '_blank', rel: 'noopener', draggable: false }, 'запись')));
}
