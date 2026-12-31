/**
 * When to ask for a star on GitHub: from how much she has said since she was
 * installed, and from what was answered before. Pure, so it is tested without a page.
 */

const DAY = 24 * 60 * 60 * 1000;

// Enough of her to know whether they like her. Her engine counts them, in every
// place she talks: who had her long before this is asked at once.
const LINES = 10;

// closed is "not now", and every time it means it for longer
const QUIET = [14 * DAY, 30 * DAY, 90 * DAY];

export const NEW = Object.freeze({ closes: 0, closedAt: 0, never: false });

/** What was kept, whatever is in there. */
export function parse(text) {
    try {
        return { ...NEW, ...JSON.parse(text) };
    } catch {
        return NEW;
    }
}

export const closed = (kept, now) => ({ ...kept, closes: kept.closes + 1, closedAt: now });

/** They went to give it, or asked not to be asked. */
export const settled = (kept) => ({ ...kept, never: true });

export function isTime(kept, lines, now) {
    if (kept.never || lines < LINES) return false;
    return !kept.closes || now - kept.closedAt >= QUIET[Math.min(kept.closes, QUIET.length) - 1];
}
