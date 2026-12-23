import assert from 'node:assert/strict';
import test from 'node:test';
import {
    dialsOf, engineTraits, presetOf, readBlend, readPronunciations, shiftShare, writeBlend, writePronunciations,
} from '../src/lib/voice.js';

test('a plain voice is a blend of one and is written back as itself', () => {
    assert.deepEqual(readBlend('if_sara'), [{ id: 'if_sara', share: 100 }]);
    assert.equal(writeBlend(readBlend('if_sara')), 'if_sara');
    assert.deepEqual(readBlend(''), []);
});

test('a blend survives being read and written, and one with no weights is even', () => {
    assert.equal(writeBlend(readBlend('af_heart:60+af_bella:40')), 'af_heart:60+af_bella:40');
    assert.equal(writeBlend(readBlend('a+b')), 'a:50+b:50');
});

test('moving one share takes from the others in proportion', () => {
    const parts = shiftShare(readBlend('a:50+b:30+c:20'), 0, 0);
    assert.deepEqual(parts.map((p) => Math.round(p.share)), [0, 60, 40]);
    assert.equal(writeBlend(shiftShare(readBlend('a+b'), 0, 100)), 'a');
    // brought back from nothing, the others share what is left evenly
    assert.deepEqual(shiftShare([{ id: 'a', share: 100 }, { id: 'b', share: 0 }], 0, 70)
        .map((p) => p.share), [70, 30]);
});

const SETTINGS = [
    { key: 'speed', type: 'float', default: 1 }, { key: 'pitch', type: 'float', default: 0 },
    { key: 'mood_pitch', type: 'bool', default: false },
];
const PRESETS = { natural: {}, tiny: { pitch: 5, speed: 1.08 }, deep: { pitch: -3.5 } };

test('a preset is recognised, and moving one dial makes the style your own', () => {
    assert.equal(presetOf({}, PRESETS, SETTINGS), 'natural');
    assert.equal(presetOf({ pitch: 5, speed: 1.08, mood_pitch: true }, PRESETS, SETTINGS), 'tiny');
    assert.equal(presetOf({ pitch: 4 }, PRESETS, SETTINGS), null);
});

test('choosing a preset leaves nothing of the one before', () => {
    assert.deepEqual(dialsOf(PRESETS.deep, SETTINGS), { speed: 1, pitch: -3.5 });
});

test('pronunciations keep an equals sign in what is said and a half-typed row', () => {
    const entries = ['GG=gi gi', 'x=a=b', 'new='];
    assert.deepEqual(readPronunciations(entries)[1], { written: 'x', said: 'a=b' });
    assert.deepEqual(writePronunciations(readPronunciations(entries)), entries);
});

test('a card says what an engine costs', () => {
    assert.deepEqual(engineTraits({ languages: ['en'], needs_key: true }), ['1 language', 'needs a key']);
    assert.deepEqual(engineTraits({ languages: [], any_language: true, megabytes: 63 }),
        ['any language', '63 MB once']);
});
