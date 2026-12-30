import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { placeWork, workOf } from '../src/companion/work.js';

const event = (tool, extra = {}) => ({
    id: tool, timestamp: 10, category: 'tool', source: 'consciousness',
    metadata: { tool, arguments: {}, result: 'ok', page: true }, ...extra,
});
const used = (tool, args, category = 'tool', result = 'ok') =>
    event(tool, { category, metadata: { tool, arguments: args, result, page: true } });

describe('her work in the conversation', () => {
    it('a tool is named in plain words', () => {
        assert.equal(workOf([event('set_objective')])[0].label, 'Used set objective');
    });

    it('a message written elsewhere shows what it said', () => {
        const [entry] = workOf([used('send_message', { platform: 'telegram', text: 'eccomi' })]);

        assert.deepEqual([entry.label, entry.detail], ['Wrote on telegram', 'eccomi']);
    });

    it('a message written in this chat is a bubble and not a piece of work', () => {
        assert.deepEqual(workOf([used('send_message', { platform: 'dashboard', channel: 'owner', text: 'ei' })]), []);
    });

    it('a message held back before it went is not shown as written', () => {
        const held = event('send_message', { metadata: {
            tool: 'send_message', arguments: { platform: 'telegram', text: 'eccomi' },
            result: 'FAILED: not sent.', page: true, held: true,
        } });

        assert.deepEqual(workOf([held]), []);
    });

    it('speaking is not listed twice', () => {
        assert.deepEqual(workOf([event('speak')]), []);
    });

    it('a quiet turn says why only when she gave a reason', () => {
        assert.deepEqual(workOf([used('stay_silent', {})]), []);
        assert.equal(workOf([used('stay_silent', { reason: 'only noise' })])[0].detail, 'only noise');
    });

    it('a failed tool and an unheard turn are shown as lost', () => {
        const failed = used('react', {}, 'error', 'FAILED: no');
        const unheard = {
            id: 'u', timestamp: 11, category: 'error', source: 'consciousness',
            message: 'nobody heard', metadata: { tools: [], thought: 'hmm', page: true },
        };

        assert.deepEqual(workOf([unheard, failed]).map((w) => w.kind), ['lost', 'lost']);
    });

    it('work done for another room is left out', () => {
        const elsewhere = event('react', { metadata: { tool: 'react', page: false } });

        assert.deepEqual(workOf([elsewhere]), []);
    });

    it('sits under the bubble that came before it', () => {
        const items = [
            { key: 'a', ts: new Date(5000).toISOString() },
            { key: 'b', ts: new Date(20000).toISOString() },
        ];
        const placed = placeWork(items, [{ id: '1', ts: 10 }, { id: '2', ts: 25 }, { id: '0', ts: 1 }]);

        assert.deepEqual([...placed].map(([key, list]) => [key, list.map((w) => w.id)]), [['a', ['1']], ['b', ['2']]]);
    });
});
