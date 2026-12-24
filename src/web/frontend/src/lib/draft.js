/**
 * Settings edited and not yet saved, kept while the dashboard is open.
 *
 * Only what changed is held, so putting it back over a fresh config cannot
 * write old values over ones saved elsewhere in the meantime.
 */

const isBlock = (value) => value !== null && typeof value === 'object' && !Array.isArray(value);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

export function changes(saved, edited) {
    const patch = [];
    const walk = (before, after, path) => {
        for (const key of new Set([...Object.keys(before), ...Object.keys(after)])) {
            const was = before[key];
            const is = after[key];
            if (same(was, is)) continue;
            if (isBlock(was) && isBlock(is)) walk(was, is, [...path, key]);
            else patch.push({ path: [...path, key], value: is });
        }
    };
    walk(saved, edited, []);
    return patch;
}

export function applyChanges(config, patch) {
    const next = structuredClone(config);
    for (const { path, value } of patch) {
        let at = next;
        for (const key of path.slice(0, -1)) {
            if (!isBlock(at[key])) at[key] = {};
            at = at[key];
        }
        const key = path[path.length - 1];
        if (value === undefined) delete at[key];
        else at[key] = structuredClone(value);
    }
    return next;
}

let held = [];
const listeners = new Set();

const warn = (event) => { event.preventDefault(); event.returnValue = ''; };

export const draft = {
    read: () => held,
    pending: () => held.length > 0,
    keep(patch) {
        const had = held.length > 0;
        held = patch;
        const has = held.length > 0;
        if (had === has) return;
        // closing the tab is the one way out that would still lose them
        if (typeof window !== 'undefined') {
            window[has ? 'addEventListener' : 'removeEventListener']('beforeunload', warn);
        }
        listeners.forEach((listener) => listener());
    },
    subscribe(listener) {
        listeners.add(listener);
        return () => listeners.delete(listener);
    },
};

/** The save shortcut. The browser's own "save page" never opens, even with nothing to save. */
export function onSaveKey(event, save) {
    if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== 's') return;
    event.preventDefault();
    save?.();
}
