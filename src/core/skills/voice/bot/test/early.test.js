/**
 * A turn sent to be transcribed in pieces before it is over, joined when it is.
 *
 * The hangover decides when somebody is done, and that decision must not move:
 * moving it is how people get cut off mid-sentence. What moves is when the
 * work starts. The words before a silence are the same whether the silence is
 * a breath or the end, so each stretch goes out a moment into the silence
 * after it, and the brain is told whether more follows once the hangover has
 * decided.
 */

const test = require('node:test');
const assert = require('node:assert');
const { PassThrough } = require('stream');
const { OpusEncoder } = require('@discordjs/opus');

const VoiceManager = require('../classes/VoiceManager');
const { HANGOVER_MS } = require('../classes/VoiceActivity');
const { createSpeechBuffer, CUT_MS, SHORT_MS, LONG_MS } = require('../classes/SpeechBuffer');
const { BYTES_PER_MS } = require('../classes/Pcm');

const RATE = 48000;

function voice(ms) {
    const buffer = Buffer.alloc(Math.round(ms * BYTES_PER_MS));
    for (let i = 0; i < buffer.length; i += 4) {
        const t = (i / 4) / RATE;
        let value = 0;
        for (let h = 1; h <= 18; h += 1) value += (1 / h) * Math.sin(2 * Math.PI * 140 * h * t);
        const sample = Math.round(3000 * value);
        buffer.writeInt16LE(sample, i);
        buffer.writeInt16LE(sample, i + 2);
    }
    return buffer;
}

// --- the buffer ----------------------------------------------------------------

function say(audio, buf, clock) {
    const step = Math.round(20 * BYTES_PER_MS);
    for (let at = 0; at + step <= audio.length; at += step) {
        clock.at += 20;
        buf.push(audio.subarray(at, at + step), { now: clock.at });
    }
}

/** A silence of `ms`, swept every frame; what `early()` handed over on the way. */
function quiet(ms, buf, clock) {
    const handed = [];
    for (let elapsed = 0; elapsed < ms; elapsed += 20) {
        clock.at += 20;
        buf.gap(clock.at);
        const early = buf.early(clock.at);
        if (early) handed.push({ at: clock.at, turn: early });
    }
    return handed;
}

/** Words with the gaps between them: a sound that never dips is a hum, not somebody talking. */
function words(ms) {
    return Buffer.concat([voice(ms - 40), Buffer.alloc(Math.round(40 * BYTES_PER_MS))]);
}

function talk(ms, buf, clock) {
    for (let said = 0; said < ms; said += 600) {
        say(words(600), buf, clock);
    }
}

test('with early transcription off, nothing leaves before the turn is over', () => {
    const clock = { at: 0 };
    const buf = createSpeechBuffer({ earlyMs: 0 });
    say(voice(600), buf, clock);
    assert.deepStrictEqual(quiet(HANGOVER_MS + 100, buf, clock), []);
});

test('a turn goes out once, a moment into the silence after it', () => {
    const clock = { at: 0 };
    const buf = createSpeechBuffer({ earlyMs: 150 });
    say(voice(600), buf, clock);
    const handed = quiet(HANGOVER_MS + 100, buf, clock);

    assert.strictEqual(handed.length, 1, 'one silence, one piece');
    const waited = handed[0].at - handed[0].turn.lastVoiceAt;
    assert.ok(waited >= 150 && waited < HANGOVER_MS, `went out ${waited}ms into the silence`);
    assert.ok(handed[0].turn.first);
    const said = buf.take();
    assert.ok(said.pieces && said.covered, 'nothing was said after it, so the piece is the turn');
});

test('a long pause splits a long turn into pieces that hold each stretch once', () => {
    const clock = { at: 0 };
    const buf = createSpeechBuffer({ earlyMs: 150 });
    talk(SHORT_MS + 200, buf, clock);
    const first = quiet(CUT_MS + 40, buf, clock);
    say(voice(400), buf, clock);
    assert.strictEqual(buf.resumed(), 'more', 'they went on after the piece');
    assert.strictEqual(buf.resumed(), null, 'told once, not on every packet');
    const second = quiet(HANGOVER_MS + 100, buf, clock);

    assert.strictEqual(first.length, 1);
    assert.strictEqual(second.length, 1);
    assert.ok(!second[0].turn.first, 'the second piece follows the first');
    const said = buf.take();
    assert.strictEqual(first[0].turn.pcm.length + second[0].turn.pcm.length, said.pcm.length,
        'every stretch went out exactly once');
    assert.ok(said.covered);
});

