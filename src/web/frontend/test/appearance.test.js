import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { DEFAULTS, readAppearance } from '../src/lib/appearance.js';

describe('reading back a saved appearance', () => {
    it('is the defaults when nothing was saved, or it cannot be read', () => {
        assert.deepEqual(readAppearance(null), DEFAULTS);
        assert.deepEqual(readAppearance('{not json'), DEFAULTS);
        assert.deepEqual(readAppearance('null'), DEFAULTS);
    });

    it('keeps the backdrop off for whoever had turned the old one off', () => {
        const read = readAppearance('{"dither":false,"accent":"#a56bff"}');
        assert.equal(read.backdrop, false);
        assert.equal(read.accent, '#a56bff');
        assert.equal('dither' in read, false);
    });

    it('lets a newer choice win over the old one', () => {
        assert.equal(readAppearance('{"dither":false,"backdrop":true}').backdrop, true);
    });
});
