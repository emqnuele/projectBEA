import { locale, t } from '../i18n/index.js';

// the engine keeps hours, and days begin at the owner's midnight: the folding happens here

export const RANGES = [
    { value: 'day', get label() { return t('usage.n24Hours'); }, hours: 24, slots: 24 },
    // an hour over, for the night the clocks go back
    { value: 'week', get label() { return t('usage.n7Days'); }, hours: 7 * 24 + 1, slots: 7 },
    { value: 'month', get label() { return t('usage.n30Days'); }, hours: 30 * 24 + 1, slots: 30 },
];

const PURPOSES = {
    get call() { return t('usage.voiceCalls'); },
    get dashboard() { return t('usage.talkingToYouHere'); },
    get discord() { return t('usage.discordChat'); },
    telegram: 'Telegram',
    get twitch() { return t('usage.twitchChat'); },
    get youtube() { return t('usage.youtubeChat'); },
    minecraft: 'Minecraft',
    get screen() { return t('usage.watchingYourScreen'); },
    get director() { return t('usage.runningTheStream'); },
    get donation() { return t('common.donations'); },
    get initiative() { return t('usage.speakingUpOnHerOwn'); },
    get web() { return t('usage.readingTheWeb'); },
    get dream() { return t('usage.dreamingAndDiary'); },
    get people() { return t('usage.rememberingPeople'); },
    get day() { return t('usage.goingOverTheDay'); },
    get handoff() { return t('usage.summingUpOldConversation'); },
    get upkeep() { return t('usage.startingUp'); },
    get other() { return t('usage.checksAndSetup'); },
};

export const purposeLabel = (purpose) => PURPOSES[purpose] || purpose;

/** What filled the prompts, the biggest first. The engine estimates all but the total. */
export const CONTENTS = [
    { key: 'instructions_tokens', get name() { return t('usage.whoSheIsAndHow'); } },
    { key: 'tools_tokens', get name() { return t('usage.theThingsSheCanDo'); } },
    { key: 'briefing_tokens', get name() { return t('usage.memoriesAndWhatIsGoing'); } },
];

export function contentsOf(rows) {
    const sum = (key) => rows.reduce((total, row) => total + (row[key] || 0), 0);
    const known = CONTENTS.map(({ key, name }) => ({ name, total: sum(key) }));
    const rest = sum('prompt_tokens') - known.reduce((total, part) => total + part.total, 0);
    return [...known, { name: t('usage.theConversationSoFar'), total: Math.max(0, rest) }]
        .filter((part) => part.total > 0)
        .sort((a, b) => b.total - a.total);
}

const TOOLS = {
    get speak() { return t('usage.spoke'); },
    get send_message() { return t('usage.wroteAMessage'); },
    get react() { return t('usage.reacted'); },
    get stay_silent() { return t('usage.stayedSilent'); },
};

/** The tools of a job as one phrase: "wrote a message, web search (3 times)". */
export function didLabel(names) {
    const counts = new Map();
    for (const name of names) counts.set(name, (counts.get(name) || 0) + 1);
    return [...counts].map(([name, times]) => {
        const label = TOOLS[name] || name.replaceAll('_', ' ');
        return times > 1 ? t('usage.times', { label, times }) : label;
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
    return `$${dollars.toLocaleString(locale(), { minimumFractionDigits: 2, maximumFractionDigits: digits })}`;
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
        return date.toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit' });
    }
    return date.toLocaleDateString(locale(), long
        ? { weekday: 'short', day: 'numeric', month: 'short' }
        : { day: 'numeric', month: 'short' });
}
