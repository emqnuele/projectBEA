/**
 * The lens behind the liquid glass.
 *
 * What made the old glass look broken was a lens that bent in pixels from
 * outside the pane and moved things in its middle. These pin the two promises
 * the new map makes: the middle never moves, and every bend at the rim points
 * inward, so the filter only ever samples the pane's own backdrop.
 */

import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { bend, lensField, rim } from '../src/lib/lens.js';

const at = (field, x, y) => {
    const i = (y * field.width + x) * 4;
    return { r: field.data[i], g: field.data[i + 1], b: field.data[i + 2], a: field.data[i + 3] };
};

describe('bend', () => {
    it('is strongest at the edge and gone where the pane turns flat', () => {
        assert.equal(bend(0), 1);
        assert.equal(bend(1), 0);
        assert.equal(bend(2), 0);
    });

    it('only ever falls off going inward', () => {
        let last = Infinity;
        for (let t = 0; t <= 1; t += 0.05) {
            const value = bend(t);
            assert.ok(value <= last, `bend rose at t=${t}`);
            last = value;
        }
    });
});

describe('rim', () => {
    it('points inward on every side', () => {
        assert.deepEqual(rim(1, 50, 200, 100, 20), { depth: 1, nx: 1, ny: 0 });
        assert.deepEqual(rim(199, 50, 200, 100, 20), { depth: 1, nx: -1, ny: 0 });
        assert.equal(rim(100, 1, 200, 100, 20).ny, 1);
        assert.equal(rim(100, 99, 200, 100, 20).ny, -1);
    });

    it('points at the centre of the corner arc in a corner', () => {
        const { nx, ny } = rim(2, 2, 200, 100, 20);
        assert.ok(nx > 0 && ny > 0);
        assert.ok(Math.abs(nx - ny) < 1e-9);
        assert.ok(Math.abs(Math.hypot(nx, ny) - 1) < 1e-9);
    });
});

describe('lensField', () => {
    const field = lensField(200, 80, 24, 20);

    it('is the size it was asked for, fully opaque', () => {
        assert.equal(field.width, 200);
        assert.equal(field.height, 80);
        assert.equal(field.data.length, 200 * 80 * 4);
        for (let i = 3; i < field.data.length; i += 4) assert.equal(field.data[i], 255);
    });

    it('leaves the middle of the pane exactly where it is', () => {
        assert.deepEqual(at(field, 100, 40), { r: 128, g: 128, b: 128, a: 255 });
        assert.deepEqual(at(field, 40, 30), { r: 128, g: 128, b: 128, a: 255 });
    });

    it('bends inward at the rim, so it never samples outside the pane', () => {
        assert.ok(at(field, 0, 40).r > 200, 'left edge pulls from the right');
        assert.ok(at(field, 199, 40).r < 56, 'right edge pulls from the left');
        assert.ok(at(field, 100, 0).g > 200, 'top edge pulls from below');
        assert.ok(at(field, 100, 79).g < 56, 'bottom edge pulls from above');
    });

    it('keeps still outside a rounded corner, where the pane is clipped away', () => {
        assert.deepEqual(at(field, 0, 0), { r: 128, g: 128, b: 128, a: 255 });
    });

    it('fits a pill: a radius larger than the pane is clamped', () => {
        const pill = lensField(120, 40, 9999, 30);
        assert.equal(pill.width, 120);
        assert.deepEqual(at(pill, 60, 20), { r: 128, g: 128, b: 128, a: 255 });
    });
});
