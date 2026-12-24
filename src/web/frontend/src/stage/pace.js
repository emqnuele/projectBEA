/**
 * How well she is drawn, on a computer that cannot keep up.
 *
 * With no graphics card to speak of, a full body at every frame takes the
 * whole page with it: letters arrive a quarter of a second after the key. So
 * the dashboard's own window on her watches how long frames take and settles
 * for fewer pixels, then fewer frames. It only ever goes down: a page that
 * tries its luck again every minute is one that stutters every minute.
 * OBS never uses this, where a stream decides with `max_fps`.
 */
export const LEVELS = [
    { ratio: 2, fps: 0 },
    { ratio: 1, fps: 30 },
    { ratio: 0.6, fps: 20 },
    { ratio: 0.45, fps: 10 },
    { ratio: 0.45, fps: 5 },
];

// under this many frames a second the page itself feels it
const ENOUGH = 24;
// the first frames compile her shaders, and are slow anywhere
const SETTLE_S = 1.5;
const LOOK_S = 1.5;
// far enough below it that one step down is not going to be the last
const HOPELESS = ENOUGH / 3;
// a tab in the background is not a slow computer
const AWAY_S = 1;

export function createPace(levels = LEVELS, start = 0) {
    let level = Math.min(Math.max(start | 0, 0), levels.length - 1);
    let settling = SETTLE_S;
    let time = 0;
    let frames = 0;

    return {
        get level() { return levels[level]; },
        /** Where it settled, for the next time she is drawn in this tab. */
        get index() { return level; },
        /** One tick of the display, `delta` seconds after the last. True when the level changed. */
        tick(delta) {
            if (delta > AWAY_S) return false;
            if (settling > 0) {
                settling -= delta;
                return false;
            }
            time += delta;
            frames += 1;
            if (time < LOOK_S) return false;
            const rate = frames / time;
            time = 0;
            frames = 0;
            if (rate >= ENOUGH || level === levels.length - 1) return false;
            level = Math.min(level + (rate < HOPELESS ? 2 : 1), levels.length - 1);
            settling = SETTLE_S / 2;
            return true;
        },
    };
}

const KEPT = 'bea.stage.pace';

/** Reads where this tab settled, or writes it: every page with her on it draws her anew. */
export function settledAt(level) {
    try {
        if (level !== undefined) sessionStorage.setItem(KEPT, String(level));
        return Number(sessionStorage.getItem(KEPT)) || 0;
    } catch {
        return 0; // a browser that keeps nothing starts over
    }
}
