import { t } from '../i18n/index.js';

/** The voice studio's bookkeeping: what a take was made of, and what it looks like. Pure, so node can test it. */

export const MAX_TAKES = 8;
const HEADER = 44;

/** The settings that change how she sounds, of everything on the page. */
export function voiceSettings(config, providers) {
    const names = new Set(['tts_provider', 'language', 'voice']);
    providers.forEach((p) => [p.voice_field, p.key_field, p.url_field, ...p.knobs.map((k) => k.field)]
        .forEach((name) => name && names.add(name)));
    // a secret already stored is not on the page, and leaving it out keeps it
    return Object.fromEntries([...names].filter((name) => config[name] !== undefined && config[name] !== null)
        .map((name) => [name, config[name]]));
}

/** What taking these settings back would change, as `[field, value]` pairs. */
export const restored = (config, settings) => Object.entries(settings)
    .filter(([name, value]) => JSON.stringify(config[name]) !== JSON.stringify(value));

/** Who is talking in a take, in the words of the page. */
export function castOf(settings, providers, voiceName) {
    const engine = providers.find((p) => p.id === settings.tts_provider);
    if (!engine) return { engine: settings.tts_provider || '', voice: '' };
    const id = String(settings[engine.voice_field] || '');
    const names = id.split('+').map((part) => {
        const [voice] = part.split(':');
        return engine.voices.find((v) => v.id === voice)?.label || voiceName?.(voice) || voice;
    });
    return { engine: engine.label, voice: names.filter(Boolean).join(' + ') };
}

/** The loudest sample of each of `count` slices, 0 to 1, from a 16-bit mono wav. */
export function peaksOf(bytes, count) {
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const samples = Math.max(0, Math.floor((bytes.byteLength - HEADER) / 2));
    const peaks = new Array(count).fill(0);
    // every sample of a long take is far more than a bar has pixels for
    const step = Math.max(1, Math.floor(samples / (count * 200)));
    for (let i = 0; i < samples; i += step) {
        const bar = Math.min(count - 1, Math.floor((i / samples) * count));
        const level = Math.abs(view.getInt16(HEADER + i * 2, true)) / 32768;
        if (level > peaks[bar]) peaks[bar] = level;
    }
    const top = Math.max(...peaks, 0.05);
    return peaks.map((peak) => peak / top);
}

/** How long she had to wait for it, next to how long it lasts. */
export function paceOf({ seconds, ms }) {
    const times = ms > 0 ? (seconds * 1000) / ms : 0;
    const spent = ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
    return times >= 1.05
        ? t('takes.forSOfVoiceFaster', { spent, value: seconds.toFixed(1), value2: times < 10 ? times.toFixed(1) : Math.round(times) })
        : t('takes.forSOfVoiceToo', { spent, value: seconds.toFixed(1) });
}
