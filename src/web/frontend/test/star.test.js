import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { NEW, closed, isTime, parse, settled } from '../src/lib/star.js';

const DAY = 24 * 60 * 60 * 1000;
const NOW = new Date(2026, 0, 5, 12).getTime();

describe('when to ask for a star', () => {
    it('is from her tenth line', () => {
        assert.equal(isTime(NEW, 0, NOW), false);
        assert.equal(isTime(NEW, 9, NOW), false);
        assert.equal(isTime(NEW, 10, NOW), true);
    });

    it('is at once for who had her long before this, and has never been asked', () => {
        assert.equal(isTime(parse(null), 100, NOW), true);
    });

    it('waits longer every time it is closed, and never forever', () => {
        let kept = NEW;
        for (const days of [14, 30, 90, 90]) {
            kept = closed(kept, NOW);
            assert.equal(isTime(kept, 100, NOW + (days - 1) * DAY), false, `asked again before ${days} days`);
            assert.equal(isTime(kept, 100, NOW + days * DAY), true, `not asked after ${days} days`);
        }
    });

    it('is never again once they gave it or said no', () => {
        assert.equal(isTime(settled(closed(NEW, NOW)), 100, NOW + 1000 * DAY), false);
    });

    it('starts over when what was kept cannot be read', () => {
        for (const text of [null, '', '{', 'null']) assert.deepEqual({ ...parse(text) }, { ...NEW });
    });
});
