import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { createVoicePlayer } from '../src/companion/voicePlayer.js';

function rig({ resumes = true } = {}) {
    const sockets = [];
    const timeouts = [];
    const gains = [];
    const tones = [];
    const context = {
        createOscillator() {
            const tone = { frequency: { value: 0 }, connect() {}, start() { tones.push(tone); }, stop() {} };
            return tone;
        },
        state: 'suspended',
        currentTime: 0,
        destination: {},
        async resume() { if (resumes) this.state = 'running'; },
        close() {},
        createGain() {
            const gain = {
                gain: { value: 1, setValueAtTime() {}, linearRampToValueAtTime() {} },
                connect() {},
            };
            gains.push(gain);
            return gain;
        },
    };
    const player = createVoicePlayer({
        openSocket: () => {
            const socket = {
                readyState: 0,
                sent: [],
                send(text) { this.sent.push(JSON.parse(text)); },
                close() { this.readyState = 3; this.onclose?.(); },
                open() { this.readyState = 1; this.onopen(); },
                receive(message) { this.onmessage({ data: JSON.stringify(message) }); },
            };
            sockets.push(socket);
            return socket;
        },
        createContext: () => context,
        timers: {
            setInterval: () => 1,
            clearInterval: () => {},
            setTimeout: (fn) => timeouts.push(fn),
            clearTimeout: () => {},
        },
    });
    return { player, sockets, timeouts, gains, tones };
}

async function claimed(r) {
    await r.player.claim();
    r.sockets[0].open();
    r.sockets[0].receive({ type: 'claimed' });
}

describe('her voice in this window', () => {
    it('claims only once the browser can really play', async () => {
        const r = rig({ resumes: false });
        await r.player.claim();

        assert.equal(r.sockets.length, 0);
        assert.equal(r.player.state.status, 'blocked');
    });

    it('claims when the socket opens', async () => {
        const r = rig();
        await claimed(r);

        assert.deepEqual(r.sockets[0].sent, [{ type: 'claim' }]);
        assert.equal(r.player.state.status, 'here');
    });

    it('chimes when a click moves her voice here, and not on a reconnect', async () => {
        const r = rig();
        await claimed(r);
        const afterClick = r.tones.length;
        assert.ok(afterClick > 0);

        r.sockets[0].close();
        r.timeouts[0]();
        r.sockets[1].open();
        r.sockets[1].receive({ type: 'claimed' });

        assert.equal(r.tones.length, afterClick);
    });

    it('takes the voice back after the connection drops', async () => {
        const r = rig();
        await claimed(r);
        r.sockets[0].close();
        assert.equal(r.player.state.status, 'connecting');

        r.timeouts[0]();
        r.sockets[1].open();

        assert.deepEqual(r.sockets[1].sent, [{ type: 'claim' }]);
    });

    it('does not fight another window for the voice', async () => {
        const r = rig();
        await claimed(r);
        r.sockets[0].receive({ type: 'released' });
        r.sockets[0].close();

        assert.equal(r.player.state.status, 'elsewhere');
        assert.equal(r.timeouts.length, 0);
    });

    it('takes it here again on request over the same socket', async () => {
        const r = rig();
        await claimed(r);
        r.sockets[0].receive({ type: 'released' });

        await r.player.claim();

        assert.equal(r.sockets.length, 1);
        assert.equal(r.sockets[0].sent.length, 2);
    });

    it('gives the voice back when told to', async () => {
        const r = rig();
        await claimed(r);

        r.player.release();

        assert.deepEqual(r.sockets[0].sent[1], { type: 'release' });
        assert.equal(r.player.state.status, 'off');
        assert.equal(r.timeouts.length, 0);
    });

    it('mute silences this window only', async () => {
        const r = rig();
        await claimed(r);

        r.player.mute(true);

        assert.equal(r.gains[0].gain.value, 0);
        assert.equal(r.sockets[0].sent.length, 1);
    });
});
