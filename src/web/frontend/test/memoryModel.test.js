import test from 'node:test';
import assert from 'node:assert/strict';
import { changeText, isGoing } from '../src/lib/memoryModel.js';
import { presenceOf } from '../src/companion/presence.js';

test('every moment of a change is told, and the end of it is not one', () => {
    for (const state of ['downloading', 'loading', 'waiting', 'reading']) {
        assert.ok(isGoing({ state }) && changeText({ state, read: 1, total: 2 }), state);
    }
    for (const change of [null, undefined, { state: 'idle' }, { state: 'done' }, { state: 'failed' }]) {
        assert.equal(isGoing(change), false);
    }
    assert.match(changeText({ state: 'reading', read: 340, total: 1234 }), /340.*1,234/);
});

test('while her memory is moved she is neither asleep nor there', () => {
    assert.equal(presenceOf({ moving: true, thinking: true }).key, 'moving');
    assert.equal(presenceOf({ offline: true, moving: true }).key, 'offline');
});
