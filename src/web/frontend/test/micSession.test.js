import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { createMicSession } from '../src/hooks/micSession.js';

describe('the microphone session', () => {
    it('hands free starts after having been off', () => {
        const session = createMicSession();
        session.close();

        assert.equal(session.isCurrent(session.open()), true);
    });

    it('a mic closed while the browser was asking stays closed', () => {
        const session = createMicSession();
        const ticket = session.open();
        session.close();

        assert.equal(session.isCurrent(ticket), false);
    });

    it('only the newest opening keeps its stream', () => {
        const session = createMicSession();
        const first = session.open();
        const second = session.open();

        assert.deepEqual([session.isCurrent(first), session.isCurrent(second)], [false, true]);
    });
});