test('a pause between two words takes the piece back, and its audio goes out whole', () => {
    const clock = { at: 0 };
    const buf = createSpeechBuffer({ earlyMs: 60 });
    talk(SHORT_MS + 200, buf, clock);
    const first = quiet(160, buf, clock);
    say(voice(400), buf, clock);
    assert.strictEqual(buf.resumed(), 'again');
    const second = quiet(HANGOVER_MS + 100, buf, clock);

    assert.strictEqual(first.length, 1);
    assert.ok(second[0].turn.first, 'nothing was cut: it is still the start of the turn');
    assert.strictEqual(second[0].turn.pcm.length, buf.take().pcm.length, 'the whole turn again');
});

test('a few words are never cut off on their own, however long the pause', () => {
    const clock = { at: 0 };
    const buf = createSpeechBuffer({ earlyMs: 60 });
    say(voice(600), buf, clock);
    quiet(CUT_MS + 100, buf, clock);
    say(voice(400), buf, clock);
    assert.strictEqual(buf.resumed(), 'again');
});

test('a turn that has gone on for long is cut at the next pause, even a short one', () => {
    const clock = { at: 0 };
    const buf = createSpeechBuffer({ earlyMs: 60 });
    talk(LONG_MS + 200, buf, clock);
    quiet(160, buf, clock);
    say(voice(400), buf, clock);
    assert.strictEqual(buf.resumed(), 'more');
});

test('somebody who goes on and on is cut at a short pause, so she can break in', () => {
    const after = 6000;
    for (const pause of [160, 260]) {
        const clock = { at: 0 };
        const buf = createSpeechBuffer({ earlyMs: 60 });
        const cuts = [];
        while (clock.at < 16000) {
            talk(1800, buf, clock);
            if (buf.resumed({ cutInMs: after }) === 'more') cuts.push(clock.at);
            quiet(pause, buf, clock);
        }
        const first = cuts.find((at) => at >= after);
        assert.ok(first && first < after + SHORT_MS + 2500, `the first way in came at ${first} ms`);
        for (let i = 1; i < cuts.length; i += 1) assert.ok(cuts[i] - cuts[i - 1] >= SHORT_MS);
    }
});

test('what is said over her is said to her once she has stopped for it', () => {
    const clock = { at: 0 };
    const buf = createSpeechBuffer({ earlyMs: 60 });
    const audio = voice(600);
    const step = Math.round(20 * BYTES_PER_MS);
    for (let at = 0; at + step <= audio.length; at += step) {
        clock.at += 20;
        buf.push(audio.subarray(at, at + step), { now: clock.at, beaSpeaking: true });
    }
    buf.addressed();
    assert.strictEqual(quiet(100, buf, clock)[0].turn.overheard, false);
});

test('what was said after the last piece goes with the end of the turn', () => {
    const clock = { at: 0 };
    const buf = createSpeechBuffer({ earlyMs: 150 });
    say(voice(600), buf, clock);
    quiet(250, buf, clock);
    say(voice(400), buf, clock);
    // nobody asked whether they went on, so no second piece left
    assert.deepStrictEqual(quiet(HANGOVER_MS + 100, buf, clock), []);
    const said = buf.take();
    assert.ok(said.pieces && !said.covered);
    assert.ok(said.rest.voicedMs > 0 && said.rest.pcm.length < said.pcm.length);
});

test('a click never goes out early', () => {
    const clock = { at: 0 };
    const buf = createSpeechBuffer({ earlyMs: 150 });
    say(voice(120), buf, clock);
    assert.deepStrictEqual(quiet(HANGOVER_MS + 100, buf, clock), []);
});

// --- the call ------------------------------------------------------------------

/** A manager with no discord and no brain, recording what it would send. */
function call(earlyMs) {
    const client = {
        user: { id: 'bot' },
        channels: { cache: new Map() },
        guilds: { fetch: async () => { throw new Error('offline'); } },
        on() {},
    };
    const mgr = new VoiceManager(client);
    mgr.link.stop();
    mgr.EARLY_STT_MS = earlyMs;
    const told = [];
    mgr.link.send = (message) => { told.push(message); return true; };
    const uploads = [];
    const settled = [];
    mgr.upload = async (guildId, userId, turn, { earlyId = null, follows = null } = {}) => {
        uploads.push({ earlyId, follows, ms: turn.ms });
    };
    mgr.settlePiece = (id, verdict) => { settled.push({ id, verdict }); };

    const packets = new PassThrough({ objectMode: true });
    mgr.connections.set('g', {
        connection: { receiver: { subscribe: () => packets } },
        isSpeaking: false, speech: null, subscriptions: new Map(), speakers: new Map(), tick: null,
    });
    mgr.createStream('g', 'u');
    const encoder = new OpusEncoder(RATE, 2);
    const say = async (audio) => {
        for (let at = 0; at + 3840 <= audio.length; at += 3840) {
            packets.write(encoder.encode(audio.subarray(at, at + 3840)));
        }
        await new Promise((resolve) => setImmediate(resolve));
    };
    const hearing = () => told.filter((m) => m.type === 'hearing').map((m) => m.state);
    return { mgr, say, hearing, uploads, settled };
}

