import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { parseFrame } from '../src/companion/voiceFrames.js';

function frame(header, pcm = [0, 16384, -32768]) {
    const blob = new TextEncoder().encode(JSON.stringify(header));
    const buffer = new ArrayBuffer(4 + blob.length + pcm.length * 2);
    const view = new DataView(buffer);
    view.setUint32(0, blob.length, false);
    new Uint8Array(buffer, 4, blob.length).set(blob);
    pcm.forEach((value, i) => view.setInt16(4 + blob.length + i * 2, value, true));
    return buffer;
}

const HEADER = { type: 'audio', utterance_id: 'u1', seq: 0, sample_rate: 24000 };

describe('a voice frame', () => {
    it('a frame splits into its header and its samples', () => {
        const { header, samples } = parseFrame(frame(HEADER));
        assert.deepEqual(header, HEADER);
        assert.deepEqual([...samples], [0, 0.5, -1]);
    });

    it('a short or lying frame is refused', () => {
        assert.equal(parseFrame(new ArrayBuffer(2)), null);
        const lying = frame(HEADER);
        new DataView(lying).setUint32(0, 9999, false);
        assert.equal(parseFrame(lying), null);
        assert.equal(parseFrame(frame(HEADER).slice(0, -1)), null);
        assert.equal(parseFrame(frame(HEADER, [])), null);
        assert.equal(parseFrame(frame({ ...HEADER, sample_rate: 0 })), null);
        assert.equal(parseFrame(frame({ ...HEADER, type: 'stop' })), null);
        assert.equal(parseFrame('text'), null);
    });
});
