import assert from 'node:assert/strict';
import test from 'node:test';
import {
    RANGES, ceiling, contentsOf, didLabel, groupBy, money, purposeLabel, rangeOf, slotStarts, slotsOf, totalOf, within,
} from '../src/lib/usage.js';

const NOW = new Date(2026, 2, 15, 14, 20).getTime() / 1000;
const at = (...date) => new Date(...date).getTime() / 1000;

const row = (hour, extra = {}) => ({
    hour, purpose: 'discord', model: 'm', calls: 1,
    prompt_tokens: 100, cached_tokens: 60, completion_tokens: 10, reasoning_tokens: 0, ...extra,
});

test('every range draws its own number of bars, the last one being now', () => {
    for (const range of RANGES) {
        const starts = slotStarts(range, NOW);
        assert.equal(starts.length, range.slots);
        assert.ok(starts.at(-1) <= NOW);
        assert.deepEqual(starts, [...starts].sort((a, b) => a - b));
    }
});

test('a day starts at the midnight of whoever is looking', () => {
    assert.equal(slotStarts(rangeOf('week'), NOW).at(-1), at(2026, 2, 15));
    assert.equal(slotStarts(rangeOf('week'), NOW)[0], at(2026, 2, 9));
});

test('what is asked of the engine reaches back to the first bar', () => {
    for (const range of RANGES) {
        assert.ok(NOW - range.hours * 3600 - 3600 <= slotStarts(range, NOW)[0]);
    }
});

test('an hour lands in the day it belongs to', () => {
    const slots = slotsOf([row(at(2026, 2, 14, 23)), row(at(2026, 2, 15, 0))], rangeOf('week'), NOW);
    assert.equal(slots.at(-2).total, 110);
    assert.equal(slots.at(-1).total, 110);
});

test('hours before the first bar are counted nowhere', () => {
    const rows = [row(at(2026, 2, 1)), row(at(2026, 2, 15, 1))];
    assert.equal(within(rows, rangeOf('week'), NOW).length, 1);
    assert.equal(slotsOf(rows, rangeOf('week'), NOW).reduce((sum, s) => sum + s.calls, 0), 1);
});

test('the three parts of the bar add up to the whole', () => {
    const { fresh, cached, written, total } = totalOf([row(0), row(0)]);
    assert.deepEqual([fresh, cached, written, total], [80, 120, 20, 220]);
    assert.equal(fresh + cached + written, total);
});

test('more tokens cached than read never draws a negative bar', () => {
    const { fresh, cached, total } = totalOf([row(0, { prompt_tokens: 5, cached_tokens: 50 })]);
    assert.deepEqual([fresh, cached, total], [0, 5, 15]);
});

test('the biggest spender comes first', () => {
    const groups = groupBy([row(0), row(0, { purpose: 'dream', prompt_tokens: 900 }), row(0)], 'purpose');
    assert.deepEqual(groups.map((g) => [g.name, g.calls]), [['dream', 1], ['discord', 2]]);
});

test('the axis ends on a round number above the tallest bar', () => {
    assert.deepEqual([0, 7, 180, 2500, 41_000, 900_000].map(ceiling), [0, 10, 200, 4000, 50_000, 1_000_000]);
});

test('what filled the prompts adds up to all that was read', () => {
    const contents = contentsOf([
        row(0, { prompt_tokens: 100, instructions_tokens: 20, tools_tokens: 10, briefing_tokens: 0 }),
        row(0, { prompt_tokens: 50, instructions_tokens: 5, tools_tokens: 5, briefing_tokens: 0 }),
    ]);
    assert.deepEqual(contents.map((part) => part.total), [110, 25, 15]);
    assert.equal(contents[0].name, 'The conversation so far');
});

test('what she did reads as a phrase, with repeats counted', () => {
    assert.equal(didLabel(['web_search', 'web_search', 'send_message']), 'web search (2 times), wrote a message');
    assert.equal(didLabel([]), '');
});

test('a purpose this page has never heard of still has a name', () => {
    assert.equal(purposeLabel('call'), 'Voice calls');
    assert.equal(purposeLabel('somewhere_new'), 'somewhere_new');
});

test('what was charged adds up, and calls without a price are told apart', () => {
    const { cost, priced, calls } = totalOf([row(0, { cost: 0.25, priced_calls: 1 }), row(0)]);
    assert.deepEqual([cost, priced, calls], [0.25, 1, 2]);
});

test('a small price is never shown as nothing', () => {
    assert.deepEqual([0, 0.00001, 0.0034, 0.5, 1234.567].map(money),
        ['$0.00', '<$0.0001', '$0.0034', '$0.50', '$1,234.57']);
});
