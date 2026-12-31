import assert from 'node:assert/strict';
import test from 'node:test';
import { LANGUAGES } from '../src/texts.js';

test('every language says everything the app says', () => {
    const wanted = Object.keys(LANGUAGES.en).sort();
    for (const [code, texts] of Object.entries(LANGUAGES)) assert.deepEqual(Object.keys(texts).sort(), wanted, code);
});
