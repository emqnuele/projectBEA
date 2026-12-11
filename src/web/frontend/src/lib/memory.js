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
    chat: 'Dashboard',
    ui: 'Dashboard',
    voice: 'Voice',
    youtube: 'YouTube',
};

export function platformOf(identity = '') {
    const [platform] = String(identity).split(':');
    return platform || 'unknown';
}

export function platformLabel(platform = '') {
    return PLATFORMS[platform] || (platform ? platform[0].toUpperCase() + platform.slice(1) : 'Unknown');
}

/** The platforms a card covers, each once, in the order first met. */
export function platformsOf(identities = []) {
    const out = [];
    for (const identity of identities) {
        const platform = platformOf(identity);
        if (!out.includes(platform)) out.push(platform);
    }
    return out;
}

export const SCOPES = {
    diary: { label: 'Diary', one: 'diary page', hint: 'One page per session, written while she dreams' },
    conversation: { label: 'Recaps', one: 'recap', hint: 'One recap per conversation' },
    person: { label: 'Notes on people', one: 'note', hint: 'What she learned about someone, card or not' },
};

export function scopeLabel(scope) {
    return SCOPES[scope]?.one || scope || 'memory';
}

/** -1 … 1 as words and a position on a bar, 0 … 100. */
export function warmthReading(warmth = 0) {
    const w = Math.max(-1, Math.min(1, Number(warmth) || 0));
    const label =
        w <= -0.6 ? 'Cold' :
        w <= -0.2 ? 'Cool' :
        w < 0.2 ? 'Neutral' :
        w < 0.6 ? 'Warm' : 'Very warm';
    return { value: w, label, percent: Math.round((w + 1) * 50) };
}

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
    recent: { label: 'Recently updated', compare: (a, b) => (b.last_updated || 0) - (a.last_updated || 0) },
    name: { label: 'Name', compare: (a, b) => String(a.name).localeCompare(String(b.name), undefined, { sensitivity: 'base' }) },
    facts: { label: 'Most known', compare: (a, b) => (b.facts?.length || 0) - (a.facts?.length || 0) },
    warmth: { label: 'Warmest', compare: (a, b) => (b.warmth || 0) - (a.warmth || 0) },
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
        const day = seconds ? new Date(seconds * 1000).toDateString() : 'Undated';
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