async function silence(mgr, ms) {
    const until = Date.now() + ms;
    while (Date.now() < until) {
        mgr.sweep('g');
        await new Promise((resolve) => setTimeout(resolve, 20));
    }
}

async function talkTo(say, ms) {
    for (let said = 0; said < ms; said += 600) {
        await say(words(600));
    }
}

test('a turn sent early ends on its piece, not uploaded a second time', async () => {
    const { mgr, say, hearing, uploads, settled } = call(150);
    await say(voice(800));
    await silence(mgr, HANGOVER_MS + 300);

    assert.strictEqual(uploads.length, 1, 'the audio went up once');
    assert.ok(uploads[0].earlyId && !uploads[0].follows);
    assert.deepStrictEqual(settled, [{ id: uploads[0].earlyId, verdict: 'end' }]);
    assert.deepStrictEqual(hearing(), ['start', 'voiced', 'sent', 'end'], 'one turn on its way, not two');
    mgr.cleanup('g');
});

test('a short breath takes the piece back and sends the turn whole, following nothing', async () => {
    const { mgr, say, uploads, settled } = call(60);
    await say(voice(800));
    await silence(mgr, 140);
    await say(voice(500));
    await silence(mgr, HANGOVER_MS + 300);

    assert.strictEqual(uploads.length, 2);
    assert.strictEqual(uploads[1].follows, null);
    assert.ok(uploads[1].ms > uploads[0].ms + 400, 'the second one holds the first');
    assert.deepStrictEqual(settled, [
        { id: uploads[0].earlyId, verdict: 'again' },
        { id: uploads[1].earlyId, verdict: 'end' },
    ]);
    mgr.cleanup('g');
});

test('a breath sends the next stretch as a piece that follows the first', async () => {
    const { mgr, say, hearing, uploads, settled } = call(150);
    await talkTo(say, SHORT_MS + 200);
    await silence(mgr, CUT_MS + 80);
    await say(voice(500));
    await silence(mgr, HANGOVER_MS + 300);

    assert.strictEqual(uploads.length, 2);
    assert.strictEqual(uploads[1].follows, uploads[0].earlyId);
    assert.deepStrictEqual(settled, [
        { id: uploads[0].earlyId, verdict: 'more' },
        { id: uploads[1].earlyId, verdict: 'end' },
    ]);
    assert.ok(uploads[1].ms < uploads[0].ms + 500, 'the second piece is only what came after');
    assert.deepStrictEqual(hearing(), ['start', 'voiced', 'sent', 'sent', 'end']);
    mgr.cleanup('g');
});

test('with early transcription off a turn goes up once it is over, as it always did', async () => {
    const { mgr, say, hearing, uploads, settled } = call(0);
    await say(voice(800));
    await silence(mgr, HANGOVER_MS + 300);

    assert.deepStrictEqual(uploads.map((u) => [u.earlyId, u.follows]), [[null, null]]);
    assert.deepStrictEqual(settled, []);
    assert.deepStrictEqual(hearing(), ['start', 'voiced', 'sent', 'end']);
    mgr.cleanup('g');
});

test('somebody who leaves halfway through a turn sent in pieces has it dropped', async () => {
    const { mgr, say, uploads, settled } = call(150);
    await say(voice(800));
    await silence(mgr, 260);
    mgr.cleanup('g');

    assert.strictEqual(uploads.length, 1);
    assert.deepStrictEqual(settled, [{ id: uploads[0].earlyId, verdict: 'drop' }]);
});

test('a turn that ends with words after its last piece sends them as the rest of it', async () => {
    const { mgr, say, uploads, settled } = call(150);
    await talkTo(say, SHORT_MS + 200);
    await silence(mgr, CUT_MS + 80);
    await say(voice(500));
    // ended before a silence could send it as a piece: cut for length, say
    await mgr.sendTurn('g', 'u');

    assert.strictEqual(uploads.length, 2);
    assert.deepStrictEqual(uploads[1], { earlyId: null, follows: uploads[0].earlyId, ms: uploads[1].ms });
    assert.deepStrictEqual(settled, [{ id: uploads[0].earlyId, verdict: 'more' }]);
    mgr.cleanup('g');
});
