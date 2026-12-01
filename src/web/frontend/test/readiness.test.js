import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { bodyOffer, downloadState } from '../src/companion/bodyOffer.js';
import { readiness } from '../src/companion/readiness.js';

const row = (input, id) => readiness(input).find((r) => r.id === id);

describe('what she needs', () => {
    it('a model is not ready until it has answered', () => {
        assert.equal(row({}, 'mind').state, 'unknown');
        assert.equal(row({ busy: { mind: true } }, 'mind').state, 'checking');
        assert.equal(row({ results: { mind: { ok: true, message: 'answered' } } }, 'mind').state, 'ready');
    });

    it('a failed test says why', () => {
        const voice = row({ results: { voice: { ok: false, message: 'The voice engine failed', detail: 'no key' } } }, 'voice');

        assert.deepEqual([voice.state, voice.note], ['broken', 'The voice engine failed: no key']);
    });

    it('ears are ready once something said aloud came back as words', () => {
        assert.equal(row({ items: [{ who: 'you', text: 'typed' }] }, 'ears').state, 'unknown');
        assert.equal(row({ items: [{ who: 'you', spoken: true, text: 'ciao' }] }, 'ears').state, 'ready');
        assert.equal(row({ blocked: 'no microphone here' }, 'ears').state, 'broken');
    });

    it('the body is whatever the engine says it can draw', () => {
        assert.equal(row({ companionBody: 'none' }, 'body').state, 'broken');
        assert.equal(row({ companionBody: 'model' }, 'body').state, 'ready');
    });
});

describe('giving her a body from the companion', () => {
    const catalog = [
        { id: 'm', kind: 'model', default: true, size: 20, file: 'm.vrm' },
        { id: 'c', kind: 'clip', default: true, size: 1 },
        { id: 'other', kind: 'model', default: false, size: 5 },
    ];

    it('an installed model is offered before a download', () => {
        const offer = bodyOffer({}, { models: [{ id: 'mine.vrm' }], catalog });

        assert.equal(offer.kind, 'use');
    });

    it('with nothing installed the sample body and its idle clip are offered', () => {
        const offer = bodyOffer({}, { models: [], catalog });

        assert.deepEqual([offer.kind, offer.size, offer.assets.map((a) => a.id)], ['download', 21, ['m', 'c']]);
    });

    it('a stage set to pictures is sent to settings', () => {
        assert.equal(bodyOffer({ avatar_backend: 'png', png_render: 'stage' }, null).kind, 'settings');
    });

    it('a download is done only when every file is', () => {
        assert.equal(downloadState(['m', 'c'], { m: { state: 'done' }, c: { state: 'running' } }).state, 'running');
        assert.equal(downloadState(['m'], { m: { state: 'done' } }).state, 'done');
        assert.equal(downloadState(['m'], { m: { state: 'failed', error: 'bad hash' } }).message, 'bad hash');
    });
});
