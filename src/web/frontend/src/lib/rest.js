/**
 * Whether anybody is looking at the page.
 *
 * Every pane of glass blurs what is behind it again whenever anything on the page
 * moves, so a dot that pulses in a corner costs the graphics card the whole window,
 * sixty times a second. On the second monitor of somebody playing and streaming, that
 * is taken from the game. So what moves only to look alive rests while the window is
 * behind another or nobody has touched it for a while, and goes on from there after.
 *
 * On a computer that cannot draw that many frames it rests for good (`watchFrames`):
 * there every click waits behind the backdrop, and an answer matters more than a drift.
 */

export const REST_AFTER_MS = 30_000;

const SIGNS_OF_LIFE = ['pointermove', 'pointerdown', 'keydown', 'wheel', 'touchstart'];

export function watchForRest(win, { after = REST_AFTER_MS } = {}) {
    const root = win.document.documentElement;
    const listeners = new Set();
    let resting = false;
    let forGood = false;
    let timer = 0;

    const set = (wanted) => {
        const value = wanted || forGood;
        if (value === resting) return;
        resting = value;
        // the stylesheet pauses its own animations by this
        root.toggleAttribute('data-resting', resting);
        for (const listener of listeners) listener(resting);
    };
    const rest = () => {
        win.clearTimeout(timer);
        timer = 0;
        set(true);
    };
    let last = 0;
    // a mouse moves hundreds of times a second: the timer is moved on when it fires instead
    const check = () => {
        const left = last + after - win.performance.now();
        if (left > 0) timer = win.setTimeout(check, left);
        else rest();
    };
    const awake = () => {
        last = win.performance.now();
        if (!timer) timer = win.setTimeout(check, after);
        set(false);
    };

    for (const sign of SIGNS_OF_LIFE) win.addEventListener(sign, awake, { passive: true, capture: true });
    win.addEventListener('focus', awake);
    win.addEventListener('blur', rest);
    if (win.document.hasFocus()) awake();
    else rest();

    return {
        resting: () => resting,
        /** From now on nothing moves only to look alive. */
        restForGood() { forGood = true; set(true); },
        /** Calls `listener` whenever it changes; returns how to stop. */
        subscribe(listener) {
            listeners.add(listener);
            return () => listeners.delete(listener);
        },
    };
}

// a frame that takes this long is one in two missed on the slowest common screen
const LATE_MS = 28;
const SAMPLE = 12;
// one bad moment is not a slow computer
const AGREE = 2;
const LOOK_EVERY_MS = 20_000;
// a page that is still arriving is slow on any computer
const SETTLED_MS = 1500;
const AGAIN_MS = 400;
const SLOW_KEY = 'bea.slow';

export function median(list) {
    return [...list].sort((a, b) => a - b)[Math.floor(list.length / 2)];
}

/** Counts a few frames now and then while things move, and calls `restForGood` when most come late. */
export function watchFrames(win, watcher) {
    // asked once for each window: a reload would start by finding it out again
    const known = () => { try { return win.sessionStorage.getItem(SLOW_KEY); } catch { return null; } };
    if (known()) { watcher.restForGood(); return; }

    let late = 0;
    const sample = () => {
        const took = [];
        let last = 0;
        const next = (now) => {
            // frames stop while nobody looks, which says nothing about the computer
            if (watcher.resting()) { win.setTimeout(sample, LOOK_EVERY_MS); return; }
            if (last) took.push(now - last);
            last = now;
            if (took.length < SAMPLE) { win.requestAnimationFrame(next); return; }
            late = median(took) < LATE_MS ? 0 : late + 1;
            if (late < AGREE) { win.setTimeout(sample, late ? AGAIN_MS : LOOK_EVERY_MS); return; }
            try { win.sessionStorage.setItem(SLOW_KEY, '1'); } catch { /* found out again next time */ }
            watcher.restForGood();
        };
        win.requestAnimationFrame(next);
    };
    win.setTimeout(sample, SETTLED_MS);
}

let shared = null;

/** The one watcher of this page. */
export function rest() {
    if (!shared) {
        shared = watchForRest(window);
        watchFrames(window, shared);
    }
    return shared;
}
