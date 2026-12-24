import { t } from '../i18n/index.js';

/**
 * The dashboard's side of how a voice is written down.
 *
 * A blend is `af_heart:60+af_bella:40` in the same field as a plain voice, a
 * style is a handful of numbers whose neutral is the schema's default, and a
 * pronunciation is `written=said`. The engine reads the same three.
 */

export const MAX_PARTS = 4;

/** `[{ id, share }]`, shares in percent. A voice alone is a blend of one. */
export function readBlend(spec) {
    const parts = String(spec || '').split('+').map((piece) => {
        const [id, weight = ''] = piece.split(':');
        const share = weight.trim() === '' ? 1 : Number(weight);
        return { id: id.trim(), share: Number.isFinite(share) ? share : 1 };
    }).filter(({ id, share }) => id && share > 0).slice(0, MAX_PARTS);
    const total = parts.reduce((sum, { share }) => sum + share, 0);
    return parts.map(({ id, share }) => ({ id, share: (share / total) * 100 }));
}

/** Back to the one field. One voice left is written as a plain voice. */
export function writeBlend(parts) {
    const kept = parts.filter(({ id, share }) => id && share > 0);
    if (kept.length <= 1) return kept[0]?.id ?? parts[0]?.id ?? '';
    return kept.map(({ id, share }) => `${id}:${Math.max(1, Math.round(share))}`).join('+');
}

/** Moves one voice's share, and lets the others keep their proportions in what is left. */
export function shiftShare(parts, index, share) {
    const wanted = Math.min(Math.max(share, 0), 100);
    const others = parts.reduce((sum, part, i) => (i === index ? sum : sum + part.share), 0);
    return parts.map((part, i) => {
        if (i === index) return { ...part, share: wanted };
        const portion = others > 0 ? part.share / others : 1 / Math.max(1, parts.length - 1);
        return { ...part, share: (100 - wanted) * portion };
    });
}

/** The sliders of a style: what is a number, in the order the engine declares it. */
export const dials = (settings) => settings.filter((s) => s.type === 'float');

/** Which preset these values are, `natural` when all are neutral, or null for one of your own. */
export function presetOf(values, presets, settings) {
    const neutral = dials(settings);
    const matches = (preset) => neutral.every(({ key, default: rest }) =>
        Math.abs(Number(values?.[key] ?? rest) - Number(preset[key] ?? rest)) < 1e-6);
    return Object.keys(presets).find((name) => matches(presets[name])) ?? null;
}

/** The values a preset sets: every dial, so nothing of the last one is left behind. */
export const dialsOf = (preset, settings) =>
    Object.fromEntries(dials(settings).map(({ key, default: rest }) => [key, preset[key] ?? rest]));

/** `["GG=gi gi"]`, as rows to edit. */
export function readPairs(entries) {
    return (Array.isArray(entries) ? entries : []).map((entry) => {
        const at = String(entry).indexOf('=');
        return at < 0
            ? { from: String(entry), to: '' }
            : { from: entry.slice(0, at), to: entry.slice(at + 1) };
    });
}

export const writePairs = (rows) => rows.map(({ from, to }) => `${from}=${to}`);

/** What it costs to choose this engine, as the few words a card has room for. */
export function engineTraits(engine) {
    const count = engine.languages.length;
    return [
        engine.any_language ? t('voice.anyLanguage') : t('voice.languages', { count }),
        engine.multilingual ? t('voice.oneVoiceForAllOf') : null,
        engine.megabytes ? t('voice.mbOnce', { megabytes: engine.megabytes }) : null,
        engine.needs_key ? t('voice.needsAKey') : null,
    ].filter(Boolean);
}

/** The same for an engine that listens. */
export function earTraits(engine) {
    const count = engine.languages.length;
    return [
        engine.any_language ? t('voice.anyLanguage') : t('voice.languages', { count }),
        engine.vocabulary ? t('voice.listensForNames') : null,
        engine.megabytes ? t('voice.mbOnce', { megabytes: engine.megabytes }) : null,
        engine.needs_key ? t('voice.needsAKey') : null,
    ].filter(Boolean);
}

/** Whether she can be tried right now, and what to say about it. */
export function earsState({ status }, chosen) {
    const say = (ready, tone, text) => ({ ready, tone, text });
    if (!status) return say(false, 'off', () => t('voice.sheHasNoEarsYet'));
    if (status.loading) {
        return say(true, 'busy', (labelOf) => t('voice.isGettingReadyUntilThen', { loading: labelOf(status.loading), provider: labelOf(status.provider) }));
    }
    if (status.error) return say(true, 'bad', (labelOf) => t('voice.stillOn', { provider: labelOf(status.provider), error: status.error }));
    if (!status.loaded) return say(false, 'bad', () => status.last_error || t('voice.itCouldNotBeLoaded'));
    if (chosen !== status.provider) return say(true, 'good', (labelOf) => t('voice.isListeningSaveToChange', { provider: labelOf(status.provider) }));
    if (status.last_error) return say(true, 'bad', () => status.last_error);
    return say(true, 'good', (labelOf) => t('voice.isListening', { provider: labelOf(status.provider) }));
}

/** `["en=kokoro/af_heart"]`, as who speaks each language. */
export const readCast = (entries) => readPairs(entries).map(({ from, to }) => {
    const at = to.indexOf('/');
    return at < 0 ? { language: from, engine: to, voice: '' } : { language: from, engine: to.slice(0, at), voice: to.slice(at + 1) };
});

export const writeCast = (rows) => rows.map(({ language, engine, voice }) => `${language}=${engine}/${voice}`);

/** The voices an engine has for a language, best first: its own, then the ones that speak them all. */
export const voicesFor = (engine, language) => (engine ? [
    ...engine.voices.filter((v) => v.language === language),
    ...engine.voices.filter((v) => v.language === 'auto' || (engine.multilingual && v.language !== language)),
] : []);

/** How long a tried engine took, out of the slowest of its kind: what its bar shows. */
export const barOf = (result, results) => {
    const slowest = Math.max(...results.filter((r) => r.kind === result.kind && !r.error).map((r) => r.ms), 1);
    return result.error ? 0 : Math.max(0.02, result.ms / slowest);
};

/** What there is to say about a tried engine, next to its time. */
export function verdictOf(result) {
    if (result.error) return result.error;
    if (result.kind === 'voice') {
        return result.pace >= 1 ? t('voice.fasterThanSheTalks', { pace: result.pace }) : t('voice.slowerThanSheTalks');
    }
    return result.right >= 0.995 ? t('voice.everyWordRight') : t('voice.right', { value: Math.round(result.right * 100) });
}
