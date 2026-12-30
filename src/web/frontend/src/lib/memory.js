import { language, t } from '../i18n/index.js';

/**
 * The memory screens' logic that can be wrong without a browser: how a person
 * is found by any of their names, how the roster sorts, what a warmth reads as
 * and how a date goes in and out of a datetime field.
 */

export const PLATFORMS = {
    telegram: 'Telegram',
    discord: 'Discord',
    twitch: 'Twitch',
    minecraft: 'Minecraft',
    get chat() { return t('memory.dashboard'); },
    get ui() { return t('memory.dashboard'); },
    get voice() { return t('common.voice'); },
    youtube: 'YouTube',
    get named() { return t('memory.alias'); },
};

export function platformOf(identity = '') {
    const [platform] = String(identity).split(':');
    return platform || 'unknown';
}

export function platformLabel(platform = '') {
    return PLATFORMS[platform] || (platform ? platform[0].toUpperCase() + platform.slice(1) : t('memory.unknown'));
}

/** The platforms a card covers, each once, in the order first met. */
export function platformsOf(identities = []) {
    const out = [];
    for (const identity of identities) {
        const platform = platformOf(identity);
        // an alias is a name, not a place she meets them
        if (platform !== 'named' && !out.includes(platform)) out.push(platform);
    }
    return out;
}

export const SCOPES = {
    diary: { get label() { return t('memory.diary'); }, get one() { return t('memory.diaryPage'); }, get hint() { return t('memory.onePagePerSessionWritten'); } },
    conversation: { get label() { return t('memory.recaps'); }, get one() { return t('memory.recap'); }, get hint() { return t('memory.oneRecapPerConversation'); } },
    person: { get label() { return t('memory.notesOnPeople'); }, get one() { return t('memory.note'); }, get hint() { return t('memory.whatSheLearnedAboutSomeone'); } },
    note: { get label() { return t('memory.herOwnNotes'); }, get one() { return t('memory.noteOfHers'); }, get hint() { return t('memory.whatSheWroteDownOn'); } },
    moment: { get label() { return t('memory.duringTheDay'); }, get one() { return t('memory.moment'); }, get hint() { return t('memory.whatSheWentOver'); } },
    event: { get label() { return t('memory.howItWent'); }, get one() { return t('memory.eventEnding'); }, get hint() { return t('memory.whatHadADay'); } },
    matter: { get label() { return t('memory.howItEnded'); }, get one() { return t('memory.ending'); }, get hint() { return t('memory.whatWasOpenWithSomebody'); } },
};

/** The kinds you can write by hand: a stretch of the day and an ending are only ever hers. */
const HERS_ALONE = ['moment', 'event', 'matter'];
export const WRITABLE_SCOPES = Object.fromEntries(Object.entries(SCOPES).filter(([value]) => !HERS_ALONE.includes(value)));

/** Starred by hand, or by her for a day like few others. */
export const isStarred = (item) => item.importance >= 0.95;

/** How often something she means to do comes round again, in the engine's own words. */
export const REPEATS = [
    { value: '', get label() { return t('memory.once'); } },
    { value: 'daily', get label() { return t('memory.everyDay'); } },
    { value: 'weekdays', get label() { return t('memory.everyWeekday'); } },
    { value: 'weekly', get label() { return t('memory.everyWeek'); } },
];

export function repeatLabel(value) {
    return REPEATS.find((r) => r.value === (value || ''))?.label || value;
}

export function scopeLabel(scope) {
    return SCOPES[scope]?.one || scope || t('memory.oneMemory');
}

/**
 * How the owner can say where she stands with someone. The engine never shows
 * the number, only words, so the dashboard sets it in words too.
 */
export const WARMTH_CHOICES = [
    { get label() { return t('memory.cold'); }, value: -0.8 },
    { get label() { return t('memory.cool'); }, value: -0.4 },
    { get label() { return t('memory.neutral'); }, value: 0 },
    { get label() { return t('memory.warm'); }, value: 0.4 },
    { get label() { return t('memory.veryWarm'); }, value: 0.8 },
];

