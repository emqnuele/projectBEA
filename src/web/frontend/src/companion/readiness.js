/**
 * Why she might be silent, deaf or invisible, as four things that can be checked.
 *
 * Nothing here guesses from the settings: the model and the voice are ready when
 * they have answered a test, the ears when something said aloud came back as
 * words, the body when the engine names one to draw.
 */
import { probeError } from '../lib/modelError.js';
import { said } from '../i18n/engine.js';
import { t } from '../i18n/index.js';

function reason(result) {
    const found = probeError(result.detail);
    return found ? `${found.title}. ${found.hint}` : [said(result.message), said(result.detail)].filter(Boolean).join(': ');
}

function tested(result, busy) {
    if (busy) return { state: 'checking' };
    if (!result) return { state: 'unknown' };
    return result.ok
        ? { state: 'ready', note: said(result.message) }
        : { state: 'broken', note: reason(result) };
}

function ears(items, blocked) {
    if (items.some((i) => i.who === 'you' && i.spoken && i.text)) return { state: 'ready', note: t('readiness.yourVoiceArrivedAsWords') };
    if (blocked) return { state: 'broken', note: blocked };
    return { state: 'unknown', note: t('readiness.holdTheMicrophoneAndSay') };
}

function body(kind) {
    if (!kind) return { state: 'checking' };
    return kind === 'none' ? { state: 'broken', note: t('readiness.thereIsNothingToDraw') } : { state: 'ready' };
}

export function readiness({ results = {}, busy = {}, items = [], blocked = null, companionBody, voiceOff = false }) {
    const rows = [
        { id: 'mind', label: t('common.thinking'), test: t('readiness.tryIt'), settings: 'engine', ...tested(results.mind, busy.mind) },
        { id: 'voice', label: t('common.talking'), test: t('readiness.tryIt'), settings: 'voice', ...tested(results.voice, busy.voice) },
        { id: 'ears', label: t('readiness.hearingYou'), settings: 'hearing', ...ears(items, blocked) },
        { id: 'body', label: t('readiness.beingSeen'), settings: 'stream', ...body(companionBody) },
    ];
    return voiceOff ? rows.filter((row) => row.id !== 'voice') : rows;
}
