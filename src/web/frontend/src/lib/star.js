/**
 * When to ask for a star on GitHub.
 *
 * Two questions, kept apart: whether it is time at all, from how much she has
 * been used and what was answered before, and whether this is the moment, from
 * what is going on right now. Pure, so it is tested without a page.
 */

const DAY = 24 * 60 * 60 * 1000;

// asking somebody to vouch for software they have used once is asking a
// stranger for a reference
const DAYS = 3;
const LINES = 10;
// whoever keeps her on discord hardly hears her here: enough days are enough
const DAYS_ALONE = 7;

// closed is "not now", and every time it means it for longer
const QUIET = [14 * DAY, 30 * DAY, 90 * DAY];

// she has just finished, and nobody is reading the last word any more
const AFTER_A_LINE = [4_000, 60_000];
const ON_THE_PAGE = 5 * 60_000;

export const NEW = Object.freeze({ days: 0, day: '', lines: 0, closes: 0, closedAt: 0, open: false, never: false });

/** What was kept, whatever is in there. */
export function parse(text) {
    try {
        return { ...NEW, ...JSON.parse(text) };
    } catch {
        return NEW;
    }
}

const dayOf = (now) => new Date(now).toDateString();

/** She is being used today. The very same object when that was known already. */
export const usedToday = (kept, now) => (kept.day === dayOf(now) ? kept : { ...kept, day: dayOf(now), days: kept.days + 1 });

export const heardHer = (kept) => ({ ...kept, lines: kept.lines + 1 });

export const shown = (kept) => ({ ...kept, open: true });

export const closed = (kept, now) => ({ ...kept, open: false, closes: kept.closes + 1, closedAt: now });

/** They went to give it, or asked not to be asked. */
export const settled = (kept) => ({ ...kept, open: false, never: true });

/** Whether it is time. One nobody closed is still open: a reload is not an answer. */
export function isTime(kept, now) {
    if (kept.never) return false;
    if (kept.open) return true;
    if (kept.days < DAYS || (kept.lines < LINES && kept.days < DAYS_ALONE)) return false;
    if (!kept.closes) return true;
    return now - kept.closedAt >= QUIET[Math.min(kept.closes, QUIET.length) - 1];
}

/** Whether this is the moment: she is not busy, and either just answered or the page has been open a while. */
export function isMoment({ busy, saidAt, openedAt }, now) {
    if (busy) return false;
    const since = now - saidAt;
    return (since >= AFTER_A_LINE[0] && since <= AFTER_A_LINE[1]) || now - openedAt >= ON_THE_PAGE;
}
