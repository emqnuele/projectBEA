import { modelError } from './modelError.js';
import { listed, t } from '../i18n/index.js';

const PLACES = {
    discord: 'Discord', telegram: 'Telegram', twitch: 'Twitch', youtube: 'YouTube', minecraft: 'Minecraft',
    get dashboard() { return t('dreams.yourChatWithHer'); }, get donation() { return t('common.donations'); },
};

/** How many things a dream left her with. */
export function kept({ counts }) {
    return counts.facts + counts.self_facts + counts.hot_facts + counts.recaps + counts.pages
        + (counts.matters || 0) + (counts.events || 0);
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
const MATTER_WORDS = { get opened() { return t('dreams.leftOpen'); }, get moved() { return t('dreams.stillOpen'); }, get closed() { return t('dreams.settled'); }, get lapsed() { return t('dreams.letGo'); } };

/** What a dream did with something that has a day. */
const EVENT_WORDS = { get new() { return t('dreams.comingUp'); }, get changed() { return t('dreams.changedPlans'); }, get done() { return t('dreams.itHappened'); }, get called_off() { return t('dreams.calledOff'); } };

/** The name a dream goes by in a list. */
export function titleOf(dream) {
    if (dream.status === 'running') return t('dreams.dreamingNow');
    if (dream.titles.length) {
        const more = dream.titles.length - 1;
        return more ? t('dreams.andMore', { title: dream.titles[0], more }) : dream.titles[0];
    }
    if (dream.status === 'failed') return t('dreams.sheCouldNotDream');
    if (dream.status === 'woken') return t('dreams.wokenUpEarly');
    if (dream.status === 'interrupted') return t('dreams.cutShort');
    return dream.counts.failed ? t('dreams.nothingSheCouldMakeSense') : t('dreams.nothingNew');
}

/** One or two sentences on what it came to. */
export function summaryOf(dream) {
    const { counts } = dream;
    const read = counts.sittings ? t('dreams.wentBackOver', { count: counts.sittings }) : '';
    const things = [
        counts.facts && t('dreams.thingsAboutPeople', { count: counts.facts }),
        counts.self_facts && t('dreams.thingsAboutHerself', { count: counts.self_facts }),
        counts.hot_facts && t('dreams.thingsForTheNextFew', { count: counts.hot_facts }),
        counts.events && t('dreams.thingsWithADay', { count: counts.events }),
        counts.matters && t('dreams.changesToWhatIsOpen', { count: counts.matters }),
        counts.recaps && t('dreams.whereChatsLeftOff', { count: counts.recaps }),
        counts.pages && t('dreams.diaryPages', { count: counts.pages }),
    ].filter(Boolean);
    const came = listed(things);

    if (dream.status === 'running') return read ? t('dreams.soFar', { read }) : t('dreams.sheHasJustFallenAsleep');
    if (dream.status === 'failed') return t('dreams.didNotFinish', { why: trouble(dream.error) || t('dreams.noReasonGiven') });

    if (dream.status === 'woken' || dream.status === 'interrupted') {
        return [
            dream.status === 'woken' ? t('dreams.youWokeHerBeforeShe') : t('dreams.theDreamWasCutShort'),
            came && t('dreams.sheHadAlready', { things: came }),
            t('dreams.whateverSheHadNotGot'),
        ].filter(Boolean).join(' ');
    }

    let said;
    if (!read) said = t('dreams.nothingHadBeenSaidSince');
    else if (came) said = t('dreams.and', { read, things: came });
    else if (counts.failed === counts.sittings) said = t('dreams.butCouldNotMakeSense', { read });
    else said = t('dreams.andFoundNothingWorthKeeping', { read });

    if (counts.failed && counts.failed < counts.sittings) said += ` ${t('dreams.ofThemDidNotGo', { count: counts.failed })}`;
    return said;
}

const WHY = {
    get night() { return t('dreams.itWasHerUsualHour'); },
    get asked() { return t('dreams.youPutHerToSleep'); },
    get herself() { return t('dreams.sheWentToSleepOn'); },
    get late() { return t('dreams.sheMadeUpForA'); },
};

export function whyOf({ trigger, reason }) {
    const why = WHY[trigger] || '';
    return why && reason && trigger === 'herself' ? `${why}: ${reason}` : why;
}

/** "telegram:55" and who was in it, as a person would name the place. */
export function placeName(key, people = []) {
    const platform = key.split(':')[0];
    const place = platform === 'stage' ? t('dreams.theLiveRoom') : PLACES[platform] || key;
    return people.length ? t('dreams.placeWith', { place, people: listed(people.slice(0, 4)) }) : place;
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
        events: of('event').filter((d) => EVENT_WORDS[d.change])
            .map((d) => ({ ...d, said: EVENT_WORDS[d.change] })),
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
