import { platformLabel } from './memory.js';
import { clockTime } from './format.js';
import { t } from '../i18n/index.js';

/**
 * The feed, told as the turns it is made of.
 *
 * The engine stamps every event with the turn it belongs to, and says at both
 * ends of a turn what she is reading and what became of it. Pure: events in,
 * newest first, and what the Activity page draws out.
 */

/** What she did about something that reached her. */
export const VERDICTS = {
    react: { color: 'var(--flux-out)', get label() { return t('attentionFlux.wokeHer'); } },
    note: { color: 'var(--flux-in)', get label() { return t('attentionFlux.noted'); } },
    drop: { color: 'var(--flux-mute)', get label() { return t('attentionFlux.ignored'); } },
};

export const OUTCOMES = {
    live: { color: 'var(--vital)', get label() { return t('activity.outcomeLive'); } },
    answered: { color: 'var(--flux-out)', get label() { return t('activity.outcomeAnswered'); } },
    acted: { color: 'var(--flux-act)', get label() { return t('activity.outcomeActed'); } },
    silent: { color: 'var(--flux-mute)', get label() { return t('activity.outcomeSilent'); } },
    asleep: { color: 'var(--flux-mute)', get label() { return t('activity.outcomeAsleep'); } },
    unheard: { color: 'var(--flux-err)', get label() { return t('activity.outcomeUnheard'); } },
    failed: { color: 'var(--flux-err)', get label() { return t('activity.outcomeFailed'); } },
    cut: { color: 'var(--flux-mute)', get label() { return t('activity.outcomeCut'); } },
};

export const TURN_FILTERS = [
    { id: 'all', get label() { return t('activity.all'); }, match: () => true },
    { id: 'answered', get label() { return OUTCOMES.answered.label; }, match: (turn) => turn.outcome === 'answered' },
    { id: 'acted', get label() { return OUTCOMES.acted.label; }, match: (turn) => turn.outcome === 'acted' },
    { id: 'silent', get label() { return OUTCOMES.silent.label; }, match: (turn) => turn.outcome === 'silent' || turn.outcome === 'asleep' },
    {
        id: 'problems', get label() { return t('activity.problems'); },
        match: (turn) => ['failed', 'unheard'].includes(turn.outcome) || turn.steps.some((step) => step.kind === 'error'),
    },
];

const WHY = {
    'addressed:owner': () => t('activity.whyOwner'),
    'addressed:donation': () => t('activity.whyDonation'),
    'addressed:dm': () => t('activity.whyDm'),
    'addressed:whisper': () => t('activity.whyDm'),
    'addressed:mention': () => t('activity.whyMention'),
    'addressed:name': () => t('activity.whyName'),
    'addressed:reply': () => t('activity.whyFollowup'),
    'addressed:action': () => t('activity.whyAction'),
    followup: () => t('activity.whyFollowup'),
    room: () => t('activity.whyRoom'),
    name: () => t('activity.whyName'),
    friend: () => t('activity.whyFriend'),
    known: () => t('activity.whyKnown'),
    question: () => t('activity.whyQuestion'),
    silence: () => t('activity.whySilence'),
    cooldown: () => t('activity.whyCooldown'),
    quiet_hours: () => t('activity.whyQuietHours'),
};

/** What gave a line its pull, in words. One the engine adds later still says something. */
export function whyLabel(why) {
    if (WHY[why]) return WHY[why]();
    return why.startsWith('addressed:') ? t('activity.whyForHer') : why.replaceAll('_', ' ');
}

/** "voice:discord" as the place somebody knows it by. */
export function placeOf(surface = '') {
    const [first, second] = surface.split(':');
    if (first === 'game') return platformLabel('minecraft');
    return platformLabel(first === 'voice' && second ? second : first);
}

/** The engine writes "[ada] ciao" for the model: with the name beside it, once is enough. */
export function wordsOf({ who, text = '' }) {
    return who && text.startsWith(`[${who}]`) ? text.slice(who.length + 2).replace(/^:/, '').trim() : text;
}

const QUIET = new Set(['stay_silent', 'say_nothing']);

/** One event as something she did, or null when another line already tells it. */
export function stepOf(event) {
    const meta = event.metadata || {};
    const args = meta.arguments || {};
    const step = (kind, label, text) => ({ id: event.id, ts: event.timestamp, kind, label, text: text || '', event });
    if (event.source === 'attention' || event.source === 'cost' || event.source === 'tts' || event.category === 'input') return null;
    if (event.category === 'error') return step('error', meta.tool ? t('work.failed', { tool: meta.tool }) : '', meta.tool ? meta.result : event.message);
    if (event.category === 'thought') return step('thought', t('cn.thought'), event.message);
    if (event.category === 'output') return step('said', meta.written ? t('work.wroteOn', { platform: platformLabel('chat') }) : t('activity.saidOutLoud'), event.message);
    if (meta.held) return step('held', t('activity.heldBack'), args.text || args.message || meta.result);
    // the reason for a silence closes the turn, and a spoken line is its own event
    if (QUIET.has(meta.tool) || meta.tool === 'speak') return null;
    if (meta.tool === 'send_message') {
        if (args.platform === 'dashboard' || args.channel === 'dashboard') return null;
        return step('said', t('work.wroteOn', { platform: platformLabel(args.platform) }), args.text);
    }
    if (meta.tool) return step('tool', meta.tool.replaceAll('_', ' '), typeof meta.result === 'string' ? meta.result : '');
    return step('note', event.source, event.message);
}

