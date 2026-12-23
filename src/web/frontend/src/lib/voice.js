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

export function readPronunciations(entries) {
    return (Array.isArray(entries) ? entries : []).map((entry) => {
        const at = String(entry).indexOf('=');
        return at < 0
            ? { written: String(entry), said: '' }
            : { written: entry.slice(0, at), said: entry.slice(at + 1) };
    });
}

export const writePronunciations = (rows) => rows.map(({ written, said }) => `${written}=${said}`);

/** What it costs to choose this engine, as the few words a card has room for. */
export function engineTraits(engine) {
    const count = engine.languages.length;
    return [
        engine.any_language ? 'any language' : `${count} ${count === 1 ? 'language' : 'languages'}`,
        engine.multilingual ? 'one voice for all of them' : null,
        engine.megabytes ? `${engine.megabytes} MB once` : null,
        engine.needs_key ? 'needs a key' : null,
    ].filter(Boolean);
}
