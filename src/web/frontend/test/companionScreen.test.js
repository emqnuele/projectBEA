import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { isPageKey } from '../src/companion/keys.js';
import { isAttending, presenceOf } from '../src/companion/presence.js';
import { extensionFor, micBlocked } from '../src/companion/recorder.js';

const calm = { offline: false, asleep: false, hearing: false, speaking: false, thinking: false, handsFree: false };
const key = (patch) => presenceOf({ ...calm, ...patch }).key;

describe('what she is doing, as the screen says it', () => {
    it('listening to you wins over her own talking', () => {
        assert.equal(key({ hearing: true, speaking: true, thinking: true }), 'hearing');
    });

    it('talking wins over thinking', () => {
        assert.equal(key({ speaking: true, thinking: true }), 'speaking');
    });

    it('a sleeping or unreachable engine is never shown as busy', () => {
        assert.equal(key({ asleep: true, speaking: true }), 'asleep');
        assert.equal(key({ offline: true, asleep: true }), 'offline');
    });

    it('hands free says she is listening', () => {
        assert.equal(presenceOf({ ...calm, handsFree: true }).line, 'Listening');
        assert.equal(presenceOf(calm).line, 'Here with you');
    });
});

describe('the space bar', () => {
    it('talks only when nothing else wants the key', () => {
        assert.equal(isPageKey({ tagName: 'BODY' }), true);
        for (const tagName of ['TEXTAREA', 'INPUT', 'SELECT', 'BUTTON', 'A']) {
            assert.equal(isPageKey({ tagName }), false, tagName);
        }
        assert.equal(isPageKey({ tagName: 'DIV', isContentEditable: true }), false);
    });
});

describe('recording in the browser', () => {
    it('a take is named after what the browser made', () => {
        assert.equal(extensionFor('audio/ogg;codecs=opus'), 'ogg');
        assert.equal(extensionFor('audio/mp4'), 'm4a');
        assert.equal(extensionFor('audio/webm;codecs=opus'), 'webm');
    });

    it('a page without microphone access says how to get it', () => {
        assert.match(micBlocked(), /localhost or over https/);
    });
});

describe('the listening face', () => {
    const quiet = { holding: false, voiceHeard: false, speaking: false, talkOver: false };

    it('holding the button counts even while she talks', () => {
        assert.equal(isAttending({ ...quiet, holding: true, speaking: true }), true);
    });

    it('her own voice in an open microphone does not count', () => {
        assert.equal(isAttending({ ...quiet, voiceHeard: true, speaking: true }), false);
        assert.equal(isAttending({ ...quiet, voiceHeard: true, speaking: true, talkOver: true }), true);
    });
});
