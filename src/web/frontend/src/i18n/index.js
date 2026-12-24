/**
 * The interface, in the language chosen for her.
 *
 * Every text of the dashboard lives in a file of this folder, one for each
 * language, and is asked for by its key. English is the whole set: a key
 * another language does not have falls back to it. A new language is a file
 * beside these two and a line in LANGUAGES.
 *
 * What she says is not here, and neither is what people wrote to her.
 */
import en from './en.json' with { type: 'json' };
import it from './it.json' with { type: 'json' };

export const LANGUAGES = { en, it };
export const FALLBACK = 'en';

const STORAGE_KEY = 'bea.language';

/** `it`, from `it`, `it-IT` or `IT_it`. */
const primary = (tag) => String(tag || '').toLowerCase().split(/[-_]/)[0];

/**
 * The language to draw the interface in. A chosen one with no translation is
 * English; with none chosen, the browser's own.
 */
export function pickLanguage(chosen, preferred = []) {
    const code = primary(chosen);
    if (code && code !== 'auto') return LANGUAGES[code] ? code : FALLBACK;
    return preferred.map(primary).find((tag) => LANGUAGES[tag]) || FALLBACK;
}

const browser = () => (typeof window === 'undefined' ? [] : navigator.languages || []);

// what was chosen last: the sign-in screen is drawn before the engine says anything
function remembered() {
    try { return localStorage.getItem(STORAGE_KEY) || ''; } catch { return ''; }
}

let chosen = typeof window === 'undefined' ? FALLBACK : remembered();
let trying = '';
let current = pickLanguage(chosen, browser());
const listeners = new Set();

function settle() {
    const next = pickLanguage(trying || chosen, browser());
    if (typeof document !== 'undefined') document.documentElement.lang = next;
    if (next === current) return;
    current = next;
    listeners.forEach((listener) => listener());
}
settle();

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