// past this, a task the turn once started is living its own life
const AFTERMATH_S = 120;

/** Every turn in a newest-first feed, newest first, with what fell between them. */
export function turnsOf(events) {
    const turns = new Map();
    const judged = new Set();
    const out = [];
    const open = (event) => {
        const turn = {
            id: event.turn || event.id, start: event.timestamp, end: null, outcome: 'cut', purpose: '',
            read: [], steps: [], cost: null, ms: null, tokens: null, calls: null, reason: '', events: [], loose: false,
        };
        turns.set(turn.id, turn);
        out.push(turn);
        return turn;
    };
    const chronological = [...events].reverse();

    for (const event of chronological) {
        if (event.source !== 'attention') continue;
        const meta = event.metadata || {};
        for (const item of meta.read || meta.verdicts || []) judged.add(item.perception);
    }

    for (const event of chronological) {
        const meta = event.metadata || {};
        if (event.source === 'attention') {
            if (!meta.phase) continue;
            const before = out.at(-1);
            if (meta.outcome === 'asleep' && before?.outcome === 'asleep') {
                before.read.push(...meta.verdicts);
                before.end = event.timestamp;
                before.events.push(event);
                continue;
            }
            const turn = turns.get(event.turn) || open(event);
            turn.events.push(event);
            if (meta.phase === 'reading') {
                turn.purpose ||= meta.purpose || '';
                turn.read.push(...(meta.read || []));
            } else {
                Object.assign(turn, {
                    end: event.timestamp, outcome: meta.outcome, read: meta.verdicts || [], reason: meta.reason || '',
                    ms: meta.ms ?? null, tokens: meta.tokens ?? null, calls: meta.steps ?? null,
                });
            }
            continue;
        }
        let turn = event.turn ? turns.get(event.turn) : null;
        if (turn?.end && event.timestamp - turn.end > AFTERMATH_S) turn = null;
        if (event.source === 'cost' && turn) turn.cost = meta;
        const step = stepOf(event);
        if (turn) {
            turn.events.push(event);
            if (step) turn.steps.push(step);
        } else if (event.category === 'input' ? !judged.has(meta.perception) : step) {
            const alone = open({ ...event, turn: '' });
            Object.assign(alone, { loose: true, outcome: '', end: event.timestamp, events: [event], steps: step ? [step] : [] });
            if (!step) alone.read = [{ perception: event.id, who: meta.author || '', surface: event.source, text: event.message }];
        }
    }

    const told = out.filter((turn) => turn.outcome !== 'restarted').reverse();
    // only the last one can still be going: one with others after it was lost on the way
    const last = told.find((turn) => !turn.loose);
    if (last && last.end === null) last.outcome = 'live';
    return told;
}

/** The engine lists what she read by pull: here it is as it was said. */
export const inOrder = (read) => [...read].sort((a, b) => (a.ts || 0) - (b.ts || 0));

/** What each thing that reached her came to, oldest first, for the chart. */
export function verdictsOf(turns, limit) {
    const all = [];
    for (const turn of turns) {
        if (turn.loose) continue;
        all.unshift(...inOrder(turn.read).map((item) => ({ ...item, turn: turn.id, live: turn.outcome === 'live' })));
        if (all.length >= limit) break;
    }
    return all.slice(-limit);
}

export function tallyOf(verdicts) {
    const tally = { react: 0, note: 0, drop: 0 };
    for (const { reaction } of verdicts) if (reaction in tally) tally[reaction] += 1;
    return tally;
}

/** The middle of how long her answers took, in ms, or null with none to measure. */
export function typicalMs(turns) {
    const took = turns.filter((turn) => turn.outcome === 'answered' && turn.ms).map((turn) => turn.ms).sort((a, b) => a - b);
    if (!took.length) return null;
    const half = took.length >> 1;
    return took.length % 2 ? took[half] : (took[half - 1] + took[half]) / 2;
}

export function filterTurns(turns, filter, query = '') {
    const { match } = TURN_FILTERS.find((f) => f.id === filter) || TURN_FILTERS[0];
    const needle = query.trim().toLowerCase();
    return turns.filter((turn) => match(turn) && (!needle || [
        turn.reason,
        ...turn.read.flatMap((item) => [item.who, item.text, placeOf(item.surface)]),
        ...turn.steps.flatMap((step) => [step.label, step.text]),
    ].some((text) => text?.toLowerCase().includes(needle))));
}

/** A turn as plain text, to paste somewhere. */
export function turnText(turn) {
    const head = [clockTime(turn.start), OUTCOMES[turn.outcome]?.label].filter(Boolean).join('  ');
    return [
        head,
        ...turn.read.map((item) => `  < ${[placeOf(item.surface), item.who].filter(Boolean).join(' · ')}: ${wordsOf(item)}`),
        ...turn.steps.map((step) => `  > ${step.label ? `${step.label}: ` : ''}${step.text}`),
        ...(turn.reason ? [`  = ${turn.reason}`] : []),
    ].join('\n');
}

/** 2781 → "2.8s". */
export function seconds(ms) {
    if (ms === null || ms === undefined) return '—';
    return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)}s`;
}