/** Every word must be found in a name, an account, the attitude or a fact. */
export function matchesPerson(person, query) {
    const words = String(query || '').trim().toLowerCase().split(/\s+/).filter(Boolean);
    if (words.length === 0) return true;
    const text = [
        person.name, ...(person.names || []), ...(person.identities || []),
        person.attitude, person.reason, ...(person.facts || []),
    ].filter(Boolean).join(' ').toLowerCase();
    return words.every((word) => text.includes(word));
}

export const PEOPLE_SORTS = {
    recent: { get label() { return t('memory.recentlyUpdated'); }, compare: (a, b) => (b.last_updated || 0) - (a.last_updated || 0) },
    name: { get label() { return t('common.name'); }, compare: (a, b) => String(a.name).localeCompare(String(b.name), undefined, { sensitivity: 'base' }) },
    facts: { get label() { return t('memory.mostKnown'); }, compare: (a, b) => (b.facts?.length || 0) - (a.facts?.length || 0) },
};

export function sortPeople(people, by = 'recent') {
    const sort = PEOPLE_SORTS[by] || PEOPLE_SORTS.recent;
    return [...people].sort(sort.compare);
}

const ROSTER_VALUE = {
    name: (e) => String(e.name || e.identity).toLowerCase(),
    platform: (e) => e.platform || '',
    message_count: (e) => e.message_count || 0,
    session_count: (e) => e.session_count || 0,
    last_seen: (e) => e.last_seen || 0,
};

/** Sorted on a column, then by last seen so equal rows keep a stable order. */
export function sortRoster(rows, key = 'last_seen', direction = 'desc') {
    const value = ROSTER_VALUE[key] || ROSTER_VALUE.last_seen;
    const sign = direction === 'asc' ? 1 : -1;
    return [...rows].sort((a, b) => {
        const x = value(a);
        const y = value(b);
        if (x < y) return -sign;
        if (x > y) return sign;
        return (b.last_seen || 0) - (a.last_seen || 0);
    });
}

export function filterRoster(rows, { query = '', platform = 'all', only = 'all' } = {}) {
    const needle = query.trim().toLowerCase();
    return rows.filter((e) => {
        if (platform !== 'all' && e.platform !== platform) return false;
        if (only === 'card' && !e.person_id) return false;
        if (only === 'stranger' && e.person_id) return false;
        if (only === 'noticed' && !e.marked) return false;
        if (!needle) return true;
        return String(e.name || '').toLowerCase().includes(needle) || e.identity.toLowerCase().includes(needle);
    });
}

/** Epoch seconds → the value a `datetime-local` input wants, in local time. */
export function toLocalInput(seconds) {
    if (!seconds) return '';
    const d = new Date(seconds * 1000);
    const pad = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function fromLocalInput(value) {
    if (!value) return null;
    const ms = new Date(value).getTime();
    return Number.isNaN(ms) ? null : ms / 1000;
}

/** Items with a timestamp, grouped by local day, newest day first. */
export function byDay(items, key = 'created_at') {
    const groups = new Map();
    for (const item of items) {
        const seconds = item[key];
        const day = seconds ? new Date(seconds * 1000).toDateString() : t('memory.undated');
        if (!groups.has(day)) groups.set(day, []);
        groups.get(day).push(item);
    }
    return [...groups.entries()].map(([day, list]) => ({ day, items: list }));
}

/** The initials a card's avatar shows: two letters at most, from up to two words. */
export function initials(name = '') {
    const words = String(name).replace(/[^\p{L}\p{N}\s]/gu, ' ').trim().split(/\s+/).filter(Boolean);
    if (words.length === 0) return '?';
    if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
    return (words[0][0] + words[1][0]).toUpperCase();
}

const RELATIVE = [
    [3600, 'minute', 60],
    [86400, 'hour', 3600],
    [604800, 'day', 86400],
    [2629800, 'week', 604800],
];

/** Past or future, as "in 2 hours" or "3 days ago": a due date is usually ahead. */
export function fromNow(seconds, now = Date.now() / 1000) {
    if (!seconds) return '';
    const delta = seconds - now;
    const size = Math.abs(delta);
    if (size < 45) return t('format.now');
    const rtf = new Intl.RelativeTimeFormat(language(), { numeric: 'auto' });
    for (const [limit, unit, divisor] of RELATIVE) {
        if (size < limit) return rtf.format(Math.round(delta / divisor), unit);
    }
    return rtf.format(Math.round(delta / 2629800), 'month');
}
