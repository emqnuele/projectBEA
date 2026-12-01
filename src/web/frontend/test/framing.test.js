import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { fitShot } from '../src/stage/framing.js';

const bust = { centre: 1.4, span: 0.5, minWidth: 0.45 };

describe('fitting a shot to its frame', () => {
    it('leaves a wide frame alone', () => {
        assert.deepEqual(fitShot({ ...bust, aspect: 1.6 }), { centre: 1.4, span: 0.5 });
    });

    it('steps back in a narrow frame and keeps the top edge', () => {
        const fitted = fitShot({ ...bust, aspect: 0.5 });
        assert.equal(fitted.span, 0.9);
        assert.ok(Math.abs((fitted.centre + fitted.span / 2) - 1.65) < 1e-9);
    });

    it('asks for nothing when no width is wanted', () => {
        assert.deepEqual(fitShot({ centre: 1, span: 0.5, aspect: 0.2 }), { centre: 1, span: 0.5 });
    });
});
