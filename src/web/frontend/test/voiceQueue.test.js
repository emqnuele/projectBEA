import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { createVoiceQueue } from '../src/companion/voiceQueue.js';

const RATE = 1000;
const piece = (seconds) => new Float32Array(Math.round(seconds * RATE));
const header = (id) => ({ utterance_id: id, sample_rate: RATE });

function rig() {
    const clock = { at: 10 };
    const scheduled = [];
    const reports = [];
    const queue = createVoiceQueue({
        now: () => clock.at,
        schedule: (samples, rate, when) => {
            const sound = { when, seconds: samples.length / rate, stopped: null };
            scheduled.push(sound);
            return { stop: (ramp) => { sound.stopped = ramp; } };
        },
        report: (message) => reports.push(message),
    });
    const to = (at) => { clock.at = at; queue.tick(); };
    return { clock, queue, scheduled, reports, to };
}

const last = (list) => list[list.length - 1];

describe('the voice queue', () => {
    it('sentences play back to back', () => {
        const { queue, scheduled } = rig();
        queue.audio(header('u1'), piece(0.5));
        queue.audio(header('u1'), piece(0.5));

        assert.ok(scheduled[0].when > 10);
        assert.equal(scheduled[1].when, scheduled[0].when + 0.5);
    });

    it('says it started as soon as the first sound is out', () => {
        const { queue, reports, scheduled, to } = rig();
        queue.audio(header('u1'), piece(0.5));
        assert.equal(reports.length, 0);

        to(scheduled[0].when);

        assert.deepEqual(last(reports), { type: 'playback', utterance_id: 'u1', played_ms: 0, state: 'playing' });
    });

    it('played time ignores the gaps between sentences', () => {
        const { queue, reports, scheduled, to } = rig();
        queue.audio(header('u1'), piece(0.5));
        to(scheduled[0].when + 3);
        queue.audio(header('u1'), piece(0.5));
        to(scheduled[1].when + 0.2);

        assert.equal(last(reports).played_ms, 700);
    });

    it('a line is done only once it has ended and been heard', () => {
        const { queue, reports, scheduled, to } = rig();
        queue.audio(header('u1'), piece(0.5));
        to(scheduled[0].when + 0.3);
        queue.end('u1');
        assert.equal(last(reports).state, 'playing');

        to(scheduled[0].when + 0.5);

        assert.deepEqual([last(reports).state, last(reports).played_ms], ['done', 500]);
        assert.equal(queue.playing, false);
    });

    it('a line waiting for its next piece stops repeating itself', () => {
        const { queue, reports, scheduled, to } = rig();
        queue.audio(header('u1'), piece(0.2));
        to(scheduled[0].when);
        to(scheduled[0].when + 0.2);
        const count = reports.length;

        to(scheduled[0].when + 1);

        assert.equal(reports.length, count);
    });

    it('a stop drops what has not played and reports what did', () => {
        const { clock, queue, reports, scheduled } = rig();
        queue.audio(header('u1'), piece(1));
        queue.audio(header('u1'), piece(1));
        clock.at = scheduled[0].when + 0.4;

        queue.stop('u1', 150);

        assert.deepEqual([last(reports).state, last(reports).played_ms], ['stopped', 400]);
        assert.deepEqual(scheduled.map((s) => s.stopped), [0.15, 0.15]);
        queue.audio(header('u2'), piece(1));
        assert.ok(scheduled[2].when < clock.at + 0.2);
    });

    it('audio for a stopped line is ignored', () => {
        const { queue, scheduled } = rig();
        queue.stop('u1');

        queue.audio(header('u1'), piece(1));

        assert.equal(scheduled.length, 0);
    });

    it('answers for a line it never received', () => {
        const { queue, reports } = rig();
        queue.end('ghost');
        queue.stop('other');

        assert.deepEqual(reports.map((r) => [r.utterance_id, r.state, r.played_ms]),
            [['ghost', 'done', 0], ['other', 'stopped', 0]]);
    });

    it('a lost socket silences everything without reporting', () => {
        const { queue, reports, scheduled } = rig();
        queue.audio(header('u1'), piece(1));

        queue.clear();

        assert.equal(scheduled[0].stopped, 0);
        assert.equal(reports.length, 0);
        assert.equal(queue.playing, false);
    });
});
