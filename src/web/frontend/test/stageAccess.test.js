import test from 'node:test';
import assert from 'node:assert/strict';

import { signInStage, stageKeyFrom } from '../src/stage/access.js';
import { connect } from '../src/stage/connection.js';

test('the stage key is read from the fragment', () => {
    assert.equal(stageKeyFrom('#key=abc_-1'), 'abc_-1');
    assert.equal(stageKeyFrom(''), '');
    assert.equal(stageKeyFrom('#other=1'), '');
});

test('the stage trades its key for a cookie without putting it in an address', async () => {
    const calls = [];
    const send = async (url, options) => { calls.push({ url, ...options }); return { ok: true }; };
    assert.equal(await signInStage('#key=abc', send), true);
    assert.equal(calls[0].url, '/stage/session');
    assert.equal(calls[0].headers['X-Bea-Request'], '1');
    assert.deepEqual(JSON.parse(calls[0].body), { key: 'abc' });
});

test('a stage page without a key asks for nothing', async () => {
    let asked = 0;
    assert.equal(await signInStage('', async () => { asked += 1; }), true);
    assert.equal(asked, 0);
});

test('a refused or unreachable sign in is reported', async () => {
    assert.equal(await signInStage('#key=old', async () => ({ ok: false })), false);
    assert.equal(await signInStage('#key=old', async () => { throw new Error('down'); }), false);
});

function fakeStream() {
    const opened = [];
    class Source {
        static CLOSED = 2;

        constructor() {
            this.readyState = 0;
            opened.push(this);
        }

        close() { this.readyState = Source.CLOSED; }
    }
    return { Source, opened };
}

test('a refused stage stream signs in again before reopening', async () => {
    const { Source, opened } = fakeStream();
    const order = [];
    const waits = [];
    let pending = null;
    const stop = connect({}, {
        Source,
        resume: async () => { order.push('signed in'); },
        later: (run, wait) => { waits.push(wait); pending = run; return 1; },
    });

    opened[0].readyState = Source.CLOSED;
    opened[0].onerror();
    await pending();
    order.push(`opened ${opened.length}`);
    opened[1].readyState = Source.CLOSED;
    opened[1].onerror();

    assert.deepEqual(order, ['signed in', 'opened 2']);
    assert.ok(waits[1] > waits[0], 'a link that stays refused is asked about less often');
    stop();
});

test('a dropped stage stream is left to reconnect on its own', () => {
    const { Source, opened } = fakeStream();
    let scheduled = 0;
    const stop = connect({}, { Source, later: () => { scheduled += 1; } });
    opened[0].onerror();
    assert.equal(scheduled, 0);
    stop();
});
