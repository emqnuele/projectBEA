import assert from 'node:assert/strict';
import test from 'node:test';
import { conclusions, fullness, isNews, kept, placeName, summaryOf, titleOf, trouble, whyOf } from '../src/lib/dreams.js';

const NOTHING = { sittings: 0, failed: 0, people: 0, facts: 0, self_facts: 0, hot_facts: 0, recaps: 0, pages: 0 };
const dream = (counts = {}, extra = {}) => ({
    id: 7, status: 'done', error: '', titles: [], ...extra, counts: { ...NOTHING, ...counts },
});
const step = (kind, data) => ({ id: 1, at: 0, kind, line: '', data });

test('a dream says what it read and what it kept', () => {
    assert.equal(
        summaryOf(dream({ sittings: 2, facts: 3, self_facts: 1, pages: 2 })),
        'She went back over 2 conversations and kept 3 things about people, 1 thing about herself and 2 diary pages.',
    );
});

test('a dream with nothing to read is not a dream that failed', () => {
    const quiet = dream();
    assert.match(summaryOf(quiet), /Nothing had been said/);
    assert.equal(titleOf(quiet), 'Nothing new');
    assert.equal(fullness(quiet), 0);
    assert.equal(isNews(quiet, 0), false);
});

test('a dream that failed says why in plain words', () => {
    const failed = dream({}, { status: 'failed', error: 'ProviderError: gpt-x: HTTP 402: {}' });
    assert.equal(summaryOf(failed), 'The dream did not finish: gpt-x has no quota left.');
    assert.equal(titleOf(failed), 'She could not dream');
    assert.equal(isNews(failed, 0), true);
    assert.equal(trouble('something else'), 'something else');
});

test('conversations the model failed on are counted apart from the good ones', () => {
    assert.match(summaryOf(dream({ sittings: 1, failed: 1 })), /could not make sense of it/);
    assert.match(summaryOf(dream({ sittings: 3, failed: 1, facts: 1 })), /1 of them did not go through/);
});

test('a dream she was woken from says who did it, and what is left', () => {
    const woken = dream({ sittings: 2, facts: 1 }, { status: 'woken' });
    assert.equal(
        summaryOf(woken),
        'You woke her before she finished. She had already kept 1 thing about people. '
        + 'Whatever she had not got to waits for her next dream.',
    );
    assert.equal(titleOf(woken), 'Woken up early');
    assert.doesNotMatch(summaryOf(dream({ sittings: 1 }, { status: 'woken' })), /nothing worth keeping/);
});

test('the moon fills with what she kept', () => {
    const phases = [0, 1, 3, 6, 12].map((n) => fullness(dream({ facts: n })));
    assert.deepEqual(phases, [...phases].sort((a, b) => a - b));
    assert.equal(phases.at(-1), 1);
    assert.equal(kept(dream({ sittings: 4, failed: 1, people: 2 })), 0);
});

test('a dream is news once, and only when it is over', () => {
    const good = dream({ facts: 1 });
    assert.equal(isNews(good, 6), true);
    assert.equal(isNews(good, 7), false);
    assert.equal(isNews({ ...good, status: 'running' }, 0), false);
    assert.equal(isNews(null, 0), false);
});

test('somebody met in two conversations is one person', () => {
    const { people } = conclusions([
        step('person', { name: 'marco', card: 'p1', new_card: true, learned: ['a'], forgot: [], attitude: 'wary', attitude_was: '' }),
        step('person', { name: 'Marco', card: 'p1', new_card: false, learned: ['b'], forgot: ['z'], attitude: 'fond', attitude_was: 'wary' }),
    ]);
    assert.equal(people.length, 1);
    assert.deepEqual(people[0].learned, ['a', 'b']);
    assert.equal(people[0].newCard, true);
    assert.equal(people[0].attitude, 'fond');
});

test('every conversation keeps its own title, recaps and page', () => {
    const reading = (session) => step('reading', {
        session, lines: 4, rooms: [{ key: 'telegram:55', with: ['marco'], lines: 4 }], from_ts: 1, to_ts: 2,
    });
    const { sittings } = conclusions([
        reading('a'),
        step('title', { session: 'a', title: 'The patch' }),
        step('recap', { session: 'a', key: 'telegram:55', text: 'left hanging' }),
        step('recap', { session: 'a', key: 'made up', text: 'still shown' }),
        step('page', { session: 'a', text: 'dear diary' }),
        reading('b'),
        step('unusable', { session: 'b', why: 'TimeoutError: ', given_up: true }),
    ]);
    const [a, b] = sittings;
    assert.equal(a.title, 'The patch');
    assert.deepEqual(a.rooms, [{ key: 'telegram:55', name: 'Telegram with marco', recap: 'left hanging' }]);
    assert.deepEqual(a.strays, ['still shown']);
    assert.equal(a.page, 'dear diary');
    assert.equal(b.page, '');
    assert.equal(b.trouble.givenUp, true);
});

test('what she already knew is kept apart from what is new', () => {
    const found = conclusions([step('self_fact', { text: 'old', new: false }), step('self_fact', { text: 'new', new: true })]);
    assert.deepEqual([found.herself, found.knew], [['new'], ['old']]);
});

test('places read as places, and a reason only where she gave one', () => {
    assert.equal(placeName('stage'), 'The live room');
    assert.equal(placeName('somewhere:1', ['a', 'b']), 'somewhere:1 with a and b');
    assert.equal(whyOf({ trigger: 'herself', reason: 'bored' }), 'She went to sleep on her own: bored');
    assert.equal(whyOf({ trigger: 'night', reason: 'x' }), 'It was her usual hour');
});

test('what is open with people counts as something she kept, and says how it stands', () => {
    assert.match(summaryOf(dream({ sittings: 1, matters: 1 })), /kept 1 change to what is open with people/);
    assert.equal(kept(dream({ matters: 2 })), 2);
    const { matters } = conclusions([
        step('matter', { change: 'opened', name: 'Nina', what: 'she owes her a song' }),
        step('matter', { change: 'refused', why: 'nobody said that' }),
        step('matter', { change: 'closed', name: 'Teo', what: 'the lost bet' }),
    ]);
    assert.deepEqual(matters.map((m) => [m.name, m.said]), [['Nina', 'left open'], ['Teo', 'settled']]);
});
