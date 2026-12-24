import { modelError } from './modelError.js';

const PLACES = {
    discord: 'Discord', telegram: 'Telegram', twitch: 'Twitch', youtube: 'YouTube', minecraft: 'Minecraft', donation: 'Donations',
};

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

const listed = (parts) => (parts.length < 2
    ? parts.join('')
    : `${parts.slice(0, -1).join(', ')} and ${parts.at(-1)}`);

/** How many things a dream left her with. */
export function kept({ counts }) {
    return counts.facts + counts.self_facts + counts.hot_facts + counts.recaps + counts.pages
        + (counts.matters || 0);
}

/** How full its moon is, from 0 to 1: the more she kept, the fuller. */
export function fullness(dream) {
    const n = kept(dream);
    if (!n) return 0;
    if (n < 3) return 0.25;
    if (n < 6) return 0.5;
    return n < 10 ? 0.75 : 1;
}

/** What went wrong, in words, for an error the engine wrote down. */
export function trouble(error = '') {
    return modelError(error)?.title || error;
}

/** What a dream did with something open between her and somebody. */
const MATTER_WORDS = { opened: 'left open', moved: 'still open', closed: 'settled', lapsed: 'let go' };

/** The name a dream goes by in a list. */
export function titleOf(dream) {
    if (dream.status === 'running') return 'Dreaming now';
    if (dream.titles.length) {
        const more = dream.titles.length - 1;
        return more ? `${dream.titles[0]}, and ${more} more` : dream.titles[0];
    }
    if (dream.status === 'failed') return 'She could not dream';
    if (dream.status === 'woken') return 'Woken up early';
    if (dream.status === 'interrupted') return 'Cut short';
    return dream.counts.failed ? 'Nothing she could make sense of' : 'Nothing new';
}

/** One or two sentences on what it came to. */
export function summaryOf(dream) {
    const { counts } = dream;
    const read = counts.sittings ? `She went back over ${plural(counts.sittings, 'conversation')}` : '';
    const things = [
        counts.facts && plural(counts.facts, 'thing about people', 'things about people'),
        counts.self_facts && plural(counts.self_facts, 'thing about herself', 'things about herself'),
        counts.hot_facts && plural(counts.hot_facts, 'thing for the next few days', 'things for the next few days'),
        counts.matters && plural(counts.matters, 'change to what is open with people', 'changes to what is open with people'),
        counts.recaps && `where ${plural(counts.recaps, 'chat')} left off`,
        counts.pages && plural(counts.pages, 'diary page'),
    ].filter(Boolean);
    const came = things.length ? `kept ${listed(things)}` : '';

    if (dream.status === 'running') return read ? `${read} so far.` : 'She has just fallen asleep.';
    if (dream.status === 'failed') return `The dream did not finish: ${trouble(dream.error) || 'no reason was given'}.`;

    if (dream.status === 'woken' || dream.status === 'interrupted') {
        return [
            dream.status === 'woken' ? 'You woke her before she finished.' : 'The dream was cut short.',
            came && `She had already ${came}.`,
            'Whatever she had not got to waits for her next dream.',
        ].filter(Boolean).join(' ');
    }

    let said;
    if (!read) said = 'Nothing had been said since her last dream, so there was nothing to go back over.';
    else if (came) said = `${read} and ${came}.`;
    else if (counts.failed === counts.sittings) said = `${read} but could not make sense of it.`;
    else said = `${read} and found nothing worth keeping.`;

    if (counts.failed && counts.failed < counts.sittings) said += ` ${counts.failed} of them did not go through.`;
    return said;
}

const WHY = {
    night: 'It was her usual hour',
    asked: 'You put her to sleep',
    herself: 'She went to sleep on her own',
    late: 'She made up for a night this computer was off',
};

export function whyOf({ trigger, reason }) {
    const why = WHY[trigger] || '';
    return why && reason && trigger === 'herself' ? `${why}: ${reason}` : why;
}

/** "telegram:55" and who was in it, as a person would name the place. */
export function placeName(key, people = []) {
    const platform = key.split(':')[0];
    const place = platform === 'stage' ? 'The live room' : PLACES[platform] || key;
    return people.length ? `${place} with ${listed(people.slice(0, 4))}` : place;
}

/** The steps of one dream, gathered into what she concluded. */
export function conclusions(steps) {
    const of = (kind) => steps.filter((s) => s.kind === kind).map((s) => s.data);
    const last = (kind) => of(kind).at(-1);

    const people = new Map();
    for (const p of of('person')) {
        const id = p.card || p.name.toLowerCase();
        const was = people.get(id) || { name: p.name, card: p.card, newCard: false, learned: [], forgot: [], attitude: '', attitudeWas: '' };
        people.set(id, {
            ...was,
            newCard: was.newCard || Boolean(p.new_card),
            learned: [...was.learned, ...(p.learned || [])],
            forgot: [...was.forgot, ...(p.forgot || [])],
            attitude: p.attitude || was.attitude,
            attitudeWas: was.attitudeWas || p.attitude_was || '',
        });
    }

    const sittings = of('reading').map((r) => {
        const mine = (kind) => of(kind).filter((d) => d.session === r.session);
        const failed = mine('unusable')[0];
        return {
            id: r.session,
            lines: r.lines,
            from: r.from_ts,
            to: r.to_ts,
            leftOut: r.left_out || 0,
            title: mine('title')[0]?.title || '',
            rooms: r.rooms.map((room) => ({
                key: room.key,
                name: placeName(room.key, room.with),
                recap: mine('recap').find((d) => d.key === room.key)?.text || '',
            })),
            // the model names the rooms itself, and may get one wrong: what it said still shows
            strays: mine('recap').filter((d) => !r.rooms.some((room) => room.key === d.key)).map((d) => d.text),
            page: mine('page')[0]?.text || '',
            trouble: failed ? { why: trouble(failed.why), givenUp: failed.given_up } : null,
        };
    });

    return {
        carry: last('carry_over')?.text || '',
        people: [...people.values()],
        herself: of('self_fact').filter((d) => d.new).map((d) => d.text),
        knew: of('self_fact').filter((d) => !d.new).map((d) => d.text),
        profile: of('profile'),
        soon: of('hot_fact'),
        matters: of('matter').filter((d) => MATTER_WORDS[d.change])
            .map((d) => ({ ...d, said: MATTER_WORDS[d.change] })),
        morning: last('morning')?.facts || [],
        sittings,
    };
}

const READ_KEY = 'bea.dreams.read';

export function lastRead() {
    try { return Number(localStorage.getItem(READ_KEY)) || 0; } catch { return 0; }
}

export function markRead(id) {
    try { localStorage.setItem(READ_KEY, String(Math.max(id, lastRead()))); } catch { /* private window: it asks again */ }
}

/** Worth interrupting somebody's morning for: it ended, and something came of it. */
export function isNews(dream, read) {
    return Boolean(dream) && dream.id > read && dream.status !== 'running'
        && (kept(dream) > 0 || dream.status === 'failed' || dream.counts.failed > 0);
}
