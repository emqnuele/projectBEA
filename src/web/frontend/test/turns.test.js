/** The Activity page's story: a flat feed read back as the turns it is made of. */

import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { fluxOf } from '../src/lib/cn.js';
import {
    filterTurns, inOrder, seconds, stepOf, tallyOf, turnText, turnsOf, typicalMs, verdictsOf, whyLabel, wordsOf,
} from '../src/lib/turns.js';

let n = 0;
const at = (timestamp, category, source, message, metadata = {}, turn = '') => ({
    id: `e${n += 1}`, timestamp, category, source, message, metadata, turn,
});
const line = (perception, who, ts, more = {}) => ({ perception, who, surface: 'telegram', text: `[${who}] hi`, ts, priority: 0.4, why: [], ...more });
const input = (ts, perception) => at(ts, 'input', 'telegram', '[ada] hi', { perception, author: 'ada' });
const reading = (ts, turn, read) => at(ts, 'system', 'attention', '', { phase: 'reading', read }, turn);
const over = (ts, turn, outcome, verdicts = [], more = {}) => at(ts, 'system', 'attention', '', { phase: 'over', outcome, verdicts, ...more }, turn);
const tool = (ts, name, args, turn, more = {}) => at(ts, 'tool', 'consciousness', name, { tool: name, arguments: args, result: 'ok', ...more }, turn);

const answered = [
    input(1, 'p1'),
    reading(2, 't1', [line('p1', 'ada', 1)]),
    at(3, 'thought', 'consciousness', 'who is this', {}, 't1'),
    tool(4, 'send_message', { platform: 'telegram', channel: '5', text: 'hey' }, 't1'),
    tool(5, 'say_nothing', { reason: 'done' }, 't1'),
    at(5, 'system', 'cost', '', { prompt_tokens: 10 }, 't1'),
    over(6, 't1', 'answered', [line('p1', 'ada', 1, { reaction: 'react', how: 'answered' })], { ms: 4000, tokens: 12, steps: 2 }),
];
const told = (...events) => turnsOf([...events].reverse());

describe('the feed as turns', () => {
    it('gathers what she read, thought and said into one turn, and tells each once', () => {
        const [turn, ...others] = told(...answered);
        assert.equal(others.length, 0);
        assert.deepEqual([turn.outcome, turn.ms, turn.calls, turn.cost.prompt_tokens], ['answered', 4000, 2, 10]);
        assert.deepEqual(turn.read.map((item) => item.who), ['ada']);
        assert.deepEqual(turn.steps.map((step) => step.kind), ['thought', 'said']);
    });

    it('a turn with no end yet is the one she is on, unless others came after it', () => {
        assert.equal(told(...answered.slice(0, 3))[0].outcome, 'live');
        const [second, first] = told(reading(1, 'a', []), reading(2, 'b', []), over(3, 'b', 'silent'));
        assert.deepEqual([second.outcome, first.outcome], ['silent', 'cut']);
    });

    it('a turn started over is told only by the one that took its place', () => {
        const turns = told(reading(1, 'a', [line('p1', 'ada', 1)]), over(2, 'a', 'restarted'), reading(3, 'b', [line('p1', 'ada', 1)]));
        assert.deepEqual(turns.map((turn) => turn.id), ['b']);
    });

    it('what happens around the turns stands on its own', () => {
        const turns = told(...answered, at(7, 'skill', 'dream', 'she dreamt'), input(8, 'p2'));
        assert.deepEqual(turns.map((turn) => turn.loose), [true, true, false]);
        assert.equal(turns[0].read[0].who, 'ada');
    });

    it('a task left behind by an old turn is no longer part of it', () => {
        const late = at(500, 'skill', 'web', 'still here', {}, 't1');
        assert.equal(told(...answered, late)[0].loose, true);
        assert.equal(told(...answered, { ...late, timestamp: 8 }).length, 1);
    });

    it('one long sleep is one entry', () => {
        const missed = (id, ts) => over(ts, '', 'asleep', [line(id, 'ada', ts, { reaction: 'drop' })]);
        const turns = told(input(1, 'p1'), missed('p1', 1), input(2, 'p2'), missed('p2', 2));
        assert.equal(turns.length, 1);
        assert.equal(turns[0].read.length, 2);
    });

    it('reads the feed of an engine that stamps nothing', () => {
        const turns = told(at(1, 'tool', 'consciousness', 'x', { tool: 'look_up' }), at(2, 'input', 'ui', 'hi'));
        assert.equal(turns.length, 2);
    });
});

