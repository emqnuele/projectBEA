/**
 * The springs the interface moves with.
 *
 * Every one settles without overshoot, and a surface leaves the way it came.
 * A spring with bounce, or an exit that went somewhere else, is how the old
 * dashboard ended up with a dozen slightly different feels.
 */

import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { SETTLE, SNAP, SURFACE, riseFrom } from '../src/lib/springs.js';

describe('springs', () => {
    it('never bounce', () => {
        for (const spring of [SNAP, SETTLE, SURFACE]) {
            assert.equal(spring.type, 'spring');
            assert.equal(spring.bounce, 0);
        }
    });

    it('get slower as what moves gets bigger', () => {
        assert.ok(SNAP.duration < SETTLE.duration);
        assert.ok(SETTLE.duration < SURFACE.duration);
    });

    it('cannot be bent by the component that uses them', () => {
        assert.throws(() => { 'use strict'; SNAP.duration = 2; });
    });
});

describe('riseFrom', () => {
    it('leaves the way it came', () => {
        const motion = riseFrom(14, 0.98);
        assert.deepEqual(motion.exit, motion.initial);
        assert.deepEqual(motion.initial, { opacity: 0, y: 14, scale: 0.98 });
        assert.deepEqual(motion.animate, { opacity: 1, y: 0, scale: 1 });
    });
});
