// the engine keeps hours, and days begin at the owner's midnight: the folding happens here

export const RANGES = [
    { value: 'day', label: '24 hours', hours: 24, slots: 24 },
    // an hour over, for the night the clocks go back
    { value: 'week', label: '7 days', hours: 7 * 24 + 1, slots: 7 },
    { value: 'month', label: '30 days', hours: 30 * 24 + 1, slots: 30 },
];

const PURPOSES = {
    call: 'Voice calls',
    dashboard: 'Talking to you here',
    discord: 'Discord chat',
    telegram: 'Telegram',
    twitch: 'Twitch chat',
    youtube: 'YouTube chat',
    minecraft: 'Minecraft',
    screen: 'Watching your screen',
    director: 'Running the stream',
    donation: 'Donations',
    initiative: 'Speaking up on her own',
    web: 'Reading the web',
    dream: 'Dreaming and diary',
    people: 'Remembering people',
    handoff: 'Summing up old conversation',
    upkeep: 'Starting up',
    other: 'Checks and setup',
};

export const purposeLabel = (purpose) => PURPOSES[purpose] || purpose;

/** What filled the prompts, the biggest first. The engine estimates all but the total. */
export const CONTENTS = [
    { key: 'instructions_tokens', name: 'Who she is and how she works' },
    { key: 'tools_tokens', name: 'The things she can do' },
    { key: 'briefing_tokens', name: 'Memories and what is going on' },
];

export function contentsOf(rows) {
    const sum = (key) => rows.reduce((total, row) => total + (row[key] || 0), 0);
    const known = CONTENTS.map(({ key, name }) => ({ name, total: sum(key) }));
    const rest = sum('prompt_tokens') - known.reduce((total, part) => total + part.total, 0);
    return [...known, { name: 'The conversation so far', total: Math.max(0, rest) }]
        .filter((part) => part.total > 0)
        .sort((a, b) => b.total - a.total);
}

const TOOLS = {
    speak: 'spoke',
    send_message: 'wrote a message',
    react: 'reacted',
    stay_silent: 'stayed silent',
};

/** The tools of a job as one phrase: "wrote a message, web search (3 times)". */
export function didLabel(names) {
    const counts = new Map();
    for (const name of names) counts.set(name, (counts.get(name) || 0) + 1);
    return [...counts].map(([name, times]) => {
        const label = TOOLS[name] || name.replaceAll('_', ' ');
        return times > 1 ? `${label} (${times} times)` : label;
    }).join(', ');
}

export const rangeOf = (value) => RANGES.find((range) => range.value === value) || RANGES[0];

const HOUR = 3600;

const blank = () => ({ calls: 0, fresh: 0, cached: 0, written: 0, total: 0, cost: 0, priced: 0 });

function add(into, row) {
    const cached = Math.min(row.cached_tokens, row.prompt_tokens);
    into.calls += row.calls;
    into.cached += cached;
    into.fresh += row.prompt_tokens - cached;
    into.written += row.completion_tokens;
    into.total += row.prompt_tokens + row.completion_tokens;
    into.cost += row.cost || 0;
    into.priced += row.priced_calls || 0;
    return into;
}

/** When each bar of the chart starts, in seconds, oldest first. */
export function slotStarts(range, now) {
    if (range.value === 'day') {
        const last = Math.floor(now / HOUR) * HOUR;
        return Array.from({ length: range.slots }, (_, i) => last - (range.slots - 1 - i) * HOUR);
    }
    return Array.from({ length: range.slots }, (_, i) => {
        const day = new Date(now * 1000);
        day.setHours(0, 0, 0, 0);
        day.setDate(day.getDate() - (range.slots - 1 - i));
        return day.getTime() / 1000;
    });
}

/** Only what the chart covers: the engine answers in whole hours and may send one more. */
export function within(rows, range, now) {
    const [first] = slotStarts(range, now);
    return rows.filter((row) => row.hour >= first);
}

export function slotsOf(rows, range, now) {
    const slots = slotStarts(range, now).map((start) => ({ start, ...blank() }));
    for (const row of rows) {
        const slot = slots.findLast((candidate) => candidate.start <= row.hour);
        if (slot) add(slot, row);
    }
    return slots;
}

export function groupBy(rows, field) {
    const groups = new Map();
    for (const row of rows) {
        const name = row[field];
        if (!groups.has(name)) groups.set(name, { name, ...blank() });
        add(groups.get(name), row);
    }
    return [...groups.values()].sort((a, b) => b.total - a.total || b.calls - a.calls);
}

/** Dollars, with enough digits that a single call is not "$0.00". */
export function money(dollars) {
    if (dollars > 0 && dollars < 0.0001) return '<$0.0001';
    const digits = dollars > 0 && dollars < 1 ? 4 : 2;
    return `$${dollars.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: digits })}`;
}

export const totalOf = (rows) => rows.reduce(add, blank());

/** The round number the axis ends at. */
export function ceiling(value) {
    if (value <= 0) return 0;
    const unit = 10 ** Math.floor(Math.log10(value));
    return [1, 2, 4, 5, 10].map((step) => step * unit).find((step) => step >= value);
}

export function slotLabel(start, range, long = false) {
    const date = new Date(start * 1000);
    if (range.value === 'day') {
        return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    }
    return date.toLocaleDateString([], long
        ? { weekday: 'short', day: 'numeric', month: 'short' }
        : { day: 'numeric', month: 'short' });
}
