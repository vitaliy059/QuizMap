const DRAG_THRESHOLD = 10; // px, about the slop phones allow in a tap
const FLING_SPEED = 0.5; // px/ms
const STATES = ['full', 'half', 'closed']; // from top to bottom

const isWide = matchMedia('(min-width: 800px)');

/**
 * Bottom sheet with three positions. The positions themselves live in CSS (data-state);
 * the script only overrides the transform while a finger is moving the sheet.
 * @param {HTMLElement} sheet
 * @param {{ header: HTMLElement, body: HTMLElement, onClose: () => void }} options
 */
export function createSheet(sheet, { header, body, onClose }) {
  let gesture = null;
  let dragged = false; // the last press moved the sheet

  function setState(state) {
    sheet.dataset.state = state;
    sheet.inert = state === 'closed';
  }

  /** A full sheet scrolls its content; only a pull from the very top moves the sheet itself. */
  const movesSheet = (target, dy) => header.contains(target)
    || sheet.dataset.state === 'half'
    || (body.scrollTop <= 0 && dy > 0);

  /**
   * A strip of photos flips sideways in any state of the sheet, everything else about it is as with other content.
   * Its touch-action lets the browser scroll the strip natively, but the browser gets to it only if we neither
   * take the gesture nor prevent its touchmove. The larger axis decides, from the first move on.
   * @param {{ clientX: number, clientY: number }} point
   */
  const flipsPhotos = ({ target, startX, startY }, { clientX, clientY }) => (
    Math.abs(clientX - startX) > Math.abs(clientY - startY) && target.closest('.photos'));

  sheet.addEventListener('pointerdown', (event) => {
    dragged = false;
    if (header.contains(event.target) && event.target.closest('button')) return;
    // A mouse drag over the text should select it, so the mouse only grabs the header.
    if (isWide.matches || !event.isPrimary || (event.pointerType === 'mouse' && !header.contains(event.target))) return;
    gesture = { startX: event.clientX, startY: event.clientY, target: event.target, dragging: false, speed: 0, lastY: event.clientY, lastTime: event.timeStamp };
  });

  // On the window: a fast mouse leaves the sheet before the drag is recognised.
  addEventListener('pointermove', (event) => {
    if (!gesture) return;
    const dy = event.clientY - gesture.startY;
    if (!gesture.dragging) {
      if (flipsPhotos(gesture, event)) {
        // Below the threshold it may still turn out to be a vertical drag.
        if (Math.abs(event.clientX - gesture.startX) >= DRAG_THRESHOLD) gesture = null;
        return;
      }
      if (Math.abs(dy) < DRAG_THRESHOLD) return;
      if (!movesSheet(gesture.target, dy)) {
        gesture = null;
        return;
      }
      gesture.dragging = true;
      gesture.base = sheet.getBoundingClientRect().top - sheet.offsetTop;
      sheet.setPointerCapture(event.pointerId);
      sheet.classList.add('dragging');
    }
    gesture.speed = (event.clientY - gesture.lastY) / Math.max(1, event.timeStamp - gesture.lastTime);
    gesture.lastY = event.clientY;
    gesture.lastTime = event.timeStamp;
    sheet.style.transform = `translateY(${Math.max(0, gesture.base + dy)}px)`;
  });

  function endGesture() {
    if (gesture?.dragging) {
      const offset = sheet.getBoundingClientRect().top - sheet.offsetTop;
      const { speed } = gesture;
      sheet.classList.remove('dragging');
      dragged = true;
      const state = pickState(offset, speed);
      sheet.style.transform = '';
      if (state === 'closed') onClose();
      else setState(state);
    }
    gesture = null;
  }
  addEventListener('pointerup', endGesture);
  addEventListener('pointercancel', endGesture);

  // A drag that began on a link or the flag is not a tap on it. A click with no detail comes from the keyboard.
  sheet.addEventListener('click', (event) => {
    if (!dragged || !event.detail) return;
    event.preventDefault();
    event.stopPropagation();
  }, true);

  function pickState(offset, speed) {
    const height = sheet.offsetHeight;
    const stops = { full: 0, half: height - halfHeight(), closed: height };
    if (Math.abs(speed) > FLING_SPEED) {
      return speed > 0
        ? STATES.find((state) => stops[state] > offset) ?? 'closed'
        : STATES.findLast((state) => stops[state] < offset) ?? 'full';
    }
    return STATES.reduce((best, state) => (
      Math.abs(stops[state] - offset) < Math.abs(stops[best] - offset) ? state : best));
  }

  // The browser starts its own scroll (and cancels the pointer) unless the very first
  // touchmove is prevented; touch-action cannot express "only when pulled down from the top".
  body.addEventListener('touchmove', (event) => {
    if (!gesture || !event.cancelable) return;
    if (!gesture.dragging && flipsPhotos(gesture, event.touches[0])) return;
    if (gesture.dragging || movesSheet(event.target, event.touches[0].clientY - gesture.startY)) event.preventDefault();
  }, { passive: false });

  body.addEventListener('wheel', (event) => {
    if (!isWide.matches && sheet.dataset.state === 'half' && event.deltaY > 0) setState('full');
  }, { passive: true });

  const halfHeight = () => innerHeight * 0.46; // --half in the stylesheet

  return {
    open() {
      body.scrollTop = 0;
      if (sheet.dataset.state === 'closed') setState('half');
    },
    close: () => setState('closed'),
    /** Screen area the open card takes away from the map. */
    insets: () => (isWide.matches
      ? { left: sheet.offsetLeft + sheet.offsetWidth, bottom: 0 }
      : { left: 0, bottom: halfHeight() }),
  };
}
