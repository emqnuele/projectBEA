import { t } from '../i18n/index.js';

/**
 * What she did besides talking, pinned into the conversation where it happened.
 *
 * The engine already publishes every tool it runs. Only the ones from turns that
 * answered this screen are shown: what she does for another room is not part of
 * this conversation. Pure: events and bubbles in, what to draw under each out.
 */

const outcome = (meta) => (typeof meta.result === 'string' ? meta.result : '');

function describe(event) {
    const meta = event.metadata || {};
    const args = meta.arguments || {};
    if (!meta.tool) {
        return meta.tools ? { kind: 'lost', label: t('work.nobodyHeardThatTurn'), detail: meta.thought || event.message } : null;
    }
    if (event.category === 'error') {
        return { kind: 'lost', label: t('work.failed', { tool: meta.tool }), detail: outcome(meta) };
    }
    // sent back to her before it happened: nothing was written or done
    if (meta.held) return null;
    // her spoken lines are the bubbles themselves
    if (meta.tool === 'speak') return null;
    if (meta.tool === 'stay_silent' || meta.tool === 'say_nothing') {
        return args.reason ? { kind: 'quiet', label: t('work.whyNothingWasSaid'), detail: args.reason } : null;
    }
    if (meta.tool === 'send_message') {
        // what she writes here is a bubble already
        if (args.platform === 'dashboard' || args.channel === 'dashboard') return null;
        return { kind: 'sent', label: t('work.wroteOn', { platform: args.platform }), detail: args.text || '' };
    }
    return { kind: 'tool', label: t('work.used', { value: meta.tool.replaceAll('_', ' ') }), detail: outcome(meta) };
}

export function workOf(events) {
    return events
        .filter((e) => e.source === 'consciousness' && e.metadata?.page)
        .map((e) => {
            const what = describe(e);
            return what && { id: e.id, ts: e.timestamp, ...what };
        })
        .filter(Boolean)
        .sort((a, b) => a.ts - b.ts);
}

/** Each piece of work under the last bubble that came before it, by bubble key. */
export function placeWork(items, work) {
    const times = items.map((item) => Date.parse(item.ts) / 1000);
    const placed = new Map();
    for (const entry of work) {
        let at = -1;
        for (let i = 0; i < times.length; i += 1) {
            if (times[i] <= entry.ts) at = i;
        }
        // older than everything on screen: its moment is not being shown
        if (at < 0) continue;
        const { key } = items[at];
        placed.set(key, [...(placed.get(key) || []), entry]);
    }
    return placed;
}
