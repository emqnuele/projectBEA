import assert from 'node:assert/strict';
import test from 'node:test';
import { castOf, paceOf, peaksOf, restored, voiceSettings } from '../src/lib/takes.js';

const providers = [
    { id: 'kokoro', label: 'Kokoro', voice_field: 'kokoro_voice', key_field: '', url_field: '', voices: [{ id: 'if_sara', label: 'Sara' }, { id: 'af_bella', label: 'Bella' }], knobs: [{ field: 'kokoro_speed' }] },
    { id: 'cloud', label: 'Cloud', voice_field: 'cloud_voice', key_field: 'cloud_key', url_field: '', voices: [], knobs: [] },
];

test('a take is made of how she sounds and of nothing else', () => {
    const config = { tts_provider: 'kokoro', kokoro_voice: 'if_sara', kokoro_speed: 1, llm_provider: 'groq', cloud_key: undefined };
    assert.deepEqual(Object.keys(voiceSettings(config, providers)).sort(), ['kokoro_speed', 'kokoro_voice', 'tts_provider']);
});

test('taking a take back touches only what is different now', () => {
    const settings = { tts_provider: 'kokoro', voice: { speed: 1.2 } };
    assert.deepEqual(restored({ tts_provider: 'kokoro', voice: { speed: 1 } }, settings), [['voice', { speed: 1.2 }]]);
});

test('a blend is named after everybody in it', () => {
    assert.deepEqual(castOf({ tts_provider: 'kokoro', kokoro_voice: 'if_sara:60+af_bella:40' }, providers),
        { engine: 'Kokoro', voice: 'Sara + Bella' });
    assert.equal(castOf({ tts_provider: 'cloud', cloud_voice: 'x1' }, providers).voice, 'x1');
});

test('the wave has its loud part where the sound is', () => {
    const bytes = new Uint8Array(44 + 2000);
    const view = new DataView(bytes.buffer);
    for (let i = 500; i < 1000; i += 1) view.setInt16(44 + i * 2, i % 2 ? 9000 : -9000, true);
    assert.deepEqual(peaksOf(bytes, 4), [0, 0, 1, 1]);
    assert.deepEqual(peaksOf(new Uint8Array(44), 2), [0, 0]);
});

test('a voice slower than its own words is called slow', () => {
    assert.match(paceOf({ seconds: 4, ms: 400 }), /400 ms .* 10× faster/);
    assert.match(paceOf({ seconds: 2, ms: 3000 }), /too slow/);
});
