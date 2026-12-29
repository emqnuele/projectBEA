/**
 * What she answered last, so a page opened again is drawn at once.
 *
 * Every read goes through here. A page starts from what is kept and asks again anyway:
 * what it shows is old for one round trip, never for longer. Asked again, an answer that
 * did not change comes back as the very same object, so nothing is drawn twice.
 *
 * It is in memory only: what she remembers about people is never written to the disk of
 * whoever looks.
 */

const MOST = 80;
// two askers this close to each other share one answer; past it the first may be stuck
const SHARED_FOR_MS = 5000;

export function createKept({ now = () => Date.now() } = {}) {
    const answers = new Map();
    const asked = new Map();
    // moves on at every write: an answer asked for before one may be from before it
    let era = 0;

    const put = (key, answer) => {
        answers.delete(key);
        answers.set(key, answer);
        if (answers.size > MOST) answers.delete(answers.keys().next().value);
    };

    return {
        /** The last answer, or undefined. */
        last: (key) => answers.get(key)?.data,

        /** Whether it was answered in the last `ms`. */
        fresher: (key, ms) => now() - (answers.get(key)?.at ?? -Infinity) < ms,

        /** Asks with `fetcher(tag)`, which says `{ data, tag }`, or `{ same: true }` when the tag still holds. */
        ask(key, fetcher) {
            const going = asked.get(key);
            if (going && now() - going.at < SHARED_FOR_MS) return going.answer;
            const born = era;
            const had = answers.get(key);
            const mine = { at: now() };
            mine.answer = (async () => {
                try {
                    const said = await fetcher(had?.tag);
                    const data = said.same ? had.data : said.data;
                    if (born === era) put(key, { data, tag: said.same ? had.tag : said.tag, at: now() });
                    return data;
                } finally {
                    if (asked.get(key) === mine) asked.delete(key);
                }
            })();
            asked.set(key, mine);
            return mine.answer;
        },

        /** Something was written: nothing kept can be trusted, nor what is on its way. */
        forget() {
            era += 1;
            answers.clear();
            asked.clear();
        },
    };
}

/** `promise`, for one asker who may leave before the others do. */
export function until(promise, signal) {
    if (!signal) return promise;
    return new Promise((resolve, reject) => {
        const leave = () => reject(new DOMException('Aborted', 'AbortError'));
        if (signal.aborted) { leave(); return; }
        signal.addEventListener('abort', leave, { once: true });
        promise.then(resolve, reject).finally(() => signal.removeEventListener('abort', leave));
    });
}
