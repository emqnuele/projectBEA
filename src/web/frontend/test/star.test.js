import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { NEW, closed, heardHer, isMoment, isTime, parse, settled, shown, usedToday } from '../src/lib/star.js';

const DAY = 24 * 60 * 60 * 1000;
const START = new Date(2026, 0, 5, 12).getTime();

function used({ days, lines }) {
    let kept = NEW;
    for (let i = 0; i < days; i += 1) kept = usedToday(kept, START + i * DAY);
    for (let i = 0; i < lines; i += 1) kept = heardHer(kept);
    return kept;
}

describe('whether it is time to ask for a star', () => {
    it('is not before somebody has used her for a few days and heard her answer', () => {
        assert.equal(isTime(NEW, START), false);
        assert.equal(isTime(used({ days: 1, lines: 500 }), START), false);
        assert.equal(isTime(used({ days: 3, lines: 2 }), START), false);
        assert.equal(isTime(used({ days: 3, lines: 10 }), START), true);
    });

    it('comes to who never talks to her here too, only later', () => {
        assert.equal(isTime(used({ days: 6, lines: 0 }), START), false);
        assert.equal(isTime(used({ days: 7, lines: 0 }), START), true);
    });

    it('counts a day once, however often she is opened', () => {
        const once = usedToday(NEW, START);
        assert.equal(usedToday(once, START + 60_000), once);
    });

    it('waits longer every time it is closed, and never forever', () => {
        let kept = used({ days: 3, lines: 10 });
        for (const days of [14, 30, 90, 90]) {
            kept = closed(shown(kept), START);
            assert.equal(isTime(kept, START + (days - 1) * DAY), false, `asked again before ${days} days`);
            assert.equal(isTime(kept, START + days * DAY), true, `not asked after ${days} days`);
        }
    });

    it('is still there after a reload when nobody closed it', () => {
        const kept = parse(JSON.stringify(shown(used({ days: 3, lines: 10 }))));
        assert.equal(isTime(kept, START), true);
    });

    it('is never again once they gave it or said no', () => {
        assert.equal(isTime(settled(shown(used({ days: 30, lines: 99 }))), START + 1000 * DAY), false);
    });

    it('starts over when what was kept cannot be read', () => {
        for (const text of [null, '', '{', 'null']) assert.deepEqual({ ...parse(text) }, { ...NEW });
    });
});

describe('whether this is the moment', () => {
    const quiet = { busy: false, saidAt: 0, openedAt: START };

    it('is when she has just finished answering', () => {
        assert.equal(isMoment({ ...quiet, saidAt: START }, START + 1000), false);
        assert.equal(isMoment({ ...quiet, saidAt: START }, START + 5000), true);
        assert.equal(isMoment({ ...quiet, saidAt: START }, START + 120_000), false);
    });

    it('is after a while on the page, and never on arrival', () => {
        assert.equal(isMoment(quiet, START + 10_000), false);
        assert.equal(isMoment(quiet, START + 5 * 60_000), true);
    });

    it('is never while she is busy', () => {
        assert.equal(isMoment({ ...quiet, busy: true, saidAt: START }, START + 10 * 60_000), false);
    });
});
