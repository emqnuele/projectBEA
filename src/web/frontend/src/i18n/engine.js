/**
 * The texts the engine sends, in the language of the interface.
 *
 * The settings, the voices and the first questions are described once, in the
 * engine, in English. A language file translates them under `engine`, by the
 * name each one has there, and whatever it leaves out is shown as it came.
 */
import { here } from './index.js';

const over = (thing, known, names) => {
    if (!known) return thing;
    const changed = names.filter((name) => thing[name] && known[name]).map((name) => [name, known[name]]);
    return { ...thing, ...Object.fromEntries(changed) };
};

/** A section of the settings, with its fields, as `/settings/{key}` describes it. */
export function sectionText(section) {
    const known = here('engine', 'settings', section.key);
    const shared = here('engine', 'settings', 'any');
    if (!known && !shared) return section;
    return {
        ...over(section, known, ['label', 'blurb']),
        settings: section.settings.map((setting) => {
            const field = known?.fields?.[setting.key] || shared?.fields?.[setting.key];
            return {
                ...over(setting, field, ['label', 'help']),
                derives: setting.derives?.map((d) => ({ ...d, label: field?.derives?.[d.key] || d.label })),
            };
        }),
    };
}

/** A choice of a select: the value stays what the config holds, only the word changes. */
export const optionText = (option) => here('engine', 'options', option) || option;

/** The name of a feeling: hers to use in English, ours to read. */
export const moodText = (mood) => here('engine', 'moods', mood) || mood;

/** The voice engines or the transcribers: `kind` is `voices` or `ears`. */
export function enginesText(kind, providers) {
    return providers.map((provider) => {
        const known = here('engine', kind, provider.id);
        return {
            ...over(provider, known, ['label', 'blurb']),
            ...(provider.knobs && {
                knobs: provider.knobs.map((knob) => over(knob, known?.knobs?.[knob.field], ['label', 'help'])),
            }),
        };
    });
}

/** The languages of a menu: each is written its own way, only "detect" is ours to say. */
export const languagesText = (languages) => languages.map((entry) => ({ ...entry, label: said(entry.label) }));

/** One thing she can be used for, and the voices it can have. */
export function presetText(preset) {
    const known = here('engine', 'presets', preset.key);
    return {
        ...over(preset, known, ['label', 'blurb']),
        voices: preset.voices.map((voice) => ({ ...voice, label: said(voice.label) })),
    };
}

/** One of the questions that make a character. */
export const questionText = (question) => over(question, here('engine', 'questions', question.key), ['label', 'help', 'placeholder']);

const readers = new Map();

/** A sentence with `{name}` in it, as what reads it back out of a finished one. */
function reader(sentence) {
    if (!readers.has(sentence)) {
        const names = [];
        const shape = sentence.split(/\{(\w+)\}/).map((part, index) => {
            if (index % 2 === 0) return part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
            names.push(part);
            return '(.+?)';
        }).join('');
        readers.set(sentence, { names, shape: new RegExp(`^${shape}$`, 's') });
    }
    return readers.get(sentence);
}

/**
 * A sentence the engine wrote, like why something was refused. These have no
 * name to look them up by, so the English itself is the key, with `{who}` where
 * a word changes. One nobody translated is shown in English.
 */
export function said(text) {
    const known = here('engine', 'said');
    if (!known || typeof text !== 'string') return text;
    if (known[text]) return known[text];
    for (const [sentence, translated] of Object.entries(known)) {
        if (!sentence.includes('{')) continue;
        const { names, shape } = reader(sentence);
        const found = shape.exec(text);
        if (found) return translated.replace(/\{(\w+)\}/g, (whole, name) => found[names.indexOf(name) + 1] ?? whole);
    }
    return text;
}
