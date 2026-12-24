import assert from 'node:assert/strict';
import test from 'node:test';
import {
    barOf, dialsOf, earsState, earTraits, engineTraits, presetOf, readBlend, readCast, readPairs, shiftShare, verdictOf, voicesFor, writeBlend, writeCast,
    writePairs,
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
    assert.deepEqual(readPairs(entries)[1], { from: 'x', to: 'a=b' });
    assert.deepEqual(writePairs(readPairs(entries)), entries);
});

test('a card says what an engine costs', () => {
    assert.deepEqual(engineTraits({ languages: ['en'], needs_key: true }), ['1 language', 'needs a key']);
    assert.deepEqual(engineTraits({ languages: [], any_language: true, megabytes: 63 }),
        ['any language', '63 MB once']);
});

test('a card says whether an engine listens for names', () => {
    assert.deepEqual(earTraits({ languages: ['en', 'it'], vocabulary: true, needs_key: true }),
        ['2 languages', 'listens for names', 'needs a key']);
});

test('while the new ears load, the old ones are the ones listening', () => {
    const labelOf = (id) => id.toUpperCase();
    const state = earsState({ status: { provider: 'groq', loaded: true, loading: 'parakeet' } }, 'parakeet');
    assert.equal(state.ready, true);
    assert.match(state.text(labelOf), /PARAKEET is getting ready.*GROQ listens/);
});

test('ears that could not be loaded cannot be tried', () => {
    assert.equal(earsState({ status: null }, 'groq').ready, false);
    const broken = earsState({ status: { provider: 'groq', loaded: false, last_error: 'no key' } }, 'groq');
    assert.equal(broken.ready, false);
    assert.equal(broken.text(String), 'no key');
});

test('who speaks each language survives being read and written, blends included', () => {
    const entries = ['en=kokoro/af_heart:60+af_bella:40', 'ja=edge/ja-JP-NanamiNeural'];
    assert.deepEqual(readCast(entries)[0], { language: 'en', engine: 'kokoro', voice: 'af_heart:60+af_bella:40' });
    assert.deepEqual(writeCast(readCast(entries)), entries);
});

test('a language is offered the voices that speak it', () => {
    const one = { voices: [{ id: 'a', language: 'en' }, { id: 'b', language: 'it' }] };
    assert.deepEqual(voicesFor(one, 'it').map((v) => v.id), ['b']);
    assert.deepEqual(voicesFor({ ...one, multilingual: true }, 'it').map((v) => v.id), ['b', 'a']);
    assert.deepEqual(voicesFor(undefined, 'it'), []);
});

test('the slowest engine fills its bar, against its own kind only', () => {
    const results = [{ kind: 'voice', ms: 400 }, { kind: 'voice', ms: 100 }, { kind: 'ears', ms: 4000 }, { kind: 'voice', ms: 0, error: 'gone' }];
    assert.deepEqual(results.map((r) => barOf(r, results)), [1, 0.25, 1, 0]);
});

test('a tried engine is told in what matters about it', () => {
    assert.equal(verdictOf({ kind: 'voice', pace: 4.2 }), '4.2× faster than she talks');
    assert.equal(verdictOf({ kind: 'voice', pace: 0.8 }), 'slower than she talks');
    assert.equal(verdictOf({ kind: 'ears', right: 1 }), 'every word right');
    assert.equal(verdictOf({ kind: 'ears', right: 0.934 }), '93% right');
    assert.equal(verdictOf({ kind: 'ears', error: 'no disk' }), 'no disk');
});
