import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { offered, putOff } from '../src/lib/updates.js';

describe('a new version', () => {
    const status = { available: true, latest: 'abc' };

    it('is offered until it is put off', () => {
        const before = new Set();
        const after = putOff(before, 'abc');
        assert.equal(offered(status, before), true);
        assert.equal(offered(status, after), false);
    });

    it('is offered again when a newer one comes out', () => {
        const dismissed = putOff(new Set(), 'abc');
        assert.equal(offered({ available: true, latest: 'def' }, dismissed), true);
        assert.equal(offered(status, putOff(dismissed, 'def')), false);
    });

    it('is put off in a new set, so the screen is drawn again', () => {
        const before = new Set(['abc']);
        const after = putOff(before, 'def');
        assert.notEqual(after, before);
        assert.deepEqual([...before], ['abc']);
    });

    it('is not offered when there is none, or nothing was read yet', () => {
        assert.equal(offered({ available: false, latest: 'abc' }, new Set()), false);
        assert.equal(offered(null, new Set()), false);
    });
});