describe('one thing she did', () => {
    it('is not told twice when it is both a tool and a line', () => {
        assert.equal(stepOf(tool(1, 'speak', {})), null);
        assert.equal(stepOf(tool(1, 'send_message', { platform: 'dashboard' })), null);
        assert.equal(stepOf(at(1, 'output', 'consciousness', 'hey')).kind, 'said');
        assert.equal(stepOf(at(1, 'output', 'tts', 'Speaking: hey')), null);
    });

    it('is not said to be sent when it was held back', () => {
        assert.equal(stepOf(tool(1, 'send_message', { platform: 'telegram', text: 'hey' }, '', { held: true })).kind, 'held');
    });
});

describe('the attention chart', () => {
    const verdicts = [line('a', 'ada', 2, { reaction: 'react' }), line('b', 'ugo', 1, { reaction: 'note' })];

    it('goes by time, keeps the last ones and counts what it shows', () => {
        const turns = told(over(3, 't1', 'answered', verdicts), over(5, 't2', 'silent', [line('c', 'eva', 4, { reaction: 'note' })]));
        assert.deepEqual(verdictsOf(turns, 9).map((bar) => bar.perception), ['b', 'a', 'c']);
        assert.deepEqual(verdictsOf(turns, 2).map((bar) => bar.perception), ['a', 'c']);
        assert.deepEqual(tallyOf(verdictsOf(turns, 9)), { react: 1, note: 2, drop: 0 });
        assert.deepEqual(inOrder(verdicts).map((item) => item.who), ['ugo', 'ada']);
    });

    it('a line in the log wears the strongest thing she did in the turn', () => {
        assert.equal(fluxOf(over(1, 't', 'answered', verdicts)).color, 'var(--flux-out)');
        assert.equal(fluxOf(reading(1, 't', verdicts)).color, 'var(--flux-mute)');
    });

    it('has words for every reason, the ones it never heard of too', () => {
        assert.equal(whyLabel('question'), 'a question');
        assert.equal(whyLabel('addressed:death'), 'meant for her');
        assert.equal(whyLabel('brand_new'), 'brand new');
    });
});

describe('finding and copying turns', () => {
    const turns = told(...answered, reading(7, 't2', []), at(8, 'error', 'consciousness', 'broke', {}, 't2'), over(9, 't2', 'failed'));

    it('filters by how they ended and by any word in them', () => {
        assert.deepEqual(filterTurns(turns, 'problems').map((turn) => turn.id), ['t2']);
        assert.deepEqual(filterTurns(turns, 'all', 'WHO IS').map((turn) => turn.id), ['t1']);
        assert.deepEqual(filterTurns(turns, 'silent'), []);
    });

    it('copies one as it reads', () => {
        const text = turnText(turns[1]);
        assert.match(text, /< Telegram · ada: hi/);
        assert.match(text, /> Wrote on Telegram: hey/);
    });

    it('measures only the answers', () => {
        assert.equal(typicalMs(turns), 4000);
        assert.equal(typicalMs([]), null);
        assert.deepEqual([seconds(2781), seconds(12_400), seconds(null)], ['2.8s', '12s', '—']);
        assert.equal(wordsOf({ who: 'ada', text: '[ada]: hi' }), 'hi');
    });
});
