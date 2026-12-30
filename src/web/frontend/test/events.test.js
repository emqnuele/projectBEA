import test from 'node:test';
import assert from 'node:assert/strict';
import { closed, eventsOf, fromForm, toForm, whenText } from '../src/lib/events.js';
import { conclusions, kept, summaryOf } from '../src/lib/dreams.js';

const at = (text) => new Date(text).getTime() / 1000;
const event = (extra = {}) => ({
    id: 3, what: 'the exam', starts_at: 0, ends_at: 0, all_day: false, when_text: '', place: '',
    status: 'planned', outcome: '', every_year: false, people: [], person_ids: [], ...extra,
});

test('a trip of some days goes in the form and comes out the same', () => {
    const trip = event({ what: 'Lisbon', all_day: true, starts_at: at('2027-03-26T00:00'), ends_at: at('2027-03-30T00:00'), people: ['Nina', 'Teo'] });
    const form = toForm(trip);
    assert.deepEqual([form.day, form.until, form.time, form.who], ['2027-03-26', '2027-03-29', '', 'Nina, Teo']);
    const sent = fromForm(form, trip);
    assert.deepEqual([sent.starts_at, sent.ends_at, sent.all_day, sent.people], [trip.starts_at, trip.ends_at, true, ['Nina', 'Teo']]);
});

test('moving something with an hour keeps how long it lasts', () => {
    const exam = event({ starts_at: at('2027-01-10T09:00'), ends_at: at('2027-01-10T10:00') });
    const sent = fromForm({ ...toForm(exam), day: '2027-01-12' }, exam);
    assert.equal(sent.starts_at, at('2027-01-12T09:00'));
    assert.equal(sent.ends_at - sent.starts_at, 3600);
});

test('what has no day keeps the words it came with until it gets one', () => {
    const spring = event({ when_text: 'in spring' });
    assert.equal(fromForm(toForm(spring), spring).when_text, 'in spring');
    assert.equal(whenText(spring), 'in spring');
    assert.equal(fromForm({ ...toForm(spring), day: '2027-04-02' }, spring).when_text, '');
});

test('closing one changes nothing but how it stands', () => {
    const exam = event({ starts_at: at('2027-01-10T09:00'), ends_at: at('2027-01-10T10:00'), place: 'Turin' });
    const sent = closed(exam, 'done', 'she passed');
    assert.deepEqual([sent.status, sent.outcome, sent.place, sent.starts_at, sent.ends_at], ['done', 'she passed', 'Turin', exam.starts_at, exam.ends_at]);
    assert.equal(closed({ ...exam, status: 'done' }, 'planned').outcome, '');
});

test('it is dated as a calendar would, with the year only when it is another one', () => {
    const now = at('2027-01-01T12:00');
    const party = event({ all_day: true, starts_at: at('2027-01-10T00:00'), ends_at: at('2027-01-11T00:00') });
    assert.match(whenText(party, now), /10/);
    assert.doesNotMatch(whenText(party, now), /2027|–/);
    assert.match(whenText({ ...party, ends_at: at('2027-01-13T00:00') }, now), /10.*–.*12/);
    assert.match(whenText(party, at('2026-12-01T12:00')), /2027/);
});

test('the page of somebody shows what is theirs', () => {
    const events = { ahead: [event({ person_ids: ['p1'] }), event({ id: 4 })], over: [], past: [] };
    assert.deepEqual(eventsOf(events, 'p1').ahead.map((e) => e.id), [3]);
    assert.equal(eventsOf(events).ahead.length, 2);
});

test('a dream tells what has a day', () => {
    const { events } = conclusions([{ id: 1, at: 0, kind: 'event', line: '', data: { event: 3, what: 'the exam', change: 'called_off', who: [] } }]);
    assert.deepEqual(events.map((e) => e.said), ['called off']);
    const dream = { status: 'done', titles: [], counts: { sittings: 1, failed: 0, facts: 0, self_facts: 0, hot_facts: 0, recaps: 0, pages: 0, events: 2 } };
    assert.equal(kept(dream), 2);
    assert.match(summaryOf(dream), /kept 2 things with a day/);
});
