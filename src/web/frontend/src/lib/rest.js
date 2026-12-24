/**
 * Whether anybody is looking at the page.
 *
 * Every pane of glass blurs what is behind it again whenever anything on the page
 * moves, so a dot that pulses in a corner costs the graphics card the whole window,
 * sixty times a second. On the second monitor of somebody playing and streaming, that
 * is taken from the game. So what moves only to look alive rests while the window is
 * behind another or nobody has touched it for a while, and goes on from there after.
 */

export const REST_AFTER_MS = 30_000;

const SIGNS_OF_LIFE = ['pointermove', 'pointerdown', 'keydown', 'wheel', 'touchstart'];

export function watchForRest(win, { after = REST_AFTER_MS } = {}) {
    const root = win.document.documentElement;
    const listeners = new Set();
    let resting = false;
    let timer = 0;

    const set = (value) => {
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
        /** Calls `listener` whenever it changes; returns how to stop. */
        subscribe(listener) {
            listeners.add(listener);
            return () => listeners.delete(listener);
        },
    };
}

let shared = null;

/** The one watcher of this page. */
export function rest() {
    shared ??= watchForRest(window);
    return shared;
}
