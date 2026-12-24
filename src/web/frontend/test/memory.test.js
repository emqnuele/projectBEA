import assert from 'node:assert/strict';
import test from 'node:test';
import {
    byDay, filterRoster, fromLocalInput, fromNow, initials, matchesPerson, platformsOf, scopeLabel, sortPeople, sortRoster,
    toLocalInput, WRITABLE_SCOPES,
} from '../src/lib/memory.js';

const marco = {
    person_id: 'a', name: 'mela', names: ['mela', 'TommyCommandos'], identities: ['minecraft:1', 'telegram:2', 'minecraft:3'],
    attitude: 'simpatico', facts: ['gioca a minecraft', 'vive a roma'], last_updated: 10, warmth: 0.3,
};
const luca = { person_id: 'b', name: 'Luca', names: ['Luca'], identities: ['discord:9'], facts: [], last_updated: 20, warmth: -0.5 };

test('a person is found by any of their names, accounts or facts', () => {
    assert.ok(matchesPerson(marco, 'tommycommandos'));
    assert.ok(matchesPerson(marco, 'telegram roma'));
    assert.ok(!matchesPerson(marco, 'roma milano'));
    assert.ok(matchesPerson(luca, '  '));
});

test('people sort by recency, name and how much is known', () => {
    assert.deepEqual(sortPeople([marco, luca]).map((p) => p.person_id), ['b', 'a']);
    assert.deepEqual(sortPeople([marco, luca], 'name').map((p) => p.person_id), ['b', 'a']);
    assert.deepEqual(sortPeople([luca, marco], 'facts').map((p) => p.person_id), ['a', 'b']);
});

test('a card lists each platform once', () => {
    assert.deepEqual(platformsOf(marco.identities), ['minecraft', 'telegram']);
    assert.deepEqual(platformsOf(['named:mela', 'discord:1']), ['discord']);
});

const rows = [
    { identity: 'twitch:1', name: 'anna', platform: 'twitch', message_count: 5, last_seen: 3, person_id: null, marked: true },
    { identity: 'discord:2', name: 'bob', platform: 'discord', message_count: 50, last_seen: 1, person_id: 'x', marked: false },
    { identity: 'twitch:3', name: 'carl', platform: 'twitch', message_count: 5, last_seen: 2, person_id: null, marked: false },
];

test('the roster sorts on a column and keeps ties in last-seen order', () => {
    assert.deepEqual(sortRoster(rows, 'message_count', 'desc').map((r) => r.name), ['bob', 'anna', 'carl']);
    assert.deepEqual(sortRoster(rows, 'message_count', 'asc').map((r) => r.name), ['anna', 'carl', 'bob']);
    assert.deepEqual(sortRoster(rows).map((r) => r.name), ['anna', 'carl', 'bob']);
});

test('the roster filters by platform, card and name', () => {
    assert.deepEqual(filterRoster(rows, { platform: 'twitch' }).map((r) => r.name), ['anna', 'carl']);
    assert.deepEqual(filterRoster(rows, { only: 'card' }).map((r) => r.name), ['bob']);
    assert.deepEqual(filterRoster(rows, { only: 'noticed' }).map((r) => r.name), ['anna']);
    assert.deepEqual(filterRoster(rows, { query: 'DISCORD' }).map((r) => r.name), ['bob']);
});

test('a date goes into a datetime field and comes back the same', () => {
    const at = new Date(2026, 11, 11, 9, 30).getTime() / 1000;
    assert.equal(toLocalInput(at), '2026-12-11T09:30');
    assert.equal(fromLocalInput(toLocalInput(at)), at);
    assert.equal(fromLocalInput(''), null);
});

test('items group by day, keeping their order', () => {
    const day = (d, h) => new Date(2026, 11, d, h).getTime() / 1000;
    const groups = byDay([{ created_at: day(11, 9) }, { created_at: day(11, 8) }, { created_at: day(10, 9) }]);
    assert.equal(groups.length, 2);
    assert.equal(groups[0].items.length, 2);
});

test('initials come from up to two words', () => {
    assert.equal(initials('TommyCommandos'), 'TO');
    assert.equal(initials('mela (tommy)'), 'MT');
    assert.equal(initials(''), '?');
});

test('a time ahead reads as ahead, a time behind as behind', () => {
    const now = 1_000_000;
    assert.match(fromNow(now + 7200, now), /2 hours/);
    assert.match(fromNow(now + 7200, now), /in/);
    assert.match(fromNow(now - 3 * 86400, now), /3 days ago/);
    assert.equal(fromNow(now + 10, now), 'now');
});

test('an ending can be read and searched, never written by hand', () => {
    assert.equal(scopeLabel('matter'), 'ending');
    assert.equal('matter' in WRITABLE_SCOPES, false);
    assert.equal('note' in WRITABLE_SCOPES, true);
});
