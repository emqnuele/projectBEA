/**
 * The interface, in the language chosen for her.
 *
 * Every text of the dashboard lives in a file of this folder, one for each
 * language, and is asked for by its key. English is the whole set: a key
 * another language does not have falls back to it. A new language is a file
 * beside these and a line in FILES. Only the one in use is downloaded.
 *
 * What she says is not here, and neither is what people wrote to her.
 */
import en from './en.json' with { type: 'json' };

// written out one by one: the build makes a file of each only when it can read the path
const FILES = {
    it: () => import('./it.json', { with: { type: 'json' } }),
    ja: () => import('./ja.json', { with: { type: 'json' } }),
    zh: () => import('./zh.json', { with: { type: 'json' } }),
    ko: () => import('./ko.json', { with: { type: 'json' } }),
    es: () => import('./es.json', { with: { type: 'json' } }),
    fr: () => import('./fr.json', { with: { type: 'json' } }),
    de: () => import('./de.json', { with: { type: 'json' } }),
    pt: () => import('./pt.json', { with: { type: 'json' } }),
};

export const FALLBACK = 'en';

/** Every language there is, and the ones already here with their texts. */
export const CODES = [FALLBACK, ...Object.keys(FILES)];
export const LANGUAGES = { en };

/** Brings a language here. One that cannot be fetched is asked for again next time. */
export async function load(code) {
    if (LANGUAGES[code] || !FILES[code]) return;
    LANGUAGES[code] = (await FILES[code]()).default;
}

const STORAGE_KEY = 'bea.language';

/** `it`, from `it`, `it-IT` or `IT_it`. */
const primary = (tag) => String(tag || '').toLowerCase().split(/[-_]/)[0];

/**
 * The language to draw the interface in. A chosen one with no translation is
 * English; with none chosen, the browser's own.
 */
export function pickLanguage(chosen, preferred = []) {
    const code = primary(chosen);
    if (code && code !== 'auto') return CODES.includes(code) ? code : FALLBACK;
    return preferred.map(primary).find((tag) => CODES.includes(tag)) || FALLBACK;
}

const browser = () => (typeof window === 'undefined' ? [] : navigator.languages || []);

// what was chosen last: the sign-in screen is drawn before the engine says anything
function remembered() {
    try { return localStorage.getItem(STORAGE_KEY) || ''; } catch { return ''; }
}

let chosen = typeof window === 'undefined' ? FALLBACK : remembered();
let trying = '';
let current = FALLBACK;
const listeners = new Set();

/** Draws in the language asked for: at once when it is here, else as soon as it is. */
async function settle() {
    const next = pickLanguage(trying || chosen, browser());
    if (!LANGUAGES[next]) {
        try { await load(next); } catch { return; /* the old one stays on the screen */ }
        // another was picked while this one was on its way
        if (next !== pickLanguage(trying || chosen, browser())) return;
    }
    if (typeof document !== 'undefined') document.documentElement.lang = next;
    if (next === current) return;
    current = next;
    listeners.forEach((listener) => listener());
}

/** Done when the first language is here, so no screen is drawn in English and then again. */
export const opened = settle();

/** The language she is set to, as the engine has it: a code, or `auto`. */
export function chooseLanguage(code) {
    chosen = code || '';
    try { localStorage.setItem(STORAGE_KEY, chosen); } catch { /* private window: asked again next time */ }
    settle();
}

/** A language picked on the screen and not saved yet. Empty goes back to the chosen one. */
export function tryLanguage(code) {
    trying = code || '';
    settle();
}

export const language = () => current;

/** For dates and numbers: the browser's own variant of the language when it has one. */
export const locale = () => browser().find((tag) => primary(tag) === current) || current;

export const subscribe = (listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
};

const lookUp = (code, key) => key.split('.').reduce((at, part) => at?.[part], LANGUAGES[code]);

/** The text as written, or undefined. A plural is an object: `{ one, other }`, picked by `count`. */
function find(key, values) {
    for (const code of new Set([current, FALLBACK])) {
        const text = lookUp(code, key);
        if (typeof text === 'string') return text;
        if (typeof text?.other === 'string') {
            return text[new Intl.PluralRules(code).select(Number(values?.count))] || text.other;
        }
    }
    return undefined;
}

const fill = (text, values) => (values
    ? text.replace(/\{(\w+)\}/g, (whole, name) => (name in values ? String(values[name] ?? '') : whole))
    : text);

/** The text behind a key, with `{name}` filled in from the values. */
export function t(key, values) {
    const text = find(key, values);
    return text === undefined ? key : fill(text, values);
}

/** What this language alone has at a key, whatever it is: nothing falls back to English here. */
export const here = (...path) => path.reduce((at, part) => at?.[part], LANGUAGES[current]);

/**
 * Several things in one sentence: "a, b and c". British for the English one,
 * because the American list has a comma before the "and".
 */
export const listed = (parts) => new Intl.ListFormat(current === 'en' ? 'en-GB' : current).format(parts.map(String));
